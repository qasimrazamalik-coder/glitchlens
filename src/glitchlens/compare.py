"""Play the original and the repaired file side by side and say what differs outside the repairs.

The scan keeps only tiny grey pictures and loudness, which cannot show lost colour, blur, swapped channels or a
small object. This second pass looks at colour pictures and at the spectrum of every sound track.
"""

from __future__ import annotations

from collections.abc import Iterator
from itertools import pairwise
from pathlib import Path
from typing import Any

import av
import cv2
import numpy as np

from .media import RATE, THREADS, Signals, audio_blocks, decode_frames, open_media, small_size

SIDE = 320  # pictures are compared at this size, in cells of 8 pixels
CELL = 8
COLOUR = 14.0  # largest change of the mean colour of one cell, 0..255; 50 good repairs of real footage stayed under 6, strong synthetic colours reach 12
SHARP = 0.75  # share of the fine detail that must be left; the same 50 kept all of it
BAND_DB = 6.0  # typical change of one frequency band
MOMENT = 0.25  # share of the sound of one tenth of a second that may differ; 50 good repairs stayed under 0.06
SPAN = RATE // 10  # sound is compared in tenths of a second
LOW = 6  # 48 kHz is reduced to 8 kHz to measure sync
WINDOW = 60  # seconds of sound used at each end to measure sync


def _detail(f: Any) -> float:
    """Fine detail at full size, where blur and scaling show."""
    g = f.reformat(format="gray").to_ndarray()
    h, w = g.shape
    g = g[max(0, h // 2 - 540) : h // 2 + 540, max(0, w // 2 - 960) : w // 2 + 960]
    return float(np.abs(cv2.Laplacian(g, cv2.CV_16S)).mean())


def _pictures(path: Path, size: tuple[int, int]) -> Iterator[tuple[np.ndarray, Any]]:
    with open_media(path) as c:
        v = c.streams.video[0]
        v.codec_context.thread_type, v.codec_context.thread_count = "AUTO", THREADS
        for f in decode_frames(c, v, []):
            small = f.reformat(width=size[0], height=size[1], format="rgb24", interpolation="AREA").to_ndarray()
            yield cv2.resize(small, (max(1, size[0] // CELL), max(1, size[1] // CELL)), interpolation=cv2.INTER_AREA).astype(np.int16), f


def picture_changes(s0: Signals, s1: Signals) -> tuple[np.ndarray, np.ndarray]:
    """Per frame: the largest change of the mean colour of one small area, and the share of fine detail that is left."""
    size = small_size(s0.info.width, s0.info.height, SIDE)
    n = min(s0.n, s1.n)
    area, sharp = np.zeros(n), np.full(n, np.nan)
    for i, ((x, f), (y, g)) in enumerate(zip(_pictures(s0.info.path, size), _pictures(s1.info.path, size), strict=False)):
        if i >= n:
            break
        area[i] = np.abs(x - y).max()
        if i % 5 == 0:
            sharp[i] = (_detail(g) + 0.5) / (_detail(f) + 0.5)
    return area, sharp


def picture_problems(area: np.ndarray, sharp: np.ndarray, free: np.ndarray, times: np.ndarray) -> tuple[list[str], list[str]]:
    out, facts = [], []
    at = int(np.argmax(np.where(free, area, 0)))
    if area[at] > COLOUR and free[at]:
        out.append(f"part of the picture changed outside the repairs, by up to {area[at]:.0f} of 255 at {times[at]:.2f} s")
    else:
        facts.append(f"picture outside the repairs unchanged (no small area differs by more than {area[at] if free[at] else 0:.0f} of 255)")
    left = sharp[free & ~np.isnan(sharp)]
    if len(left) and float(np.median(left)) < SHARP:
        out.append(f"the picture lost fine detail: {np.median(left):.0%} is left")
    return out, facts


def _bands() -> np.ndarray:
    f = np.fft.rfftfreq(SPAN, 1 / RATE)
    edges = [60, 200, 500, 1000, 2000, 4000, 7000, 10000]
    m = np.stack([(f >= lo) & (f < hi) for lo, hi in pairwise(edges)]).astype(np.float32)
    return np.asarray(m / m.sum(1, keepdims=True))


def _spectrum(path: Path, track: int, start: float, length: float) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Band levels in dB as (tenth of a second, left, right and both, band), and 8 kHz mono sound of the first and last minute."""
    m, rest = _bands(), np.zeros((0, 2), np.float32)
    rows: list[np.ndarray] = []
    head: list[np.ndarray] = []
    tail: list[np.ndarray] = []
    late = max(0, int((length - WINDOW) * 10))
    for block in audio_blocks(path, [], start, track):
        rest = np.concatenate([rest, block])
        k = len(rest) // SPAN
        if not k:
            continue
        x = rest[: k * SPAN].reshape(k, SPAN, 2)
        rest = rest[k * SPAN :]
        x = np.concatenate([x, x.mean(2, keepdims=True)], 2)
        p = np.abs(np.fft.rfft(x, axis=1)).astype(np.float32) ** 2 / SPAN**2
        low = x[..., 2].reshape(k, -1, LOW).mean(2)
        for j in range(k):
            if len(rows) < WINDOW * 10:
                head.append(low[j])
            if len(rows) >= late:
                tail.append(low[j])
            rows.append(10 * np.log10(np.einsum("fc,bf->cb", p[j], m) + 1e-11))
    if not rows:
        return np.zeros((0, 3, len(m))), np.zeros(0, np.float32), np.zeros(0, np.float32)
    return np.stack(rows), np.concatenate(head), np.concatenate(tail)


def shift_seconds(a: np.ndarray, b: np.ndarray, use: np.ndarray) -> float | None:
    """How much later b plays than a, from 8 kHz sound; None if the two do not clearly match anywhere."""
    n = min(len(a), len(b), len(use) * SPAN // LOW)
    keep = np.repeat(use, SPAN // LOW)[:n]
    x, y = np.where(keep, a[:n], 0).astype(np.float64), np.where(keep, b[:n], 0).astype(np.float64)
    e = float(np.sqrt((x**2).sum() * (y**2).sum()))
    if n < 8000 or e < 1e-6 * n:
        return None
    size = 1 << (2 * n - 1).bit_length()
    c = np.fft.irfft(np.conj(np.fft.rfft(x, size)) * np.fft.rfft(y, size), size) / e
    reach = min(n - 1, 16000)  # two seconds
    c = np.concatenate([c[-reach:], c[: reach + 1]])
    best = int(np.argmax(c))
    if c[best] < 0.5:
        return None
    if c[reach] > 0.95 * c[best]:
        return 0.0  # a steady tone matches itself at many places: the smallest shift is the honest answer
    return (best - reach) * LOW / RATE


def _tracks(path: Path) -> tuple[int, int]:
    with open_media(path) as c:
        return len(c.streams.audio), len(c.streams.subtitles)


def sound_problems(s0: Signals, s1: Signals, spans: list[tuple[float, float]]) -> tuple[list[str], list[str]]:
    out, facts = [], []
    (n0, t0), (n1, t1) = _tracks(s0.info.path), _tracks(s1.info.path)
    if n1 < n0:
        out.append(f"{n0 - n1} of {n0} sound tracks {'is' if n0 - n1 == 1 else 'are'} missing")
    if t1 < t0:
        out.append(f"{t0 - t1} of {t0} subtitle tracks {'is' if t0 - t1 == 1 else 'are'} missing")
    synced = False
    for k in range(min(n0, n1)):
        name = "the sound" if n0 == 1 else f"sound track {k + 1}"
        try:
            a, h0, e0 = _spectrum(s0.info.path, k, s0.t0, s0.duration)
            b, h1, e1 = _spectrum(s1.info.path, k, s1.t0, s0.duration)
        except (av.FFmpegError, ValueError):
            facts.append(f"{name} could not be compared")
            continue
        n = min(len(a), len(b))
        if n < 5:
            continue
        use = np.ones(n, bool)
        if k == 0:  # only the first track is ever repaired
            for x, y in spans:
                use[max(0, int(x * 10) - 1) : int(y * 10) + 2] = False
        late = max(0, int((s0.duration - WINDOW) * 10))
        shifts = [x for x in (shift_seconds(h0, h1, use), shift_seconds(e0, e1, use[late:]) if late else None) if x is not None]
        shift = max(shifts, key=abs, default=0.0)
        if abs(shift) > 0.015:
            out.append(f"{name} moved by {shift * 1000:.0f} ms against the picture")
            continue
        synced |= bool(shifts)
        a, b = a[:n][use], b[:n][use]
        if len(a) < 3:
            continue
        real = a > np.maximum(a.max(axis=(0, 2), keepdims=True) - 55, -85)  # encoders may drop what is far too quiet to hear
        d = np.where(real, np.abs(a - b), np.nan)
        busy = real.mean(0) > 0.2
        typical = np.array([[np.nanmedian(d[:, c, j]) if busy[c, j] else 0.0 for j in range(d.shape[2])] for c in range(d.shape[1])])
        if typical.max() > BAND_DB:
            j = int(np.argmax(typical)) % typical.shape[1]
            out.append(f"{name} changed outside the repairs: {('low', 'low', 'low', 'middle', 'middle', 'high', 'high')[j]} tones differ by {typical.max():.0f} dB")
            continue
        x, y = 10 ** (a / 20), 10 ** (b / 20)
        loud = np.maximum(x, y).sum((1, 2))
        part = np.abs(x - y).sum((1, 2)) / (loud + 0.2 * np.median(loud) + 1e-4)
        if part.max() > MOMENT:
            out.append(f"{name} changed outside the repairs at {np.flatnonzero(use)[int(np.argmax(part))] / 10:.1f} s")
    if synced and not any("moved" in x for x in out):
        facts.append("picture and sound still in sync")
    return out, facts
