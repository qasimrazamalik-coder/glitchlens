"""Decide whether a candidate is a mistake or a style choice, and say why.

The model is a small set of boosted trees trained by benchmarks/train.py and stored as JSON, so
the package needs no machine-learning library. Features describe context, not content: timing
against beats and cuts, repetition, strength against this video's own normal, and whether picture
and sound change together.
"""

from __future__ import annotations

import json
import math
from collections.abc import Callable
from functools import lru_cache
from importlib import resources
from typing import Any

import numpy as np

from .detect import HOP_S, Candidate
from .media import Signals
from .rhythm import STEP, Rhythm

PICTURE = ("black", "glitch", "freeze", "flicker")
MISTAKE_AT, STYLE_AT = 0.7, 0.3
RAW = {
    "black": ("amp", "ratio", "shape", "shape_ratio", "jump", "over", "at_cut", "texture"),
    "glitch": ("amp", "ratio", "block", "block_ratio", "shape", "shape_ratio", "jump", "over", "at_cut", "texture", "smed"),
    "freeze": ("amp", "ratio", "block", "block_ratio", "before", "after", "move", "exact", "shape"),
    "flicker": ("amp", "ratio", "alternation", "even", "level", "shape", "rate", "strobe", "jump"),
    "dropout": ("amp", "edge", "near", "level", "floor", "below", "ratio"),
    "clip": ("amp", "top", "level", "over", "above", "density", "share", "typical"),
}
CONTEXT = (
    "log_dur", "beat_dist", "beat_dist_end", "beat_strength", "onset", "onset_end", "cut_dist", "cut_dist_end", "cuts_per_min",
    "same_per_min", "same_gap", "same_regular", "same_like", "near_any", "video_motion", "still_share", "seen_before", "seen_near",
    "sound_step", "picture_step", "loud", "edge_dist", "busy", "busy_far", "busy_top", "step_in", "step_out",
)  # fmt: skip


def names(kind: str) -> list[str]:
    return list(RAW[kind]) + list(CONTEXT)


def _nearest(xs: np.ndarray, t: float, cap: float) -> float:
    return float(min(cap, np.abs(xs - t).min())) if len(xs) else cap


def _level(s: Signals, a: float, b: float) -> float:
    i, j = int(max(0, a) / HOP_S), int(max(0, b) / HOP_S)
    seg = s.rms[i : max(j, i + 1)]
    return float(20 * np.log10(np.sqrt((seg**2).mean()) + 1e-5)) if len(seg) else -100.0


def add_features(cands: list[Candidate], s: Signals, r: Rhythm) -> None:
    cut_t = np.array([s.time(c) for c in r.cuts])
    minutes = max(s.duration / 60, 0.1)
    motion = float(np.median(s.diff[0])) if s.n else 0.0
    still = float((s.diff[0][1:] < 0.05).mean()) if s.n > 1 else 0.0
    loud = float(np.percentile(20 * np.log10(s.rms + 1e-5), 75)) if len(s.rms) else -100.0
    thumbs = s.thumbs.reshape(s.n, -1).astype(np.int16)
    starts = {k: np.array([c.start for c in cands if c.kind == k]) for k in RAW}
    amps = {k: np.array([c.raw["amp"] for c in cands if c.kind == k]) for k in RAW}
    lens = {k: np.array([c.end - c.start for c in cands if c.kind == k]) for k in RAW}
    everything = np.array([c.start for c in cands])

    def onset(t: float) -> float:
        i = int(t / STEP)
        seg = r.onset_z[max(0, i - 5) : i + 7]
        return float(seg.max()) if len(seg) else 0.0

    for c in cands:
        f = {k: float(c.raw.get(k, 0.0)) for k in RAW[c.kind]}
        dur = c.end - c.start
        others = np.abs(starts[c.kind] - c.start)
        gaps = np.sort(others[others > 1e-6])
        like = (np.abs(np.log((amps[c.kind] + 0.5) / (c.raw["amp"] + 0.5))) < 0.35) & (np.abs(np.log((lens[c.kind] + 0.02) / (dur + 0.02))) < 0.35)
        order = np.sort(starts[c.kind])
        k = int(np.searchsorted(order, c.start))
        steps = np.diff(order[max(0, k - 3) : k + 4])
        f |= {
            "log_dur": math.log(dur + 0.01),
            "beat_dist": _nearest(r.beats, c.start, 0.5),
            "beat_dist_end": _nearest(r.beats, c.end, 0.5),
            "beat_strength": r.beat_strength,
            "onset": onset(c.start),
            "onset_end": onset(c.end),
            "cut_dist": _nearest(cut_t, c.start, 3.0),
            "cut_dist_end": _nearest(cut_t, c.end, 3.0),
            "cuts_per_min": len(cut_t) / minutes,
            "same_per_min": (len(starts[c.kind]) - 1) / minutes,
            "same_gap": float(min(10.0, gaps[0])) if len(gaps) else 10.0,
            "same_regular": float(min(2.0, steps.std() / (steps.mean() + 1e-6))) if len(steps) >= 3 else 2.0,
            "same_like": (int(like.sum()) - 1) / minutes,
            "near_any": float((np.abs(everything - c.start) < 2).sum() - 1),
            "video_motion": motion,
            "still_share": still,
            "loud": loud,
            "edge_dist": float(min(c.start, s.duration - c.end, 3.0)),
            "sound_step": abs(_level(s, c.start - 0.1, c.start) - _level(s, c.start + 0.01, c.start + 0.11)) if len(s.rms) else 0.0,
        }
        i0, i1 = max(0, c.f0 - 1), min(s.n - 1, c.f1)
        f["picture_step"] = float(s.diff[0][max(1, i0) : i1 + 1].max()) if s.n > 1 else 0.0
        # Where strong lights flash or tape noise jumps all the time, one more jump means little.
        own = max(f["picture_step"], 1.0)
        near_d = np.r_[s.diff[0][max(1, c.f0 - 13) : max(1, c.f0 - 1)], s.diff[0][c.f1 + 2 : c.f1 + 14]]
        w3 = round(3 * s.fps)
        far_d = np.r_[s.diff[0][max(1, c.f0 - w3) : max(1, c.f0 - 1)], s.diff[0][c.f1 + 2 : c.f1 + w3]]
        f["busy"] = float((near_d > 0.35 * own).mean()) if len(near_d) else 0.0
        f["busy_far"] = float((far_d > 0.35 * own).mean()) if len(far_d) else 0.0
        f["busy_top"] = float(min(4.0, np.sort(far_d)[-3:].mean() / own)) if len(far_d) else 0.0
        f["step_in"] = _level(s, c.start, c.start + 0.04) - _level(s, c.start - 0.05, c.start - 0.005) if len(s.rms) else 0.0
        f["step_out"] = _level(s, c.end - 0.04, c.end) - _level(s, c.end + 0.005, c.end + 0.05) if len(s.rms) else 0.0
        # Has this exact picture been shown elsewhere? A stray copy points to a mistake.
        far = near = 40.0
        if c.kind in ("glitch", "black") and s.n > 20:
            d = np.abs(thumbs - thumbs[min(c.f0, s.n - 1)]).mean(1)
            w = max(2, c.f1 - c.f0 + 1)
            d[max(0, c.f0 - w) : c.f1 + w] = 99
            lo, hi = max(0, c.f0 - round(s.fps)), c.f1 + round(s.fps)
            near = float(d[lo:hi].min())
            d[lo:hi] = 99
            far = float(d.min())
        f["seen_before"], f["seen_near"] = min(far, 40.0), min(near, 40.0)
        c.features = f


@lru_cache(maxsize=1)
def load_model() -> dict[str, Any]:
    ref = resources.files("glitchlens").joinpath("model.json")
    data: dict[str, Any] = json.loads(ref.read_text("utf8")) if ref.is_file() else {}
    return data


def _logit(m: dict[str, Any], x: list[float]) -> float:
    z: float = m["base"]
    for tree in m["trees"]:
        i = 0
        while tree["f"][i] >= 0:
            i = tree["l"][i] if x[tree["f"][i]] <= tree["t"][i] else tree["r"][i]
        z += tree["v"][i]
    out: float = m["a"] * z + m["b"]
    return out


def _p(z: float) -> float:
    return 1 / (1 + math.exp(-max(-30.0, min(30.0, z))))


Phrase = Callable[[dict[str, float]], str | None]
WORDS: dict[str, tuple[Phrase, Phrase]] = {
    # feature: (reason when it points to a mistake, reason when it points to style)
    "beat_dist": (
        lambda f: f"it is {f['beat_dist'] * 1000:.0f} ms away from the nearest beat" if 0.07 < f["beat_dist"] < 0.5 else None,
        lambda f: f"it starts on a beat ({f['beat_dist'] * 1000:.0f} ms)" if f["beat_dist"] <= 0.07 else None,
    ),
    "beat_dist_end": (
        lambda f: "it does not end on a beat" if 0.07 < f["beat_dist_end"] < 0.5 else None,
        lambda f: "it ends on a beat" if f["beat_dist_end"] <= 0.07 else None,
    ),
    "onset": (
        lambda f: "nothing happens in the sound at that moment" if f["onset"] < 3 else None,
        lambda f: "the sound changes at the same moment" if f["onset"] >= 3 else None,
    ),
    "cut_dist": (
        lambda f: "it falls inside a shot, not at a cut" if f["cut_dist"] > 0.3 else None,
        lambda f: "it sits at a cut" if f["cut_dist"] <= 0.2 else None,
    ),
    "same_per_min": (
        lambda f: "it happens once in this video" if f["same_per_min"] == 0 else None,
        lambda f: f"the same effect returns about {f['same_per_min']:.0f} times a minute" if f["same_per_min"] >= 2 else None,
    ),
    "log_dur": (
        lambda f: "it is too short to read as a choice" if f["log_dur"] < -1.6 else None,
        lambda f: "it lasts long enough to be a choice" if f["log_dur"] > -1.0 else None,
    ),
    "seen_before": (
        lambda f: "the stray picture is a copy from another moment of the video" if f["seen_before"] < 6 else None,
        lambda f: "the picture shown is not from elsewhere in the video" if f["seen_before"] > 12 else None,
    ),
    "share": (
        lambda f: "the rest of the sound is not distorted" if f["share"] < 3 else None,
        lambda f: f"{f['share']:.0f}% of the whole track is this loud, so it was mastered that way" if f["share"] >= 3 else None,
    ),
    "over": (
        lambda f: f"it stands {f['over']:.0f} dB above the sound around it" if "share" in f and f["over"] > 4 else None,
        lambda f: "it is no louder than the sound around it" if "share" in f and f["over"] <= 4 else None,
    ),
    "edge": (
        lambda f: "the sound is cut off in the middle, without a fade" if f["edge"] > 45 else None,
        lambda f: "the sound fades before the gap" if f["edge"] <= 45 else None,
    ),
    "strobe": (
        lambda f: "brightness wavers a little on every frame, not in clear flashes" if f["strobe"] == 0 else None,
        lambda f: "it is a series of separate full flashes" if f["strobe"] > 0 else None,
    ),
    "busy": (
        lambda f: "the picture around it is calm" if f["busy"] < 0.05 else None,
        lambda f: "the picture jumps like this all the time around it" if f["busy"] > 0.2 else None,
    ),
    "sound_step": (
        lambda f: "the sound carries on unchanged" if f["sound_step"] < 3 else None,
        lambda f: "picture and sound change together" if f["sound_step"] >= 6 else None,
    ),
}  # fmt: skip
ALIAS = {
    "same_gap": "same_per_min", "same_like": "same_per_min", "same_regular": "same_per_min", "near_any": "same_per_min", "amp": "strobe",
    "even": "strobe", "alternation": "strobe", "jump": "strobe", "onset_end": "onset", "cut_dist_end": "cut_dist", "at_cut": "cut_dist",
    "above": "over", "busy_far": "busy", "busy_top": "busy", "step_in": "over", "step_out": "over", "density": "share", "seen_near": "seen_before", "near": "edge", "ratio": "edge",
}  # fmt: skip


def explain(m: dict[str, Any], kind: str, x: list[float], z: float, f: dict[str, float], mistake: bool) -> list[str]:
    """Reasons ranked by how much the score moves when a feature is set to its typical value."""
    ns = names(kind)
    pull = []
    for i, n in enumerate(ns):
        y = list(x)
        y[i] = m["mid"][i]
        d = z - _logit(m, y)
        pull.append((d if mistake else -d, n))
    out: list[str] = []
    for d, n in sorted(pull, reverse=True):
        n = n if n in WORDS else ALIAS.get(n, "")
        if d <= 0.02 or n not in WORDS or (n in ("strobe", "edge", "share") and n not in f):
            continue
        text = WORDS[n][0 if mistake else 1](f)
        if text and text not in out:
            out.append(text)
        if len(out) == 2:
            break
    return out


def judge(cands: list[Candidate], s: Signals, r: Rhythm) -> None:
    add_features(cands, s, r)
    model = load_model()
    for c in cands:
        m = model.get(c.kind)
        if m is None:
            c.p, c.verdict = 0.5, "unsure"
            continue
        x = [c.features[n] for n in names(c.kind)]
        z = _logit(m, x)
        c.p = _p(z)
        hi, lo = m.get("hi", MISTAKE_AT), m.get("lo", STYLE_AT)
        c.verdict = "mistake" if c.p >= hi else "style" if c.p <= lo else "unsure"
        if c.verdict == "unsure":  # the best argument for each side
            sides = [explain(m, c.kind, x, z, c.features, side)[:1] for side in (True, False)]
            c.reasons = [f"{word}: {r[0]}" for word, r in zip(("for a mistake", "for a choice"), sides, strict=True) if r]
        else:
            c.reasons = explain(m, c.kind, x, z, c.features, c.verdict == "mistake")
