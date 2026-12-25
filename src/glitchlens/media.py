"""Read a video once and turn it into small per-frame and per-hop measurements.

Nothing here keeps decoded frames or raw sound in memory, so a long video costs a few hundred
bytes per frame. All later stages work on these arrays.
"""

from __future__ import annotations

import math
import os
import re
import struct
from collections.abc import Iterator
from dataclasses import dataclass, field
from itertools import pairwise
from pathlib import Path
from typing import Any

import av
import numpy as np
from numpy.typing import NDArray

from .errors import GlitchLensError, check_stop, reason

F32 = NDArray[np.float32]
F64 = NDArray[np.float64]

LONG_SIDE = 120  # analysis frames are 120 pixels on the long side, grey
LAGS = 4  # frame i is compared with frames i-1 .. i-LAGS
GRID = 8  # block size, in analysis pixels, for local changes
CHUNK = 128
THREADS = min(4, os.cpu_count() or 1)  # more threads mostly cost memory
RATE = 48000
HOP = 240  # 5 ms of sound


@dataclass
class Info:
    path: Path
    width: int
    height: int
    rotation: int
    fps: float
    duration: float
    has_audio: bool
    codec: str
    matrix: tuple[int, ...] | None = None  # how a player turns or mirrors the picture

    @property
    def display_size(self) -> tuple[int, int]:
        return (self.height, self.width) if self.rotation % 180 else (self.width, self.height)


@dataclass
class Signals:
    """Measurements of one video. Index i of a frame array is decoded frame i."""

    info: Info
    times: F64
    luma: F32  # mean grey level, 0..255
    contrast: F32  # standard deviation of grey level
    diff: F32  # [lag-1, i] mean absolute change against frame i-lag
    local: F32  # [lag-1, i] mean change in the most changed blocks
    shape: F32  # [lag-1, i] change after removing brightness and contrast
    thumbs: NDArray[np.uint8]  # tiny copies used to recognise repeated pictures
    peak: F32 = field(default_factory=lambda: np.zeros(0, np.float32))  # per 5 ms hop
    rms: F32 = field(default_factory=lambda: np.zeros(0, np.float32))
    flat: F32 = field(default_factory=lambda: np.zeros(0, np.float32))  # share of flat-topped samples
    crush: F32 = field(default_factory=lambda: np.zeros(0, np.float32))  # the same at any loudness
    onset: F32 = field(default_factory=lambda: np.zeros(0, np.float32))  # spectral flux, per 10 ms
    t0: float = 0.0  # time stamp of the first picture; all other times count from it
    warnings: list[str] = field(default_factory=list)

    @property
    def n(self) -> int:
        return len(self.times)

    @property
    def fps(self) -> float:
        return self.info.fps

    @property
    def duration(self) -> float:
        return float(self.times[-1] + 1 / self.fps) if self.n else 0.0

    def time(self, frame: int) -> float:
        """Start time of a frame; one past the last frame gives the end of the video."""
        return float(self.times[frame]) if frame < self.n else self.duration

    def frame_at(self, t: float) -> int:
        return int(np.clip(np.searchsorted(self.times, t + 1e-6, side="right") - 1, 0, max(0, self.n - 1)))


# Only containers that hold the video themselves. Playlists (HLS, DASH, concat) could name other files or addresses.
FORMATS = (
    "mov,mp4,m4a,3gp,3g2,mj2,matroska,webm,avi,mpegts,mpeg,mpegvideo,flv,live_flv,f4v,asf,ogg,mxf,gif,gif_pipe,apng,webp_anim,h264,hevc,av1,obu,ivf,m4v,"
    "dv,nut,rm,swf,wtv,yuv4mpegpipe,vc1,vvc,dnxhd,gxf,r3d,amv,wav,mp3,flac,aac,aiff,caf"
)


def is_remote(path: str | Path) -> bool:
    """A web address or a network share, however its slashes are mixed. FFmpeg only ever gets a full local path."""
    return bool(re.match(r"\s*([A-Za-z][A-Za-z0-9+.\-]+:[\\/]|[\\/]{2})", str(path)))


def open_media(path: str | Path) -> Any:
    p = Path(path)
    # A local file only: never let a "path" become a network address or an FFmpeg protocol.
    if is_remote(path):
        raise GlitchLensError("Give the path of a local file. Web and network addresses are not opened.")
    if not p.exists():
        raise GlitchLensError(f"File not found: {p}")
    if not p.is_file():
        raise GlitchLensError(f"This is not a file: {p}")
    if p.stat().st_size == 0:
        raise GlitchLensError(f"The file is empty (0 bytes): {p.name}")
    try:
        return av.open(p.resolve(), options={"protocol_whitelist": "file", "format_whitelist": FORMATS})
    except (av.FFmpegError, OSError, ValueError) as e:
        raise GlitchLensError(f"Cannot read {p.name} as a video: {reason(e)}") from e


def _rotation(stream: Any) -> int:
    """Clockwise display rotation in degrees, read from the first decoded frame by the caller."""
    try:
        return int(stream.metadata.get("rotate", 0)) % 360
    except ValueError:
        return 0


def probe(path: str | Path) -> Info:
    with open_media(path) as c:
        if not c.streams.video:
            raise GlitchLensError(f"{Path(path).name} has no picture track, only sound or data.")
        v = c.streams.video[0]
        rate = v.average_rate or v.guessed_rate or v.base_rate
        fps = float(rate) if rate else 0.0
        if not (math.isfinite(fps) and 0 < fps <= 1000):
            fps = 25.0
        dur = float(v.duration * v.time_base) if v.duration and v.time_base else (c.duration or 0) / 1e6
        rot = _rotation(v)
        try:
            first = next(c.decode(v), None)
        except av.FFmpegError as e:
            raise GlitchLensError(f"Cannot decode {Path(path).name}: {reason(e)}") from e
        if first is None:
            raise GlitchLensError(f"{Path(path).name} has no readable frames.")
        rot = int(-(getattr(first, "rotation", 0) or 0)) % 360 or rot
        side = first.side_data.get("DISPLAYMATRIX")
        matrix = struct.unpack("<9i", bytes(side)[:36]) if side is not None else None
        return Info(Path(path), first.width, first.height, rot, fps, max(0.0, dur), bool(c.streams.audio), v.codec_context.name, matrix)


def small_size(w: int, h: int, long_side: int = LONG_SIDE) -> tuple[int, int]:
    k = long_side / max(w, h)
    return max(16, round(w * k / 2) * 2), max(16, round(h * k / 2) * 2)


class _FrameStats:
    """Turns grey frames into the arrays of Signals, a chunk at a time."""

    def __init__(self) -> None:
        self.tail: NDArray[np.uint8] | None = None
        self.out: dict[str, list[Any]] = {k: [] for k in ("luma", "contrast", "diff", "local", "shape", "thumbs")}

    def add(self, x: NDArray[np.uint8]) -> None:
        n, h, w = x.shape
        first = self.tail is None
        prev = np.repeat(x[:1], LAGS, 0) if self.tail is None else self.tail
        z = np.concatenate([prev, x]).astype(np.float32)
        mean = z.mean((1, 2))
        sd = z.std((1, 2))
        norm = (z - mean[:, None, None]) / (sd[:, None, None] + 4)
        gh, gw = h // GRID, w // GRID
        top = max(1, gh * gw // 24)
        d, b, s = (np.zeros((LAGS, n), np.float32) for _ in range(3))
        for lag in range(1, LAGS + 1):
            a = np.abs(z[LAGS:] - z[LAGS - lag : -lag])
            d[lag - 1] = a.mean((1, 2))
            blocks = a[:, : gh * GRID, : gw * GRID].reshape(n, gh, GRID, gw, GRID).mean((2, 4)).reshape(n, -1)
            b[lag - 1] = np.partition(blocks, -top, 1)[:, -top:].mean(1)
            s[lag - 1] = np.abs(norm[LAGS:] - norm[LAGS - lag : -lag]).mean((1, 2))
        if first:  # there is nothing before frame 0
            for lag in range(1, LAGS + 1):
                d[lag - 1, :lag] = b[lag - 1, :lag] = s[lag - 1, :lag] = 0
        for k, v in (("luma", mean[LAGS:]), ("contrast", sd[LAGS:]), ("diff", d), ("local", b), ("shape", s)):
            self.out[k].append(v)
        ys = np.linspace(0, h, 10).astype(int)[:-1]
        xs = np.linspace(0, w, 17).astype(int)[:-1]
        t = np.add.reduceat(np.add.reduceat(z[LAGS:], ys, 1), xs, 2)
        area = np.outer(np.diff(np.r_[ys, h]), np.diff(np.r_[xs, w]))
        self.out["thumbs"].append((t / area).astype(np.uint8))
        self.tail = np.concatenate([prev, x])[-LAGS:]

    def arrays(self) -> dict[str, Any]:
        cat = {k: np.concatenate(v) for k, v in self.out.items() if k in ("luma", "contrast", "thumbs")}
        return cat | {k: np.concatenate(self.out[k], 1) for k in ("diff", "local", "shape")}


def decode_frames(container: Any, stream: Any, warnings: list[str]) -> Iterator[Any]:
    """Decode every frame; skip damaged packets instead of giving up."""
    bad = 0
    for packet in container.demux(stream):
        check_stop()
        try:
            yield from packet.decode()
        except av.FFmpegError:
            bad += 1
            if bad > 500:
                break
    if bad:
        warnings.append(f"{bad} damaged video packets could not be decoded")


def _read_video(path: Path, info: Info, warnings: list[str]) -> tuple[float, F64, dict[str, Any]]:
    stats = _FrameStats()
    times: list[float] = []
    buf: list[NDArray[np.uint8]] = []
    w, h = small_size(info.width, info.height)
    with open_media(path) as c:
        v = c.streams.video[0]
        v.codec_context.thread_type, v.codec_context.thread_count = "AUTO", THREADS
        for f in decode_frames(c, v, warnings):
            t = f.time
            t = (times[-1] + 1 / info.fps if times else 0.0) if t is None else float(t)
            if times and t <= times[-1]:
                t = times[-1] + 1e-4
            times.append(t)
            g = f.reformat(width=w, height=h, format="gray", interpolation="AREA")
            buf.append(g.to_ndarray())
            if len(buf) == CHUNK:
                stats.add(np.stack(buf))
                buf.clear()
    if buf:
        stats.add(np.stack(buf))
    if not times:
        raise GlitchLensError(f"{path.name} has no readable frames.")
    return times[0], np.array(times, np.float64) - times[0], stats.arrays()


def audio_blocks(path: Path, warnings: list[str], start: float = 0.0, track: int = 0) -> Iterator[F32]:
    """Stereo float sound at 48 kHz as (samples, 2) blocks; gaps in the timestamps become silence."""
    with open_media(path) as c:
        a = c.streams.audio[track]
        rs = av.AudioResampler(format="fltp", layout="stereo", rate=RATE)
        written = 0
        drop = 0  # sound that plays before the first picture
        first = True
        bad = 0
        for packet in c.demux(a):
            check_stop()
            try:
                frames = packet.decode()
            except av.FFmpegError:
                bad += 1
                continue
            for f in frames:
                if f.time is not None:
                    want = int((float(f.time) - start) * RATE)
                    if first and want < 0:
                        drop = -want
                    first = False
                    gap = want - written
                    if gap > RATE // 50:
                        drop = 0  # the early part ended in this gap
                        for _ in range(gap // RATE):
                            yield np.zeros((RATE, 2), np.float32)
                        yield np.zeros((gap % RATE, 2), np.float32)
                        written = want
                f.pts = None
                for r in rs.resample(f):
                    x = r.to_ndarray().T.astype(np.float32)
                    if drop:
                        cut = min(drop, len(x))
                        x, drop = x[cut:], drop - cut
                    written += len(x)
                    yield x
        if bad:
            warnings.append(f"{bad} damaged sound packets could not be decoded")


_WIN = np.hanning(1024).astype(np.float32)


def _bands() -> F32:
    """24 triangular-free log-spaced bands from 40 Hz to 16 kHz over a 1024-point spectrum."""
    f = np.fft.rfftfreq(1024, 1 / RATE)
    edges = np.geomspace(40, 16000, 25)
    m = np.stack([((f >= lo) & (f < hi)).astype(np.float32) for lo, hi in pairwise(edges)])
    for k in range(24):
        if not m[k].any():
            m[k, int(np.argmin(np.abs(f - edges[k])))] = 1
    out: F32 = (m / m.sum(1, keepdims=True)).astype(np.float32)
    return out


def _read_audio(path: Path, warnings: list[str], start: float) -> dict[str, F32]:
    peak: list[F32] = []
    rms: list[F32] = []
    flat: list[F32] = []
    crush: list[F32] = []
    onset: list[F32] = []
    bands = _bands()
    rest = np.zeros((0, 2), np.float32)
    ctx = np.zeros(1024 - 2 * HOP, np.float32)
    last = np.zeros((1, 24), np.float32)

    def take(x: F32) -> None:
        nonlocal ctx, last
        w = x.reshape(-1, HOP, 2)
        a = np.abs(w)
        pk = a.max(1)  # per channel
        peak.append(pk.max(1))
        rms.append(np.sqrt((w**2).mean((1, 2))))
        # Clipped sound stays close to its own peak for many samples, whatever the playback level.
        # Lossy sound decodes to peaks a little above 1.0, which a player cuts off, so 1.0 is the ceiling.
        near = (a > 0.97 * np.clip(pk, 1e-4, 1.0)[:, None]).mean(1)
        loud = pk > 0.89
        crush.append(np.where(pk > 0.01, near, 0).max(1).astype(np.float32))
        flat.append(np.where(loud, near, 0).max(1).astype(np.float32))
        mono = np.concatenate([ctx, x.mean(1)])
        fr = np.lib.stride_tricks.sliding_window_view(mono, 1024)[:: 2 * HOP]
        sp = np.log1p(200 * np.abs(np.fft.rfft(fr * _WIN, axis=1)).astype(np.float32) @ bands.T)
        prev = np.concatenate([last, sp[:-1]])
        onset.append(np.maximum(sp - prev, 0).mean(1))
        last = sp[-1:]
        ctx = mono[len(mono) - len(ctx) :]

    size = 2 * HOP * 200
    for block in audio_blocks(path, warnings, start):
        rest = np.concatenate([rest, block]) if len(rest) else block
        while len(rest) >= size:
            take(rest[:size])
            rest = rest[size:]
    k = len(rest) // (2 * HOP) * (2 * HOP)
    if k:
        take(rest[:k])
    if not peak:
        return {}
    arr = {"peak": peak, "rms": rms, "flat": flat, "crush": crush, "onset": onset}
    return {n: np.concatenate(v).astype(np.float32) for n, v in arr.items()}


def read(path: str | Path) -> Signals:
    """Decode every frame and all sound of a video once."""
    info = probe(path)
    warnings: list[str] = []
    t0, times, video = _read_video(info.path, info, warnings)
    if len(times) > 2:
        step = float(np.median(np.diff(times)))
        if step > 0:
            info.fps = 1 / step if abs(info.fps * step - 1) > 0.2 else info.fps
    sound: dict[str, Any] = {}
    if info.has_audio:
        try:
            sound = _read_audio(info.path, warnings, t0)
        except av.FFmpegError as e:
            warnings.append(f"the sound track could not be read: {reason(e)}")
        if not sound:
            info.has_audio = False
    return Signals(info=info, times=times, warnings=warnings, t0=t0, **video, **sound)
