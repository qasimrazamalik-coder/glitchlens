"""Find everything that could be a technical mistake. High recall on purpose: deciding whether
a candidate is a mistake or a style choice is the job of judge.py."""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np

from .media import HOP, RATE, Signals
from .rhythm import Rhythm, analyse, local_median

KINDS = ("black", "glitch", "freeze", "flicker", "dropout", "clip")
HOP_S = HOP / RATE
BLAST = 15.0  # dB above both sides; no alarm in 57 minutes of untouched development sound, where 12 gave two


@dataclass
class Candidate:
    kind: str
    start: float
    end: float
    f0: int  # first affected frame
    f1: int  # one past the last affected frame
    raw: dict[str, float] = field(default_factory=dict)  # evidence measured by the detector
    features: dict[str, float] = field(default_factory=dict)  # filled in by judge.py
    p: float = 1.0
    verdict: str = "mistake"
    reasons: list[str] = field(default_factory=list)


def _groups(idx: np.ndarray, gap: int) -> list[np.ndarray]:
    return np.split(idx, np.nonzero(np.diff(idx) > gap)[0] + 1) if len(idx) else []


def _video(kind: str, s: Signals, a: int, b: int, **raw: float) -> Candidate:
    return Candidate(kind, s.time(a), s.time(b), a, b, {k: float(v) for k, v in raw.items()})


def odd_frames(s: Signals, longest: int = 3) -> list[Candidate]:
    """Runs of 1 to 3 frames that differ from both sides while both sides agree."""
    n = s.n
    med, bmed, smed = local_median(s.diff[0]), local_median(s.local[0]), local_median(s.shape[0])
    found: list[tuple[float, int, int, dict[str, float]]] = []
    for r in range(1, longest + 1):
        if n < r + 3:
            break
        i = np.arange(1, n - r)
        j = i + r
        enter, leave, back = s.diff[0][i], s.diff[0][j], s.diff[r][j]
        lo = np.minimum(enter, leave)
        whole = (lo > 1.8 + 1.4 * med[i]) & (lo > 1.3 * back)
        benter, bleave, bback = s.local[0][i], s.local[0][j], s.local[r][j]
        blo = np.minimum(benter, bleave)
        part = (blo > 14 + 1.8 * bmed[i]) & (blo > 1.35 * bback) & (lo > 0.35)
        # Same structure, other brightness: that is flicker or a flash, unless it is close to black.
        sback = s.shape[r][j]
        slo = np.minimum(s.shape[0][i], s.shape[0][j])
        dark = np.max([s.luma[i + k] for k in range(r)], axis=0)
        side = np.minimum(s.luma[i - 1], s.luma[j])
        black = (dark < 10) & (side > dark + 5)
        structure = slo > 1.2 * sback + 0.03
        jump = np.abs(s.luma[i] - (s.luma[i - 1] + s.luma[j]) / 2)
        flash = jump > 22
        inner = np.zeros(len(i), np.float32)
        for k in range(1, r):
            inner = np.maximum(inner, s.diff[0][i + k])
        ok = (whole | part) & (structure | black | flash) & (inner < 0.8 * lo + 1)
        for q in np.nonzero(ok)[0]:
            a = int(i[q])
            ratio = float(lo[q] / (back[q] + 0.5))
            bratio = float(blo[q] / (bback[q] + 2))
            found.append(
                (max(ratio, bratio) / r, a, a + r, {
                    "amp": lo[q], "ratio": ratio, "block": blo[q], "block_ratio": bratio,
                    "shape": slo[q], "shape_ratio": slo[q] / (sback[q] + 0.03), "jump": s.luma[a] - side[q],
                    "over": lo[q] / (med[a] + 0.5), "black": float(black[q]), "at_cut": 0.0,
                    "texture": s.contrast[a], "smed": smed[a],
                })
            )  # fmt: skip
    found.sort(key=lambda x: -x[0])
    taken = np.zeros(n + 1, bool)
    out: list[Candidate] = []
    for _, a, b, raw in found:
        if taken[max(0, a - 1) : b + 1].any():
            continue
        taken[a:b] = True
        out.append(_video("black" if raw["black"] else "glitch", s, a, b, **raw))
    return out


def black_runs(s: Signals, used: set[int]) -> list[Candidate]:
    """Black for up to half a second with a hard edge on at least one side."""
    out: list[Candidate] = []
    dark = np.nonzero((s.luma < 8) & (s.contrast < 6))[0]
    for g in _groups(dark, 1):
        a, b = int(g[0]), int(g[-1]) + 1
        if a in used or a < 2 or b > s.n - 2 or (s.time(b) - s.time(a)) > 0.5:
            continue
        before, after = s.luma[a - 1], s.luma[b]
        if min(before, after) < 12:
            continue
        lag = b - a
        back = s.diff[lag][b] if lag < len(s.diff) else 50.0
        amp = min(s.diff[0][a], s.diff[0][b])
        out.append(
            _video("black", s, a, b, amp=amp, ratio=amp / (back + 0.5), block=amp, block_ratio=1, shape=1, shape_ratio=1,
                   jump=s.luma[a] - min(before, after), over=amp, black=1, at_cut=float(back > 0.6 * amp),
                   texture=s.contrast[a], smed=0)
        )  # fmt: skip
    return out


def stray_frames(s: Signals, used: set[int]) -> list[Candidate]:
    """One or two frames that belong to neither shot, left over at a cut."""
    d, sh = s.diff[0], s.shape[0]
    med = local_median(d)
    out: list[Candidate] = []
    for i in np.nonzero((d > 6) & (d > 3 * med + 2) & (sh > 0.15))[0]:
        i = int(i)
        for r in (1, 2):
            j = i + r
            if i < 3 or j + 2 >= s.n or used & set(range(i - 1, j + 2)):
                continue
            quiet = max(d[i - 1], d[i - 2], d[j + 1], d[j + 2], d[i + 1] if r == 2 else 0)
            lo = min(d[i], d[j])
            if lo > 6 and lo > 3 * quiet + 1.5 and sh[j] > 0.15 and s.diff[r][j] > 0.6 * lo:
                out.append(
                    _video("glitch", s, i, j, amp=lo, ratio=lo / (s.diff[r][j] + 0.5), block=min(s.local[0][i], s.local[0][j]),
                           block_ratio=1, shape=min(sh[i], sh[j]), shape_ratio=1, jump=s.luma[i] - (s.luma[i - 1] + s.luma[j]) / 2,
                           over=lo / (med[i] + 0.5), black=float(s.luma[i] < 10), at_cut=1, texture=s.contrast[i], smed=0)
                )  # fmt: skip
                used.update(range(i - 1, j + 1))
                break
    return out


def freezes(s: Signals, odd: set[int]) -> list[Candidate]:
    """The picture stops while the shot was moving, then jumps to where it should have been."""
    d, b = s.diff[0].copy(), s.local[0].copy()
    touched = odd | {i + 1 for i in odd}
    for i in touched:
        if i < s.n:
            d[i] = b[i] = np.nan
    ok = ~np.isnan(d)
    if ok.sum() < 8:
        return []
    d = np.interp(np.arange(s.n), np.nonzero(ok)[0], d[ok]).astype(np.float32)
    b = np.interp(np.arange(s.n), np.nonzero(ok)[0], b[ok]).astype(np.float32)
    med, bmed = local_median(d, 12), local_median(b, 12)
    still = ((d < 0.10) | (d < 0.10 * med)) & ((b < 0.7) | (b < 0.10 * bmed))
    still[0] = False
    out: list[Candidate] = []
    for g in _groups(np.nonzero(still)[0], 1):
        a, e = int(g[0]), int(g[-1]) + 1  # frames a..e-1 repeat frame a-1
        if e - a < 2 or a < 4 or e >= s.n - 2:
            continue
        before = float(np.median(d[max(1, a - 10) : a]))
        after = float(np.median(d[e + 1 : e + 11]))
        lbefore = float(np.median(b[max(1, a - 10) : a]))
        lafter = float(np.median(b[e + 1 : e + 11]))
        jump, ljump = float(d[e]), float(b[e])
        moving = min(before, after) > 0.12 or min(lbefore, lafter) > 1.0
        if not moving or (jump < 1.1 * min(before, after) and ljump < 1.1 * min(lbefore, lafter)):
            continue
        out.append(
            _video("freeze", s, a, e, amp=jump, ratio=jump / (after + 0.1), block=ljump, block_ratio=ljump / (lafter + 0.5),
                   before=before, after=after, move=min(lbefore, lafter), exact=float(d[a:e].mean()),
                   shape=s.shape[0][e], frames=e - a)
        )  # fmt: skip
    return out


def flickers(s: Signals, odd: list[Candidate], cuts: list[int]) -> list[Candidate]:
    """Brightness that alternates up and down from frame to frame."""
    n = s.n
    if n < 14:
        return []
    luma = s.luma.copy()
    for c in odd:
        if c.f1 < n:
            luma[c.f0 : c.f1] = np.linspace(luma[c.f0 - 1], luma[c.f1], c.f1 - c.f0 + 2)[1:-1]
    lg = np.log(luma + 3)
    q = np.r_[0, np.diff(lg)].astype(np.float64)
    q[cuts] = 0
    hp = np.r_[0, np.diff(q)] / 2
    for k in cuts:
        hp[k] = hp[min(n - 1, k + 1)] = 0
    box = np.ones(9) / 9
    energy = np.convolve(np.abs(hp), box, "same")
    turn = np.r_[0, (q[1:] * q[:-1] < 0) & (np.minimum(np.abs(q[1:]), np.abs(q[:-1])) > 0.002)].astype(float)
    alt = np.convolve(turn, box, "same")
    out: list[Candidate] = []
    for g in _groups(np.nonzero((energy > 0.009) & (alt > 0.55))[0], 6):
        a, b = int(g[0]), int(g[-1]) + 1
        if b - a < 5:
            continue
        seg = slice(a, b)
        out.append(
            _video("flicker", s, a, b, amp=100 * np.abs(hp[seg]).mean(), ratio=energy[seg].mean() / (np.median(energy) + 0.002),
                   alternation=alt[seg].mean(), frames=b - a, even=np.abs(hp[seg]).std() / (np.abs(hp[seg]).mean() + 1e-6),
                   level=float(s.luma[seg].mean()), shape=s.shape[0][seg].mean(), rate=s.fps / 2)
        )  # fmt: skip
    return out


def strobes(s: Signals, odd: list[Candidate]) -> tuple[list[Candidate], list[Candidate]]:
    """Many odd frames close together are one event (a strobe or a burst), not many."""
    if len(odd) < 3:
        return [], odd
    odd = sorted(odd, key=lambda c: c.f0)
    gap = max(4, round(0.34 * s.fps))
    groups: list[list[Candidate]] = [[odd[0]]]
    for c in odd[1:]:
        if c.f0 - groups[-1][-1].f1 <= gap:
            groups[-1].append(c)
        else:
            groups.append([c])
    keep, made = [], []
    for g in groups:
        if len(g) < 3:
            keep += g
            continue
        a, b = g[0].f0, g[-1].f1
        steps = np.diff([c.f0 for c in g])
        jumps = np.array([c.raw["jump"] for c in g])
        made.append(
            _video("flicker", s, a, b, amp=100 * np.abs(np.diff(np.log(s.luma[a:b] + 3))).mean() if b - a > 1 else 0,
                   ratio=10, alternation=len(g) * 2 / (b - a), frames=b - a, even=steps.std() / (steps.mean() + 1e-6),
                   level=float(s.luma[a:b].mean()), shape=np.mean([c.raw["shape"] for c in g]), rate=s.fps / max(1, steps.mean()),
                   strobe=len(g), jump=np.abs(jumps).mean())
        )  # fmt: skip
    return made, keep


def _sound(kind: str, s: Signals, h0: int, h1: int, **raw: float) -> Candidate:
    a, b = h0 * HOP_S, h1 * HOP_S
    return Candidate(kind, a, b, s.frame_at(a), s.frame_at(b) + 1, {k: float(v) for k, v in raw.items()})


def dropouts(s: Signals) -> list[Candidate]:
    """Sound that falls to nothing and comes back within a second, with a hard edge."""
    pk, rms = s.peak, s.rms
    n = len(pk)
    out: list[Candidate] = []
    if n < 100:
        return out
    db = 20 * np.log10(rms + 1e-7)
    quiet = np.nonzero(pk < 10 ** (-54 / 20))[0]
    for g in _groups(quiet, 1):
        a, b = int(g[0]), int(g[-1]) + 1
        if b - a < 4 or a < 12 or b > n - 12 or (b - a) * HOP_S > 1.0:
            continue
        left, right = db[max(0, a - 40) : a], db[b : b + 40]
        near = min(float(db[max(0, a - 3) : a].max()), float(db[b : b + 3].max()))
        level = min(float(np.percentile(left, 70)), float(np.percentile(right, 70)))
        if level < -48:
            continue
        floor = float(db[a:b].mean())
        natural = float(np.percentile(db, 3))
        out.append(
            _sound("dropout", s, a, b, amp=level - floor, edge=near - floor, near=near, level=level, floor=floor,
                   below=natural - floor, frames=b - a, ratio=near - level)
        )  # fmt: skip
    return out


def _blasts(s: Signals) -> list[tuple[int, int]]:
    """Moments that reach full scale, far louder than both sides, and start and stop abruptly.

    A wrong gain can cut off so few peaks that hardly any sample is flat. A drum or an explosion starts as hard but dies away.
    """
    db = 20 * np.log10(s.rms + 1e-5)
    n = len(db)
    longest, reach, smear, side = 200, 40, 5, 45  # hops of 5 ms; lossy sound smears an edge over about 20 ms
    out: list[tuple[int, int]] = []
    for g in _groups(np.nonzero(s.peak >= 0.97)[0], 30):
        a, b = int(g[0]), int(g[-1]) + 1
        if b - a > longest:
            continue
        limit = float(np.median(db[a:b])) - BLAST
        while a > max(0, g[0] - reach) and db[a - 1] > limit:
            a -= 1
        while b < min(n, g[-1] + reach) and db[b] > limit:
            b += 1
        if a < side or b > n - side or not 6 <= b - a <= longest:
            continue
        if max(db[a - side : a - smear].max(), db[b + smear : b + side].max()) < limit:
            out.append((a, b))
    return out


def clips(s: Signals) -> list[Candidate]:
    """Flat-topped sound at full scale, and blasts that reach full scale."""
    n = len(s.flat)
    out: list[Candidate] = []
    if n < 100:
        return out
    hot = np.nonzero(s.flat > 0.10)[0]
    typical = float(np.percentile(s.peak, 95))
    share = len(hot) / n
    med = float(np.median(20 * np.log10(s.rms + 1e-5)))
    flat = [(g, int(g[0]), int(g[-1]) + 1, 0) for g in _groups(hot, 30) if len(g) >= 3]
    blasts = [(np.arange(a, b), a, b, 1) for a, b in _blasts(s) if not any(a < y and x < b for _, x, y, _ in flat)]
    for g, a, b, blast in flat + blasts:
        around = np.r_[s.rms[max(0, a - 200) : max(0, a - 4)], s.rms[b + 4 : b + 200]]
        near = float(np.median(20 * np.log10(around + 1e-5))) if len(around) else med
        lev = float(20 * np.log10(s.rms[g].mean() + 1e-5))
        fl = s.flat[g]
        out.append(
            _sound("clip", s, a, b, amp=100 * fl.mean(), top=100 * np.percentile(fl, 90), level=lev, over=lev - near, above=lev - med,
                   density=len(g) / (b - a), share=100 * share, typical=typical, frames=b - a, ratio=lev - near, blast=blast)
        )  # fmt: skip
    return out


def detect(s: Signals) -> tuple[list[Candidate], Rhythm]:
    odd = odd_frames(s)
    used = {f for c in odd for f in range(c.f0, c.f1 + 1)}
    odd += black_runs(s, used)
    used |= {f for c in odd for f in range(c.f0, c.f1 + 1)}
    odd += stray_frames(s, used)
    frames = {f for c in odd for f in range(c.f0, c.f1)}
    rhythm = analyse(s, frames | {c.f1 for c in odd})
    burst, single = strobes(s, odd)
    fl = [c for c in flickers(s, odd, rhythm.cuts) if not any(c.f0 < x.f1 and x.f0 < c.f1 for x in burst)]
    fz = freezes(s, frames)
    out = single + burst + fl + fz
    if s.info.has_audio:
        out += dropouts(s) + clips(s)
    out.sort(key=lambda c: (c.start, c.kind))
    return out, rhythm
