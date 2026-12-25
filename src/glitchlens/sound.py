"""Sound repairs. All functions work on (samples, channels) float arrays."""

from __future__ import annotations

import numpy as np

from .media import F32

ORDER = 40


def _ar(x: np.ndarray, order: int = ORDER) -> np.ndarray:
    """Prediction coefficients a[0]=1 from the autocorrelation method."""
    n = len(x)
    size = 1 << int(np.ceil(np.log2(2 * n)))
    r = np.fft.irfft(np.abs(np.fft.rfft(x * np.hanning(n), size)) ** 2)[: order + 1]
    idx = np.abs(np.arange(order)[:, None] - np.arange(order)[None])
    m = r[idx] + np.eye(order) * (r[0] * 1e-6 + 1e-12)
    return np.asarray(np.r_[1.0, -np.linalg.solve(m, r[1:])])


def declip(x: F32, a: int, b: int, rate: int) -> tuple[F32, float]:
    """Rebuild flat tops from the samples around them (Janssen's method), then return the passage to
    the loudness of its surroundings. Gives the passage and the share of samples that was lost."""
    seg = x[a:b].astype(np.float64)
    lost_total = 0.0
    n = 1024
    for ch in range(x.shape[1]):
        y = seg[:, ch]
        for s in range(0, len(y), n):
            z = y[s : s + n]
            if len(z) < 4 * ORDER:
                continue
            pk = min(1.0, float(np.abs(z).max()))  # lossy sound decodes to a little above full scale
            bad = np.abs(z) > 0.955 * pk if pk > 0.5 else np.zeros(len(z), bool)
            k = np.nonzero(bad)[0]
            if not 3 <= len(k) <= 0.75 * len(z):
                continue
            lost_total += len(k)
            w = z.copy()
            for _ in range(3):
                c = _ar(w)
                full = np.convolve(c, c[::-1])[ORDER:]  # b_0..b_p of the normal equations
                lag = np.abs(k[:, None] - k[None])
                m = np.where(lag <= ORDER, full[np.minimum(lag, ORDER)], 0.0) + np.eye(len(k)) * 1e-6
                known = w.copy()
                known[k] = 0
                sym = np.r_[full[::-1], full[1:]]
                rhs = -np.convolve(known, sym, "same")[k]
                w[k] = np.linalg.solve(m, rhs)
            # a rebuilt peak can only be higher than the clipping level, on the same side
            w[k] = np.sign(z[k]) * np.clip(np.abs(w[k]), np.minimum(np.abs(z[k]), pk), 3.0 * pk)
            y[s : s + n] = w
        seg[:, ch] = y
    side = np.concatenate([x[max(0, a - rate // 2) : a], x[b : b + rate // 2]])
    level = np.sqrt((side.astype(np.float64) ** 2).mean()) if len(side) else 0.1
    now = np.sqrt((seg**2).mean()) + 1e-9
    gain = min(1.0, 1.15 * level / now) if level > 1e-3 else 1.0
    gain = min(gain, 0.98 / (np.abs(seg).max() + 1e-9))
    return (seg * gain).astype(np.float32), lost_total / max(1, seg.size)


def fill_gap(x: F32, a: int, b: int, rate: int) -> F32 | None:
    """Fill a gap with the nearby passage whose edges match best, cross-faded at both ends. None if there is no such passage."""
    ln, edge = b - a, rate // 100
    lo, hi = max(0, a - 3 * rate // 2), min(len(x), b + 3 * rate // 2)
    mono = x.mean(1).astype(np.float64)
    need = ln + 2 * edge
    head, tail = mono[a - edge : a], mono[b : b + edge]
    best, at = -np.inf, None
    hop = max(1, rate // 200)
    side = np.sqrt(((head**2).mean() + (tail**2).mean()) / 2) + 1e-9
    for s0, s1 in ((lo, a - need), (b, hi - need)):
        if s1 <= s0:
            continue
        z = mono[s0 : s1 + need]
        energy = np.cumsum(np.r_[0, z**2])
        m = s1 - s0
        c1 = np.correlate(z[: m + edge], head, "valid")[:m]
        c2 = np.correlate(z[need - edge : need - edge + m + edge], tail, "valid")[:m]
        e = energy[edge : m + edge] - energy[:m] + energy[need : need + m] - energy[need - edge : need - edge + m]
        # an earlier silence would match nothing: ask for a passage with real sound in it
        body = (energy[need : need + m] - energy[:m]) / need
        q = (c1 + c2[: len(c1)]) / np.sqrt(e + 1e-9)
        q[body < 0.05 * ((head**2).mean() + (tail**2).mean() + 1e-12)] = -np.inf
        # a passage with another hole in it has loud edges too, so it could look like the best match
        lows = np.sqrt(np.add.reduceat(z**2, np.arange(0, len(z), hop)) / hop) < 0.02 * side
        holes = np.cumsum(np.r_[0, lows[: len(z) // hop]])
        first = np.arange(m) // hop
        last = np.minimum((np.arange(m) + need) // hop, len(holes) - 1)
        q[holes[last] - holes[np.minimum(first, last)] > 0] = -np.inf
        i = int(np.argmax(q))
        if q[i] > best:
            best, at = float(q[i]), s0 + i
    out = x[a - edge : b + edge].copy()
    if at is None:
        return None
    src = x[at : at + need].copy()
    up = np.sin(np.linspace(0, np.pi / 2, edge))[:, None] ** 2
    out[edge:-edge] = src[edge:-edge]
    out[:edge] = out[:edge] * (1 - up) + src[:edge] * up
    out[-edge:] = out[-edge:] * up + src[-edge:] * (1 - up)
    return out.astype(np.float32)
