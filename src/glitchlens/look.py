"""Small pictures for the cases that measurements alone cannot settle.

Each case is one strip: before, during and after, with motion trails, plus the curve that raised
the alarm. The number of cases and the picture size follow from a token budget.
"""

from __future__ import annotations

import math
from collections.abc import Iterable
from itertools import pairwise
from pathlib import Path
from typing import Any

import av
import cv2
import numpy as np

from .detect import HOP_S, Candidate
from .media import THREADS, Signals, open_media

WIDTH = 784  # pixels, 28 patches
CURVE = 56
SOUND = ("dropout", "clip")
PATCH = 28  # Claude counts one visual token per 28 x 28 pixel patch
FONT = cv2.FONT_HERSHEY_SIMPLEX
BG, INK, DIM = (24, 24, 24), (235, 235, 235), (150, 150, 150)
RED, GREEN, YELLOW = (80, 80, 255), (120, 220, 120), (0, 220, 255)


def tokens(width: int, height: int) -> int:
    return math.ceil(width / PATCH) * math.ceil(height / PATCH)


def grab(path: Path, s: Signals, wanted: Iterable[int], long_side: int = 480) -> dict[int, np.ndarray]:
    """Decode chosen frames as small upright BGR pictures, seeking between distant ones."""
    todo = sorted(set(wanted))
    out: dict[int, np.ndarray] = {}
    if not todo:
        return out
    w0, h0 = s.info.width, s.info.height
    k = min(1.0, long_side / max(w0, h0))
    size = (max(16, round(w0 * k / 2) * 2), max(16, round(h0 * k / 2) * 2))
    with open_media(path) as c:
        v = c.streams.video[0]
        v.codec_context.thread_type, v.codec_context.thread_count = "AUTO", THREADS
        groups: list[list[int]] = [[todo[0]]]
        for i in todo[1:]:
            if s.times[i] - s.times[groups[-1][-1]] > 4:
                groups.append([i])
            else:
                groups[-1].append(i)
        for g in groups:
            t = s.t0 + float(s.times[g[0]])
            try:
                c.seek(int(max(0.0, t - 0.2) / v.time_base), stream=v, backward=True)
            except av.FFmpegError:
                c.seek(0)
            left = set(g)
            try:
                for f in c.decode(v):
                    if f.time is None:
                        continue
                    i = int(np.argmin(np.abs(s.times + s.t0 - float(f.time))))
                    if i in left and abs(float(s.times[i]) + s.t0 - float(f.time)) < 0.6 / s.fps:
                        x = f.reformat(width=size[0], height=size[1], format="bgr24", interpolation="AREA").to_ndarray()
                        out[i] = np.ascontiguousarray(np.rot90(x, -s.info.rotation // 90)) if s.info.rotation else x
                        left.discard(i)
                    if not left or f.time > s.t0 + s.times[g[-1]] + 1:
                        break
            except av.FFmpegError:
                continue
    return out


def _text(im: np.ndarray, s: str, x: int, y: int, k: float = 0.42, col: tuple[int, int, int] = INK) -> None:
    cv2.putText(im, s.encode("ascii", "replace").decode(), (x, y), FONT, k, col, 1, cv2.LINE_AA)


def trails(frames: list[np.ndarray]) -> np.ndarray:
    """Draw where points moved during the given frames onto the last one."""
    im = frames[-1].copy()
    grey = [cv2.cvtColor(f, cv2.COLOR_BGR2GRAY) for f in frames]
    p = cv2.goodFeaturesToTrack(grey[0], 40, 0.02, max(8, im.shape[1] // 16))
    if p is None or len(frames) < 2:
        return im
    path = [p]
    good = np.ones(len(p), bool)
    for a, b in pairwise(grey):
        q, st, _ = cv2.calcOpticalFlowPyrLK(a, b, path[-1], None, winSize=(17, 17))
        good &= st[:, 0] == 1
        path.append(q)
    xy = np.array(path)[:, :, 0]
    far = np.linalg.norm(xy[-1] - xy[0], axis=1)
    for i in np.nonzero(good & (far > 1.5) & (far < im.shape[1] / 3))[0]:
        cv2.polylines(im, [xy[:, i].astype(np.int32)], False, YELLOW, 1, cv2.LINE_AA)
        cv2.circle(im, (int(xy[-1, i, 0]), int(xy[-1, i, 1])), 2, RED, -1)
    return im


def pick_frames(c: Candidate, s: Signals, count: int) -> list[int]:
    """Before, during and after, then whichever frames differ most from those already chosen."""
    last = s.n - 1
    base = [max(0, c.f0 - 1), min(last, c.f0), min(last, c.f1)]
    if c.f1 - c.f0 > 2 and count > 3:
        base.insert(2, (c.f0 + c.f1) // 2)
    chosen = list(dict.fromkeys(base))[:count]
    lo, hi = max(0, c.f0 - 4), min(last, c.f1 + 3)
    pool = [i for i in range(lo, hi + 1) if i not in chosen]
    th = s.thumbs.reshape(s.n, -1).astype(np.int16)
    while len(chosen) < count and pool:
        new = max(pool, key=lambda i: min(float(np.abs(th[i] - th[j]).mean()) for j in chosen))
        chosen.append(new)
        pool.remove(new)
    return sorted(chosen)


def _curve(im: np.ndarray, y: np.ndarray, x0: int, y0: int, w: int, h: int, span: tuple[float, float], name: str, lo: float, hi: float) -> None:
    a, b = x0 + int(span[0] * w), x0 + max(int(span[1] * w), int(span[0] * w) + 2)
    cv2.rectangle(im, (a, y0), (b, y0 + h), (60, 60, 110), -1)
    if len(y) > 1:
        xs = np.linspace(x0, x0 + w - 1, len(y))
        ys = y0 + h - 2 - (np.clip(y, lo, hi) - lo) / (hi - lo + 1e-9) * (h - 4)
        cv2.polylines(im, [np.stack([xs, ys], 1).astype(np.int32)], False, GREEN, 1, cv2.LINE_AA)
    _text(im, name, x0 + 3, y0 + 11, 0.34, DIM)


def _row(c: Candidate, label: str, s: Signals, pics: dict[int, np.ndarray], tile: tuple[int, int], count: int) -> np.ndarray:
    """A title, the frames side by side, and the two curves below them. Sound problems have curves only."""
    picture = c.kind not in SOUND
    tile_w, tile_h = tile
    top = 20 + (tile_h + 4 if picture else 0)
    im = np.full((top + CURVE + 4, WIDTH, 3), BG, np.uint8)
    _text(im, label, 4, 14)
    for k, i in enumerate(pick_frames(c, s, count) if picture else []):
        if i not in pics:
            continue
        x = k * (tile_w + 4)
        during = c.f0 <= i < c.f1
        run = [pics[j] for j in range(max(0, i - 3), i + 1) if j in pics]
        p = trails(run) if len(run) == 4 and not during and i < c.f0 else pics[i]
        im[20 : 20 + tile_h, x : x + tile_w] = cv2.resize(p, tile, interpolation=cv2.INTER_AREA)
        cv2.rectangle(im, (x, 20), (x + tile_w - 1, 19 + tile_h), RED if during else (70, 70, 70), 1)
        _text(im, f"{s.times[i]:.2f}" + (" <" if during else ""), x + 4, 33, 0.36, RED if during else INK)
    pad = max(0.5, (c.end - c.start) * 1.0)
    t0, t1 = max(0.0, c.start - pad), min(s.duration, c.end + pad)
    span = ((c.start - t0) / (t1 - t0), (c.end - t0) / (t1 - t0))
    half = WIDTH // 2 - 2
    f0, f1 = s.frame_at(t0), s.frame_at(t1) + 1
    lum = s.luma[f0:f1]
    _curve(im, lum, 0, top, half, CURVE, span, "brightness", float(lum.min()) - 2, float(lum.max()) + 2)
    if len(s.rms):
        y = 20 * np.log10(s.rms[int(t0 / HOP_S) : int(t1 / HOP_S)] + 1e-4)
        _curve(im, y, half + 4, top, half, CURVE, span, "loudness", -80, 0)
    else:
        y = np.minimum(s.diff[0][f0:f1], 60)
        _curve(im, y, half + 4, top, half, CURVE, span, "change", 0, float(y.max()) + 1)
    return im


def _layout(s: Signals, room: int) -> tuple[tuple[int, int], int]:
    """Largest tiles that still fit three side by side, and how many fit."""
    dw, dh = s.info.display_size
    tile_h = min(room, 240, int((WIDTH - 8) / 3 * dh / dw))
    tile_w = max(24, round(dw / dh * tile_h))
    return (min(tile_w, (WIDTH - 8) // 3), max(24, tile_h)), int(np.clip((WIDTH + 4) // (tile_w + 4), 3, 5))


def sheet(cases: list[tuple[int, Candidate]], s: Signals, budget: int = 1200) -> tuple[np.ndarray | None, list[int]]:
    """One picture for as many cases as the budget allows, most useful first. Gives the picture and
    the numbers of the cases shown."""
    if not cases:
        return None, []
    ranked = sorted(cases, key=lambda x: (abs(x[1].p - 0.5), -(x[1].end - x[1].start)))
    height = max(6, budget // PATCH) * PATCH  # the sheet is 28 patches wide

    def rows_height(some: list[tuple[int, Candidate]], tile_h: int) -> int:
        return sum(24 + CURVE + (0 if c.kind in SOUND else tile_h + 4) for _, c in some)

    want = min(len(ranked), 6)
    tile, count = _layout(s, 240)
    while want > 1 and rows_height(ranked[:want], min(tile[1], 100)) > height:
        want -= 1
    while tile[1] > 48 and rows_height(ranked[:want], tile[1]) > height:
        tile, count = _layout(s, tile[1] - 4)
    chosen = sorted(ranked[:want], key=lambda x: x[1].start)
    need: set[int] = set()
    for _, c in chosen:
        if c.kind not in SOUND:
            for i in pick_frames(c, s, count):
                need |= set(range(max(0, i - 3), i + 1))
    pics = grab(s.info.path, s, need, long_side=max(tile))
    rows = [_row(c, f"#{n} {c.kind} {c.start:.2f}-{c.end:.2f}s", s, pics, tile, count) for n, c in chosen]
    im = np.vstack(rows)
    return im, [n for n, _ in chosen]


def before_after(s0: Signals, s1: Signals, spots: list[tuple[int, Any]], budget: int = 1200) -> np.ndarray | None:
    """For each repaired picture problem: the damaged frames above the repaired ones."""
    spots = [x for x in spots if x[1].kind not in ("dropout", "clip")][:3]
    if not spots:
        return None
    width = 784
    dw, dh = s0.info.display_size
    tile_h = min(180, budget // 28 * 28 // len(spots) // 2 - 14)
    count = int(np.clip(width // (round(dw / dh * tile_h) + 3), 1, 5))
    rows = []
    for n, r in spots:
        lo, hi = max(0, r.f0 - 2), min(s0.n - 1, r.f1 + 1)
        ids = sorted({int(v) for v in np.linspace(lo, hi, count)} | ({r.f0} if count > 2 else set()))[:count] if hi - lo >= count else list(range(lo, hi + 1))
        if r.f0 not in ids:
            ids[len(ids) // 2] = r.f0
        side = round(tile_h * max(dw, dh) / dh)
        for s, word in ((s0, "before"), (s1, "after")):
            pics = grab(s.info.path, s, [i for i in ids if i < s.n], side)
            im = np.full((tile_h + 14, width, 3), BG, np.uint8)
            _text(im, f"#{n} {r.kind} {word}", 3, 11, 0.38, RED if word == "before" else GREEN)
            x = 0
            for i in ids:
                if i in pics:
                    p = pics[i]
                    w = min(width - x, round(p.shape[1] * tile_h / p.shape[0]))
                    if w < 20:
                        break
                    im[14:, x : x + w] = cv2.resize(p, (w, tile_h), interpolation=cv2.INTER_AREA)
                    if r.f0 <= i < r.f1:
                        cv2.rectangle(im, (x, 14), (x + w - 1, tile_h + 13), RED if word == "before" else GREEN, 1)
                    _text(im, f"{s.times[i]:.2f}", x + 3, 27, 0.36)
                    x += w + 3
            rows.append(im)
    return np.vstack(rows)


def encode(im: np.ndarray, fmt: str = ".jpg") -> bytes:
    ok, data = cv2.imencode(fmt, im, [cv2.IMWRITE_JPEG_QUALITY, 85] if fmt == ".jpg" else [])
    if not ok:
        raise RuntimeError("could not encode the picture")
    return bytes(data)
