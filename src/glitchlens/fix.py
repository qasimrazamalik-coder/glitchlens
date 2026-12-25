"""Repair chosen problems into a new file. The original is never written to."""

from __future__ import annotations

import contextlib
import io
import os
import shutil
import struct
import tempfile
import threading
from bisect import bisect_left
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from fractions import Fraction
from itertools import pairwise
from pathlib import Path
from typing import Any

import av
import cv2
import numpy as np

from .detect import Candidate
from .errors import GlitchLensError, reason
from .media import THREADS, Signals, decode_frames, is_remote, open_media
from .sound import declip, fill_gap

LONGEST_FREEZE = 0.42  # seconds that motion can be invented for
LONGEST_BLACK = 0.2
LONGEST_GAP = 0.3
AAC_RATES = (96000, 88200, 64000, 48000, 44100, 32000)
AAC_LAYOUTS = ("3.0", "4.0", "5.0", "5.1", "5.1(side)", "7.1", "7.1(wide)")
STALE = ("major_brand", "minor_version", "compatible_brands", "encoder", "duration", "bps", "number_of_frames", "number_of_bytes", "timecode")  # true of the old file only
_busy: set[Path] = set()  # outputs being written by this process
_busy_lock = threading.Lock()


@dataclass
class Repair:
    kind: str
    start: float
    end: float
    f0: int
    f1: int
    method: str = ""  # interpolate, hold, gain, declip, fill; empty means refused
    note: str = ""
    index: int = -1
    odd: bool = False  # the pictures on both sides differ far more than this video usually changes

    @property
    def done(self) -> bool:
        return bool(self.method)


@dataclass
class FixResult:
    output: Path | None
    repairs: list[Repair]
    warnings: list[str] = field(default_factory=list)


def plan(cands: list[Candidate], s: Signals, cuts: list[int]) -> list[Repair]:
    """Choose a method for each problem, or refuse with a reason."""
    out = []
    for c in cands:
        r = Repair(c.kind, c.start, c.end, c.f0, c.f1)
        out.append(r)
        dur = c.end - c.start
        if c.kind in ("black", "glitch", "freeze"):
            if c.f0 < 1 or c.f1 >= s.n:
                r.note = "there is no good picture on both sides to rebuild from"
                continue
            limit = LONGEST_FREEZE if c.kind == "freeze" else LONGEST_BLACK
            if dur > limit + 1e-6:
                r.note = f"{dur:.2f} s is too long: the missing movement would be invented, not recovered. Replace or cut this part"
                continue
            # The jump that ends a freeze can look like a cut. _rebuild tests whether motion explains it.
            last = c.f1 - 1 if c.kind == "freeze" else c.f1
            crosses = c.raw.get("at_cut", 0) > 0 or any(c.f0 <= k <= last for k in cuts)
            if crosses and c.kind == "freeze":
                r.note = "a cut falls inside the frozen part, so the missing frames cannot be rebuilt"
            elif crosses:
                r.method, r.note = "hold", "it sits at a cut, so the frame next to it is repeated instead of blending two shots"
            else:
                r.method = "interpolate"
                across = float(np.abs(s.thumbs[c.f0 - 1].astype(int) - s.thumbs[c.f1]).mean())
                usual = float(np.median(s.diff[0][max(1, c.f0 - 10) : c.f1 + 11]))
                r.odd = across > max(4.0, 3 * (usual + 0.5))
        elif c.kind == "flicker":
            if c.raw.get("strobe", 0) > 0:
                r.note = "these are full flashes, so the picture under them is missing and cannot be recovered by changing brightness"
            else:
                r.method = "gain"
        elif c.kind == "clip":
            r.method = "declip"
            if c.raw.get("blast"):
                r.note = "turned down to the loudness around it"
        elif c.kind == "dropout":
            if dur > LONGEST_GAP:
                r.note = f"{dur:.2f} s of sound is missing. Filling it would be guesswork: use another take or cut it"
            else:
                r.method = "fill"
                r.note = "the original sound is lost for good; the gap is filled with similar sound from nearby, so a syllable or word spoken here does not come back"
    return out


# ---- picture ----------------------------------------------------------------------------------


def _flow(a: np.ndarray, b: np.ndarray) -> np.ndarray:
    """Dense motion from a to b in full-size pixels, estimated at up to 720 pixels."""
    h, w = a.shape
    k = min(1.0, 720 / max(h, w))
    size = (max(32, round(w * k)), max(32, round(h * k)))
    pa, pb = (cv2.resize(x, size, interpolation=cv2.INTER_AREA) for x in (a, b))
    dis = cv2.DISOpticalFlow_create(cv2.DISOPTICAL_FLOW_PRESET_MEDIUM)  # type: ignore[attr-defined,unused-ignore]
    fa, fb = pa.astype(np.float32), pb.astype(np.float32)
    (dx, dy), _ = cv2.phaseCorrelate(fa, fb, cv2.createHanningWindow(size, cv2.CV_32F))
    best, left = np.zeros((*pa.shape, 2), np.float32), np.inf
    # dense flow loses large camera moves, so also try it after undoing the shift of the whole picture
    for x, y in {(0.0, 0.0), (round(dx, 1), round(dy, 1))}:
        near = cv2.warpAffine(pb, np.array([[1, 0, x], [0, 1, y]], np.float32), size, flags=cv2.INTER_LINEAR | cv2.WARP_INVERSE_MAP, borderMode=cv2.BORDER_REPLICATE)
        f = dis.calc(pa, near, None) + np.array([x, y], np.float32)
        miss = float(np.abs(_warp(fb, f, 1) - fa).mean())
        if miss < left:
            best, left = f, miss
    full = cv2.resize(best, (w, h), interpolation=cv2.INTER_LINEAR)
    return np.asarray(full * np.array([w / size[0], h / size[1]], np.float32))


def _warp(x: np.ndarray, flow: np.ndarray, t: float) -> np.ndarray:
    h, w = flow.shape[:2]
    gx, gy = np.meshgrid(np.arange(w, dtype=np.float32), np.arange(h, dtype=np.float32))
    return np.asarray(cv2.remap(x, gx + t * flow[..., 0], gy + t * flow[..., 1], cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE))


class Between:
    """Builds pictures between two good frames by following the motion from one to the other."""

    def __init__(self, a: np.ndarray, b: np.ndarray) -> None:
        self.a, self.b = a, b  # (h, w, 3) YUV 4:4:4
        ga, gb = ((x[..., 0] >> 8).astype(np.uint8) if x.dtype == np.uint16 else x[..., 0].copy() for x in (a, b))
        self.ab, self.ba = _flow(ga, gb), _flow(gb, ga)
        raw = float(np.abs(ga.astype(np.int16) - gb).mean())
        left = float(np.abs(_warp(gb, self.ab, 1).astype(np.int16) - ga).mean())
        self.trust = 1.0 if raw < 4 else 1 - left / raw  # share of the change that motion explains

    def at(self, t: float) -> np.ndarray:
        pa = _warp(self.a, self.ba, t).astype(np.float32)
        pb = _warp(self.b, self.ab, 1 - t).astype(np.float32)
        top = 65535.0 if self.a.dtype == np.uint16 else 255.0
        mix = (1 - t) * pa + t * pb
        gap = np.abs(pa[..., :1] - pb[..., :1]) / top
        near = pa if t < 0.5 else pb  # where the two disagree, trust the closer frame, not a ghost
        k = np.clip((gap - 0.08) / 0.12, 0, 1)
        return np.asarray(np.clip(mix * (1 - k) + near * k, 0, top).astype(self.a.dtype))


def _planes_first(fmt: str) -> bool:
    """PyAV orders some formats as (3, h, w) and others as (h, w, 3), and this changed between versions."""
    return bool(av.VideoFrame(32, 16, fmt).to_ndarray().shape[0] == 3)


def _planes(f: Any, fmt: str) -> np.ndarray:
    a = f.reformat(format=fmt).to_ndarray()
    return np.asarray(np.moveaxis(a, 0, -1) if _planes_first(fmt) else a)


def _as_yuv(f: Any, ten: bool) -> Any:
    """RGB pictures become BT.709 video, and are labelled so."""
    g = f.reformat(format="yuv444p10le" if ten else "yuv444p", dst_colorspace=1, dst_color_range=1)
    g.colorspace, g.color_range = 1, 1
    g.pts, g.time_base = f.pts, f.time_base
    return g


def _frame(x: np.ndarray, fmt: str, like: Any, out_fmt: str) -> Any:
    f = av.VideoFrame.from_ndarray(np.ascontiguousarray(np.moveaxis(x, -1, 0) if _planes_first(fmt) else x), format=fmt)
    f.color_range, f.colorspace = like.color_range, like.colorspace
    g = f.reformat(format=out_fmt)
    g.pts, g.time_base = like.pts, like.time_base
    return g


def gains(s: Signals, repairs: list[Repair], cuts: list[int]) -> dict[int, float]:
    """Brightness factor per frame that removes the alternation and keeps slower changes."""
    out: dict[int, float] = {}
    k = np.array([1, 8, 28, 56, 70, 56, 28, 8, 1]) / 256
    k = np.convolve(k, k)
    for r in repairs:
        if r.method != "gain":
            continue
        a, b = max(0, r.f0 - 4), min(s.n, r.f1 + 4)
        marks = [a, *(c for c in cuts if a < c < b), b]
        for i, j in pairwise(marks):  # each shot keeps its own brightness
            x = np.log(np.maximum(s.luma[i:j].astype(np.float64), 0.5))
            if j - i < 3:
                continue
            p = np.pad(x, 8, mode="reflect") if j - i > 8 else np.pad(x, 8, mode="symmetric")
            for n, q in enumerate(np.exp(np.convolve(p, k, "valid") - x)):
                if abs(q - 1) > 0.002:
                    out[i + n] = float(np.clip(q, 0.6, 1.67))
    return out


def _hold_mean(y: np.ndarray, want: float, top: float) -> float:
    """White areas cannot get brighter, so the rest must change a little more to reach the wanted mean."""
    small = np.maximum(y[::4, ::4], 0)
    before = float(small.mean())
    g = want
    if before <= 0:
        return g
    for _ in range(6):
        got = float(np.clip(small * g, 0, top).mean()) / before
        g = float(np.clip(g * want / max(got, 1e-6), 0.5, 2.0))
    return g


def _pick_codec(fmt: str) -> tuple[str, str, dict[str, str], list[str]]:
    """Encoder, pixel format and options that keep the source as it is, and what cannot be kept."""
    f = av.VideoFormat(fmt, 64, 64)
    parts = [x for x in f.components if not x.is_alpha]
    bits = max(x.bits for x in parts)
    if len(parts) < 3 or f.is_rgb or f.has_palette:
        chroma = "444" if f.is_rgb and bits > 8 else "420"
    else:
        chroma = {(64, 64): "444", (32, 64): "422"}.get((parts[1].width, parts[1].height), "420")
    lost = []
    if any(x.is_alpha for x in f.components):
        lost.append("transparency")
    if bits > 10:
        lost.append(f"{bits}-bit colour depth (now 10-bit)")
    if f.is_rgb and chroma != "444":
        lost.append("full colour resolution (now 4:2:0)")
    if chroma == "420" and not f.is_rgb and len(parts) == 3 and parts[1].width * parts[1].height > 32 * 32:
        lost.append("part of the colour resolution (now 4:2:0)")
    if bits > 8:
        return "libx265", f"yuv{chroma}p10le", {"crf": "16", "preset": "fast", "x265-params": "log-level=error"}, lost
    return "libx264", f"yuv{'j' if fmt.startswith('yuvj') else ''}{chroma}p", {"crf": "15", "preset": "fast"}, lost


def _hdr(f: Any) -> str:
    """The brightness data of HDR10 as options for x265, which writes them into the new video."""
    out = ""
    m, light = f.side_data.get("MASTERING_DISPLAY_METADATA"), f.side_data.get("CONTENT_LIGHT_LEVEL")
    if m is not None and len(bytes(m)) >= 88:
        v = struct.unpack("<22i", bytes(m)[:88])
        q = [a / b if b else 0.0 for a, b in zip(v[:20:2], v[1:20:2], strict=True)]
        if v[20] and v[21]:
            c = [round(x * 50000) for x in q[:8]]
            low, high = (round(x * 10000) for x in q[8:])
            out += f":master-display=G({c[2]},{c[3]})B({c[4]},{c[5]})R({c[0]},{c[1]})WP({c[6]},{c[7]})L({high},{low})"
    if light is not None and len(bytes(light)) >= 8:
        a, b = struct.unpack("<2I", bytes(light)[:8])
        out += f":max-cll={a},{b}"
    return out + (":hdr10=1:repeat-headers=1" if out else "")


def _write_video(src: Path, s: Signals, repairs: list[Repair], out: Any, mux: Callable[[Any], None], stop: Callable[[], bool], cuts: list[int],
                 warnings: list[str]) -> None:  # fmt: skip
    gain = gains(s, repairs, cuts)
    jobs = sorted((r for r in repairs if r.method in ("interpolate", "hold")), key=lambda r: r.f0)
    with open_media(src) as c:
        v = c.streams.video[0]
        v.codec_context.thread_type, v.codec_context.thread_count = "AUTO", THREADS
        source = v.codec_context.pix_fmt or "yuv420p"
        rgb = source.startswith(("gbr", "rgb", "bgr", "argb", "abgr", "pal8", "0rgb", "0bgr", "x2"))
        codec, fmt, opts, lost = _pick_codec(source)
        if codec == "libx265":
            with open_media(src) as again:
                opts["x265-params"] += _hdr(next(again.decode(video=0)))
        if lost:
            warnings.append(f"the new picture could not keep: {', '.join(lost)}")
        order = int(getattr(v.codec_context, "field_order", 0) or 0)
        if codec == "libx264" and order >= 2:  # keep interlaced video interlaced
            opts["x264-params"] = "tff=1" if order in (2, 5) else "bff=1"
        work = "yuv444p16le" if "10" in fmt else "yuv444p"
        e = out.add_stream(codec, rate=v.average_rate or Fraction(25), options=opts)
        # x264 needs even sizes for 4:2:0
        size = (v.codec_context.width // 2 * 2, v.codec_context.height // 2 * 2)
        e.codec_context.width, e.codec_context.height = size
        e.codec_context.pix_fmt = fmt
        e.codec_context.time_base = v.time_base
        e.metadata.update({k: x for k, x in v.metadata.items() if k.lower() not in (*STALE, "rotate")})
        for k in ("color_primaries", "color_trc", "colorspace", "color_range"):
            with contextlib.suppress(AttributeError, ValueError, TypeError):
                setattr(e.codec_context, k, getattr(v.codec_context, k))
        if rgb:
            e.codec_context.colorspace, e.codec_context.color_range = 1, 1
        if codec == "libx265" and out.format.name in ("mp4", "mov", "ipod"):
            e.codec_context.codec_tag = "hvc1"  # the name that Apple players accept
        if v.codec_context.sample_aspect_ratio:
            e.codec_context.sample_aspect_ratio = v.codec_context.sample_aspect_ratio
        e.disposition = v.disposition
        if s.info.matrix and hasattr(e, "set_display_matrix"):
            e.set_display_matrix(s.info.matrix)
        elif s.info.rotation:
            if not hasattr(e, "set_display_rotation"):
                raise GlitchLensError("Repairing a rotated phone video needs a newer PyAV: pip install -U av")
            e.set_display_rotation(-s.info.rotation)
        last_pts = -1

        def send(f: Any) -> None:
            nonlocal last_pts
            same = (f.format.name, f.width, f.height) == (fmt, *size)
            g = f if same else f.reformat(width=size[0], height=size[1], format=fmt)
            g.pts = max(f.pts if f.pts is not None else last_pts + 1, last_pts + 1)
            last_pts = g.pts
            g.time_base = v.time_base
            g.pict_type = 0
            mux(e.encode(g))

        good: Any = None  # last healthy frame
        held: list[Any] = []
        job: Repair | None = None
        for i, f in enumerate(decode_frames(c, v, [])):
            if stop():
                raise KeyboardInterrupt
            if rgb:
                f = _as_yuv(f, "10" in fmt)
            if i in gain:
                x = _planes(f, work).astype(np.float32)
                full = str(f.color_range).endswith(("2", "JPEG"))
                unit = 256.0 if work.endswith("16le") else 1.0
                black, mid = (0.0 if full else 16.0 * unit), 128.0 * unit
                top = 65535.0 if unit > 1 else 255.0
                g = _hold_mean(x[..., 0] - black, gain[i], top - black)
                x[..., 0] = (x[..., 0] - black) * g + black
                x[..., 1:] = (x[..., 1:] - mid) * g + mid
                f = _frame(np.clip(x + (0.5 if unit == 1 else 0), 0, top).astype(np.uint16 if unit > 1 else np.uint8), work, f, fmt)
            if job is None and jobs and jobs[0].f0 == i:
                job = jobs.pop(0)
            if job is not None and i < job.f1:
                held.append(f)
                continue
            if job is not None:
                for g in _rebuild(job, good, f, held, work, fmt):
                    send(g)
                job, held = None, []
            good = f
            send(f)
        for g in held:
            send(g)
        mux(e.encode(None))


def _rebuild(job: Repair, a: Any, b: Any, held: list[Any], work: str, fmt: str) -> list[Any]:
    if a is None:
        job.method, job.note = "", "there is no good frame before it"
        return held
    pa = _planes(a, work)
    if job.method == "hold":
        return [_frame(pa, work, h, fmt) for h in held]
    m = Between(pa, _planes(b, work))
    if m.trust < (0.6 if job.odd and job.kind != "freeze" else 0.25):  # a big jump that motion does not explain is a cut
        if job.kind == "freeze":
            job.method, job.note = "", "the picture changes too much across the gap to follow the motion, so a repair would be guesswork"
            return held
        job.method, job.note = "hold", "the frames on both sides show different things, so the frame before it is repeated"
        return [_frame(pa, work, h, fmt) for h in held]
    t0, t1 = float(a.time or 0), float(b.time or 1)
    out = []
    for k, h in enumerate(held):
        t = (float(h.time) - t0) / (t1 - t0) if h.time is not None and t1 > t0 else (k + 1) / (len(held) + 1)
        out.append(_frame(m.at(float(np.clip(t, 0, 1))), work, h, fmt))
    return out


# ---- sound ------------------------------------------------------------------------------------


def _write_sound(src: Path, repairs: list[Repair], out: Any, mux: Callable[[Any], None], tmp: Any, t0: float, warnings: list[str], stop: Callable[[], bool]) -> None:
    """Decode the first sound track to disk, repair it there and encode it again."""
    with open_media(src) as c:
        a = c.streams.audio[0]
        rate = a.codec_context.sample_rate or 48000
        ch = a.codec_context.channels
        layout = a.codec_context.layout.name if ch > 2 else "mono" if ch == 1 else "stereo"
        lossless = (a.codec_context.name.startswith("pcm_") or a.codec_context.name in ("flac", "alac")) and out.format.name in ("mov", "matroska")
        had = f"{rate} Hz, {ch} channels"
        if not lossless:
            rate = rate if rate in AAC_RATES else 48000
            if ch > 2 and layout not in AAC_LAYOUTS:
                layout, ch = "stereo", 2
        elif ch > 2 and len(av.AudioLayout(layout).channels) != ch:
            layout, ch = "stereo", 2
        if had != f"{rate} Hz, {ch} channels":
            warnings.append(f"the sound was {had} and is now {rate} Hz, {ch} channels")
        tags, flags = {k: v for k, v in a.metadata.items() if k.lower() not in STALE}, a.disposition
        rs = av.AudioResampler(format="fltp", layout=layout, rate=rate)
        begin: float | None = None
        n = 0
        for p in c.demux(a):
            if stop():
                raise KeyboardInterrupt
            try:
                frames = p.decode()
            except av.FFmpegError:
                continue
            for f in frames:
                if f.time is not None:
                    begin = float(f.time) if begin is None else begin
                    gap = int((float(f.time) - begin) * rate) - n
                    if gap > rate // 50:
                        tmp.write(np.zeros((gap, ch), np.float32).tobytes())
                        n += gap
                f.pts = None
                for q in rs.resample(f):
                    x = q.to_ndarray().T.astype(np.float32)
                    tmp.write(np.ascontiguousarray(x).tobytes())
                    n += len(x)
    begin = begin or 0.0
    if not n:
        raise GlitchLensError("The sound track could not be decoded.")
    tmp.flush()
    x = np.memmap(tmp, np.float32, "r+", shape=(n, ch))
    # clipped passages first: a gap may be filled with sound from next to one
    for r in sorted(repairs, key=lambda r: r.method != "declip"):
        # problem times count from the first picture, samples from the start of the sound track
        i, j = max(0, int((r.start + t0 - begin) * rate)), min(n, int((r.end + t0 - begin) * rate))
        if r.method == "declip":
            pad = rate // 200
            i, j = max(0, i - pad), min(n, j + pad)
            y, lost = declip(x, i, j, rate)
            fade = np.linspace(0, 1, pad)[:, None].astype(np.float32)
            y[:pad] = y[:pad] * fade + x[i : i + pad] * (1 - fade)
            y[-pad:] = y[-pad:] * (1 - fade) + x[j - pad : j] * fade
            x[i:j] = y
            cut = f"{lost:.0%} of the samples were cut off and had to be estimated" + (", so some roughness can remain" if lost > 0.3 else "")
            r.note = f"{r.note}; {cut}" if r.note else cut
        elif r.method == "fill":
            k, pad = rate // 100, rate // 500
            i, j = i - pad, j + pad
            if i - k < 0 or j + k > n:
                r.method, r.note = "", "the gap touches the start or end of the sound"
                continue
            patch = fill_gap(x, i, j, rate)
            if patch is None:
                r.method, r.note = "", "there is no undamaged sound close enough to fill it with"
                continue
            x[i - k : j + k] = patch
    e = out.add_stream("pcm_s24le" if lossless else "aac", rate=rate, layout=layout)
    e.metadata.update(tags)
    if not lossless:
        e.codec_context.bit_rate = 160000 if ch == 1 else 128000 * ch
    e.disposition = flags
    shift = round(begin * rate)
    for k in range(0, n, 1024):
        block = np.ascontiguousarray(x[k : k + 1024].T)  # not limited to 1.0: lossy sound goes a little above, and cutting it there would clip it
        f = av.AudioFrame.from_ndarray(block, format="fltp", layout=layout)
        f.sample_rate, f.pts, f.time_base = rate, k + shift, Fraction(1, rate)
        mux(e.encode(f))
    mux(e.encode(None))
    del x


def _stamped(packets: Iterable[Any]) -> list[Any]:
    """Packets of one track with a decoding time each. Matroska has none, and PyAV leaves the first ones after a key
    frame empty; dropping those would drop pictures. The order of decoding is the order in the file."""
    ps = [p for p in packets if p.size]
    if all(p.dts is not None for p in ps):
        for p, q in pairwise(ps):  # damaged or joined recordings repeat times, which most file types refuse
            if q.dts <= p.dts:
                q.dts = p.dts + 1
                q.pts = max(q.pts, q.dts) if q.pts is not None else q.dts
        return ps
    if any(p.pts is None for p in ps):
        return [p for p in ps if p.pts is not None or p.dts is not None]
    shown = sorted(p.pts for p in ps)
    # decoding runs ahead of showing by as many packets as the most delayed picture needs
    late = max(i - bisect_left(shown, p.pts) for i, p in enumerate(ps))
    step = max(1, (shown[-1] - shown[0]) // max(1, len(shown) - 1))
    for i, p in enumerate(ps):
        p.dts = shown[i - late] if i >= late else shown[0] - (late - i) * step
    return ps


def _fits(out: Any, st: Any) -> bool:
    """Whether this kind of file can hold the track without encoding it again."""
    name = st.codec_context.codec.canonical_name
    if st.type == "audio" and out.format.name != "matroska":
        if "channels" in st.codec_context.layout.name:  # AVI and MXF do not say which channel is which
            return False
        if name.startswith("pcm_") and out.format.name != "mov":  # few players accept it in MP4
            return False
    return name in out.supported_codecs


def _same_track(out: Any, st: Any) -> Any:
    try:
        o = out.add_stream_from_template(st)
    except (av.FFmpegError, ValueError):  # no encoder of that name is installed, and none is needed for copying
        o = out.add_stream_from_template(st, opaque=True)
    o.metadata.update({k: v for k, v in st.metadata.items() if k.lower() not in STALE})
    with contextlib.suppress(AttributeError, ValueError):
        o.disposition = st.disposition
    if st.type == "video" and st.codec_context.name == "hevc" and out.format.name in ("mp4", "mov", "ipod"):
        o.codec_context.codec_tag = "hvc1"
    return o


def _copy_streams(src: Path, out: Any, mux: Callable[[Any], None], skip_first_sound: bool, warnings: list[str]) -> None:
    with open_media(src) as c:
        pairs = {}
        for st in [*c.streams.audio[1 if skip_first_sound else 0 :], *c.streams.subtitles]:
            try:
                if st.type == "audio" and not _fits(out, st):
                    raise ValueError
                pairs[st.index] = _same_track(out, st)
            except (av.FFmpegError, ValueError, TypeError):
                warnings.append(f"one {st.type} track ({st.codec_context.name if st.codec_context else 'unknown'}) could not be kept in this file type")
        if any("timecode" in x.metadata for x in c.streams):
            warnings.append("the timecode track was not copied")
        lost = len(c.streams) - len(c.streams.audio) - len(c.streams.subtitles) - 1
        # MP4 keeps chapter names and the timecode as data tracks of their own
        lost -= sum(x.type == "data" and ("timecode" in x.metadata or bool(c.chapters())) for x in c.streams)
        if lost > 0:
            warnings.append(f"{lost} other track{'s' if lost > 1 else ''} (cover picture, attachment or data) not copied")
        held: dict[int, list[Any]] = {i: [] for i in pairs}
        for p in c.demux([c.streams[i] for i in pairs]) if pairs else []:
            held[p.stream.index].append(p)
        for i, ps in held.items():
            for p in _stamped(ps):
                p.stream = pairs[i]
                mux(p)


def _copy_facts(src: Path, out: Any) -> None:
    """Title, artist, chapters and other text that belongs to the whole file."""
    with open_media(src) as c:
        own = any("." in k for k in c.metadata) and out.format.name != "matroska"  # the date would be stored twice
        out.metadata.update({k: v for k, v in c.metadata.items() if k.lower() not in STALE and not (own and k.lower() == "creation_time")})
        with contextlib.suppress(av.FFmpegError, ValueError, TypeError, KeyError):
            if c.chapters():
                out.set_chapters(c.chapters())


def default_output(src: Path) -> Path:
    ext = src.suffix.lower()
    if ext not in (".mp4", ".mov", ".mkv", ".m4v"):
        with open_media(src) as c:
            pcm = any(x.codec_context.name.startswith("pcm_") for x in c.streams.audio[:1])
            ext = ".mov" if pcm else ".mp4"
            with av.open(io.BytesIO(), "w", format=ext[1:]) as a, av.open(io.BytesIO(), "w", format="matroska") as b:
                if not _fits(a, c.streams.video[0]) and _fits(b, c.streams.video[0]):
                    ext = ".mkv"
    out = src.with_name(f"{src.stem}.fixed{ext}")
    k = 2
    while out.exists():
        out = src.with_name(f"{src.stem}.fixed{k}{ext}")
        k += 1
    return out


def fix(s: Signals, cands: list[Candidate], cuts: list[int], output: str | Path | None = None, overwrite: bool = False,
        stop: Callable[[], bool] = lambda: False) -> FixResult:  # fmt: skip
    src = s.info.path
    if output and (is_remote(output) or "\0" in str(output)):
        raise GlitchLensError("Give a local path for the output. Network addresses are not used.")
    out = Path(output).expanduser() if output else default_output(src)
    if os.name == "nt" and any(ch in '<>:"|?*' for ch in out.name):
        raise GlitchLensError("The output name contains a character that Windows does not allow.")
    if out.suffix.lower() not in (".mp4", ".mov", ".mkv", ".m4v"):
        raise GlitchLensError("The output name must end in .mp4, .mov, .m4v or .mkv")
    if out.exists() and (out.resolve() == src.resolve() or out.samefile(src)):
        raise GlitchLensError("The output is the original file. GlitchLens never overwrites the original: choose another name.")
    if out.exists() and not overwrite:
        raise GlitchLensError(f"{out.name} already exists. Choose another name (on the command line, --overwrite replaces it).")
    if not out.parent.is_dir():
        raise GlitchLensError(f"The output folder does not exist: {out.parent}")
    repairs = plan(cands, s, cuts)
    for i, r in enumerate(repairs):
        r.index = i
    result = FixResult(None, repairs)
    if not any(r.done for r in repairs):
        return result
    if (s.info.width % 2 or s.info.height % 2) and any(r.method in ("interpolate", "hold", "gain") for r in repairs):
        result.warnings.append(f"the picture was {s.info.width}x{s.info.height} and loses its last odd row or column")
    size = src.stat().st_size
    if shutil.disk_usage(out.parent).free < size + 50_000_000:
        raise GlitchLensError(f"Not enough free disk space next to {out.name}: at least {(size + 50_000_000) / 1e6:.0f} MB is needed.")
    sound = [r for r in repairs if r.method in ("declip", "fill")]
    picture = [r for r in repairs if r.method in ("interpolate", "hold", "gain")]
    name = out.resolve()
    with _busy_lock:
        if name in _busy:
            raise GlitchLensError(f"{out.name} is being written by another repair right now. Wait for it, or choose another name.")
        _busy.add(name)
    part: Path | None = None
    try:
        # names nobody else uses; the sound copy has no name left on disk even if the program is killed
        fd, made = tempfile.mkstemp(suffix=out.suffix, prefix=".glitchlens-", dir=out.parent)
        os.close(fd)
        part = Path(made)
        with tempfile.TemporaryFile(dir=out.parent) as pcm:
            with av.open(part, "w", options=_options(src, out)) as c:
                _assemble(src, s, picture, sound, c, pcm, result.warnings, stop, cuts)
            if stop():
                raise KeyboardInterrupt
        if any(r.done for r in repairs):
            if out.exists() and not overwrite:
                raise GlitchLensError(f"{out.name} was made by something else in the meantime. Choose another name.")
            _open_to_others(part)
            part.replace(out)
            result.output = out
    except (OSError, av.FFmpegError) as e:
        full = shutil.disk_usage(out.parent).free < 1_000_000 or getattr(e, "errno", 0) == 28
        raise GlitchLensError("The disk is full, so the repaired file could not be written." if full else f"Could not write {out.name}: {reason(e)}") from e
    finally:
        with _busy_lock:
            _busy.discard(name)
        if part:
            with contextlib.suppress(OSError):
                part.unlink(missing_ok=True)
    return result


def _options(src: Path, out: Path) -> dict[str, str]:
    if out.suffix.lower() == ".mkv":
        return {}
    with open_media(src) as c:  # names such as com.apple.quicktime.make need another way of storing
        own = any("." in k for k in c.metadata)
    return {"movflags": "+faststart" + ("+use_metadata_tags" if own else "")}


def _open_to_others(p: Path) -> None:
    """mkstemp makes a file only its owner can read; give it the usual rights of a new file."""
    if os.name != "nt":
        mask = os.umask(0)
        os.umask(mask)
        p.chmod(0o666 & ~mask)


def _assemble(src: Path, s: Signals, picture: list[Repair], sound: list[Repair], c: Any, pcm: Any, warnings: list[str],
              stop: Callable[[], bool], cuts: list[int]) -> None:  # fmt: skip
    """Write each track to memory-light packet queues in turn; the container interleaves them."""
    queue: list[Any] = []
    _copy_facts(src, c)

    def keep(p: Any) -> None:
        queue.extend(p if isinstance(p, list) else [p])

    with open_media(src) as i:
        v = i.streams.video[0]
        redo = not picture and not _fits(c, v)
        if redo:
            warnings.append(f"the picture ({v.codec_context.name}) cannot be stored in this file type as it is, so it was encoded again")
    if picture or redo:
        _write_video(src, s, picture, c, keep, stop, cuts, warnings)
    else:
        with open_media(src) as i:
            v = i.streams.video[0]
            o = _same_track(c, v)
            for p in _stamped(i.demux(v)):
                p.stream = o
                queue.append(p)
    again = bool(sound)
    if s.info.has_audio and not sound:
        with open_media(src) as i:
            a = i.streams.audio[0]
            again = not _fits(c, a)
            if again:
                warnings.append(f"the sound ({a.codec_context.name}) cannot be stored in this file type as it is, so it was encoded again")
    if s.info.has_audio and again:
        _write_sound(src, sound, c, keep, pcm, s.t0, warnings, stop)
    _copy_streams(src, c, keep, again, warnings)
    queue.sort(key=lambda p: float((p.dts if p.dts is not None else p.pts or 0) * p.time_base))
    for p in queue:
        c.mux(p)
