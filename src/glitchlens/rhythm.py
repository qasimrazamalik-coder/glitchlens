"""Cuts, beats and sound onsets: the timing an editor works with."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from numpy.lib.stride_tricks import sliding_window_view

from .media import F32, F64, Signals

STEP = 0.01  # one onset value every 10 ms


@dataclass
class Rhythm:
    cuts: list[int]  # frame index of the first frame of each new shot
    beats: F64  # seconds
    beat_strength: float  # 0 = no steady pulse, about 1 = very steady
    onset_z: F32  # onset strength in units of this video's own variation


def local_median(x: F32, half: int = 8) -> F32:
    if len(x) < 2:
        return x.copy()
    p = np.pad(x, half, mode="reflect" if len(x) > half else "edge")
    out: F32 = np.median(sliding_window_view(p, 2 * half + 1), axis=1).astype(np.float32)
    return out


def find_cuts(s: Signals, skip: set[int]) -> list[int]:
    """A cut is a lasting change of picture. A fast object also gives a big difference, but the
    frames around it keep changing just as much, and the overall layout stays alike."""
    d, sh = s.diff[0], s.shape[0]
    if s.n < 4:
        return []
    med = local_median(d)
    smed = local_median(sh)
    out: list[int] = []
    for i in np.nonzero((d > 5) & (d > 2.5 * med + 2))[0]:
        i = int(i)
        if i < 1 or i in skip:
            continue
        if sh[i] < 0.22 or sh[i] < 2.2 * smed[i]:
            continue
        around = [d[j] for j in range(max(1, i - 3), min(s.n, i + 4)) if j != i and j not in skip]
        if around and d[i] < 1.8 * max(around):
            continue
        # the new picture must stay: two frames later it still differs from the frame before the cut
        j = min(s.n - 1, i + 2)
        lag = j - (i - 1)
        if lag <= 4 and s.shape[lag - 1][j] < 0.6 * sh[i]:
            continue
        if out and i - out[-1] < 3:
            continue
        out.append(i)
    return out


def track_beats(onset: F32) -> tuple[F64, float]:
    """Tempo from autocorrelation, then dynamic programming for the beat positions."""
    n = len(onset)
    if n < 400 or onset.max() <= 0:
        return np.zeros(0), 0.0
    x = onset - np.convolve(onset, np.ones(100) / 100, "same")
    x = np.maximum(x, 0)
    x = np.convolve(x / (x.std() + 1e-9), np.hanning(7) / np.hanning(7).sum(), "same")
    size = 1 << int(np.ceil(np.log2(2 * n)))
    y = x - x.mean()
    ac = np.fft.irfft(np.abs(np.fft.rfft(y, size)) ** 2)[:220]
    ac = ac / (ac[0] + 1e-9)
    lags = np.arange(27, 110)  # 222 down to 55 beats per minute
    prior = np.exp(-0.5 * (np.log2(lags / 50) / 0.9) ** 2)
    score = (ac[lags] + 0.5 * ac[np.minimum(2 * lags, 219)]) * prior
    period = int(lags[np.argmax(score)])
    strength = float(np.clip(ac[period] * 2.5, 0, 1))
    dp = x.copy()
    back = np.full(n, -1)
    lo, hi = period // 2, period * 2
    pen = -80.0 * np.log(np.arange(lo, hi + 1) / period) ** 2 / 4
    for i in range(lo, n):
        a = max(0, i - hi)
        w = dp[a : i - lo + 1][::-1] + pen[: i - lo + 1 - a]
        k = int(np.argmax(w))
        if w[k] > 0:
            dp[i] += w[k]
            back[i] = i - lo - k
    i = int(np.argmax(dp[-hi:])) + n - min(hi, n)
    beats = []
    while i >= 0:
        beats.append(i)
        i = int(back[i])
    return np.array(beats[::-1], np.float64) * STEP, strength


def analyse(s: Signals, skip: set[int]) -> Rhythm:
    cuts = find_cuts(s, skip)
    beats, strength = track_beats(s.onset)
    o = s.onset
    z = (o - np.median(o)) / (1.4826 * np.median(np.abs(o - np.median(o))) + 0.02) if len(o) else o
    return Rhythm(cuts, beats, strength, np.minimum(z, 30).astype(np.float32))
