"""Compare a repaired file with the original and prove, or disprove, each repair."""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np

from .compare import COLOUR, picture_changes, picture_problems, sound_problems
from .detect import HOP_S, Candidate
from .media import Signals

MARGIN = 0.12  # seconds around a repair that may differ
SOUND = ("dropout", "clip")


@dataclass
class Check:
    index: int
    kind: str
    start: float
    end: float
    f0: int
    f1: int
    status: str  # pass, fail or left
    detail: str


@dataclass
class Report:
    checks: list[Check]
    new: list[Candidate]
    problems: list[str] = field(default_factory=list)  # whole-file failures
    facts: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.problems and not self.new and all(c.status != "fail" for c in self.checks) and any(c.status == "pass" for c in self.checks)


def _hops(s: Signals, a: float, b: float) -> slice:
    return slice(max(0, int(a / HOP_S)), max(0, int(b / HOP_S)) + 1)


def _way(s: Signals) -> tuple[int, ...]:
    """Turned or mirrored, without the scale."""
    m = s.info.matrix or (1, 0, 0, 0, 1)
    return tuple(int(np.sign(m[k])) if abs(m[k]) * 2 > max(abs(m[0]), abs(m[1])) else 0 for k in (0, 1, 3, 4))


def verify(s0: Signals, c0: list[Candidate], s1: Signals, c1: list[Candidate], chosen: list[int] | None = None) -> Report:
    checks: list[Check] = []
    problems: list[str] = []
    facts: list[str] = []
    if abs(s0.n - s1.n) > 0:
        problems.append(f"the number of frames changed from {s0.n} to {s1.n}")
    if abs(s0.duration - s1.duration) > 1.5 / s0.fps:
        problems.append(f"the length changed from {s0.duration:.2f} s to {s1.duration:.2f} s")
    else:
        facts.append(f"length {s1.duration:.2f} s, same as before")
    if s0.info.display_size != s1.info.display_size and max(np.abs(np.subtract(s0.info.display_size, s1.info.display_size))) > 1:
        problems.append("the picture size changed")
    if _way(s0) != _way(s1):
        problems.append("the picture is turned or mirrored in another way")
    n = min(s0.n, s1.n)
    late = np.abs(s0.times[:n] - s1.times[:n])
    if late.max(initial=0) > max(0.003, 0.25 / s0.fps):
        problems.append(f"frames are shown at other times, by up to {late.max() * 1000:.0f} ms at {s0.times[int(np.argmax(late))]:.2f} s")
    change = np.abs(s0.thumbs[:n].astype(np.int16) - s1.thumbs[:n]).mean((1, 2))
    change = np.maximum(change, np.abs(s0.luma[:n] - s1.luma[:n]))
    area, sharp = picture_changes(s0, s1) if s0.n == s1.n else (np.zeros(n), np.full(n, np.nan))
    m = min(len(s0.rms), len(s1.rms))
    if s0.info.has_audio != s1.info.has_audio:
        problems.append("the sound track is missing" if s0.info.has_audio else "a sound track was added")
    loud = np.abs(20 * np.log10((s0.rms[:m] + 1e-3) / (s1.rms[:m] + 1e-3)))

    free_pic, free_snd = np.ones(n, bool), np.ones(m, bool)
    for i, c in enumerate(c0):
        asked = chosen is None or i in chosen
        if not asked:
            continue  # nobody repaired it; whether it changed anyway is part of the check of the rest
        a, b = c.start - MARGIN, c.end + MARGIN
        h = _hops(s0, a, b)
        f0, f1 = max(0, c.f0 - 5), min(n, c.f1 + 5)
        inside = _hops(s0, c.start, c.end)
        if c.kind == "dropout":  # new encoding alone moves near-silence by some decibels
            quiet, now = (float(np.median(s.rms[inside])) if len(s.rms[inside]) else 0.0 for s in (s0, s1))
            touched = now > 2 * quiet + 0.001
            free_snd[h] = False
        elif c.kind in SOUND:
            touched = bool(len(loud[h]) and loud[_hops(s0, c.start, c.end)].max(initial=0) > 1.0)
            free_snd[h] = False
        else:
            spot = slice(c.f0, max(c.f0 + 1, c.f1))
            touched = bool(change[spot].max(initial=0) > 0.8 or area[spot].max(initial=0) > COLOUR)
            if touched:
                free_pic[f0:f1] = False
        if not touched:
            if c.verdict == "mistake" or chosen is not None:
                checks.append(Check(i, c.kind, c.start, c.end, c.f0, c.f1, "left", "not changed in the new file"))
            continue
        still = [x for x in c1 if _alike(x.kind, c.kind) and x.start < c.end + 0.05 and x.end > c.start - 0.05]
        if still and chosen is None and c.verdict != "mistake":
            continue  # nobody said that it was repaired, and it is still there
        gone, detail = not still, "no longer detected"
        if still:
            detail = "still detected in the new file"
        if c.kind == "clip" and c.raw.get("blast"):  # too few flat samples to compare
            before, after = (_over(s, c.start, c.end) for s in (s0, s1))
            gone = after < 6
            detail = f"{before:.0f} dB above the sound around it before, {after:.0f} dB after"
        elif c.kind == "clip":
            before, after = (float(np.median(s.crush[_hops(s, c.start, c.end)])) for s in (s0, s1))
            gone = after < 0.12 and after < 0.6 * before
            detail = f"flat-topped samples {before:.0%} before, {after:.0%} after"
        elif c.kind in ("glitch", "black", "freeze") and gone:
            detail = f"strongest jump {s0.diff[0][c.f0 : c.f1 + 1].max():.0f} before, {s1.diff[0][c.f0 : min(n, c.f1 + 1)].max():.0f} after (0 to 255)"
        elif c.kind == "flicker" and gone:
            w0, w1 = (float(np.abs(np.diff(np.log(s.luma[c.f0 : c.f1] + 3), 2)).mean() * 50) for s in (s0, s1))
            detail = f"brightness wobble {w0:.1f}% before, {w1:.1f}% after"
        checks.append(Check(i, c.kind, c.start, c.end, c.f0, c.f1, "pass" if gone else "fail", detail))
    known = [(c.kind, c.start, c.end) for c in c0]

    def changed(x: Candidate) -> bool:
        """A borderline case can cross a limit after new encoding. It is new only if the video differs there."""
        if x.kind in SOUND:
            h = _hops(s0, x.start, x.end)
            flatter = x.kind == "clip" and len(s0.crush[h]) and float(np.median(s1.crush[h])) > 1.5 * float(np.median(s0.crush[h])) + 0.05
            return bool(flatter) or float(loud[h].max(initial=0)) > 1.0
        return float(change[max(0, x.f0 - 1) : x.f1 + 1].max(initial=0)) > 0.8

    new = [
        x for x in c1
        if x.verdict != "style" and changed(x) and not any(_alike(k, x.kind) and x.start < b + 0.1 and x.end > a - 0.1 for k, a, b in known)
    ]  # fmt: skip
    if free_pic.any():
        worst = float(change[free_pic].max())
        if worst > 3.0:
            problems.append(f"the picture changed outside the repairs, by up to {worst:.1f} of 255 at {s0.times[int(np.argmax(np.where(free_pic, change, 0)))]:.2f} s")
        elif s0.n == s1.n:
            more, known_facts = picture_problems(area, sharp, free_pic, s0.times)
            problems += more
            facts += known_facts
    if free_snd.any():
        off = float(np.percentile(loud[free_snd], 99))
        if off > 2.0:
            problems.append(f"the loudness changed outside the repairs, by up to {off:.1f} dB")
        else:
            facts.append(f"sound outside the repairs unchanged (within {off:.1f} dB)")
    if s0.info.has_audio and s1.info.has_audio:
        spans = [(c.start - MARGIN, c.end + MARGIN) for i, c in enumerate(c0) if c.kind in SOUND and (chosen is None or i in chosen)]
        more, known_facts = sound_problems(s0, s1, spans)
        problems += more
        facts += known_facts
    return Report(checks, new, problems, facts)


def _over(s: Signals, a: float, b: float) -> float:
    """How far a passage stands above the half second on each side, in dB."""
    h = _hops(s, a, b)
    db = 20 * np.log10(s.rms + 1e-5)
    around = np.r_[db[max(0, h.start - 100) : max(0, h.start - 5)], db[h.stop + 5 : h.stop + 100]]
    return float(np.median(db[h]) - np.median(around)) if len(db[h]) and len(around) else 0.0


def _alike(a: str, b: str) -> bool:
    return a == b or {a, b} <= {"black", "glitch"}
