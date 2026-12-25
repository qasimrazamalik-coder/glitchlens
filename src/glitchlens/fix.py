"""Repair chosen problems into a new file. The original is never written to."""

from __future__ import annotations

import contextlib
import shutil
from collections.abc import Callable
from dataclasses import dataclass, field
from fractions import Fraction
from itertools import pairwise
from pathlib import Path
from typing import Any

import av
import cv2
import numpy as np

from .detect import Candidate
from .errors import GlitchLensError
from .media import THREADS, Signals, decode_frames, open_media
from .sound import declip, fill_gap

LONGEST_FREEZE = 0.42  # seconds that motion can be invented for
LONGEST_BLACK = 0.2
LONGEST_GAP = 0.3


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
        elif c.kind == "flicker":
            if c.raw.get("strobe", 0) > 0:
                r.note = "these are full flashes, so the picture under them is missing and cannot be recovered by changing brightness"
            else:
                r.method = "gain"
        elif c.kind == "clip":
            r.method = "declip"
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


def _planes(f: Any, fmt: str) -> np.ndarray:
    a = f.reformat(format=fmt).to_ndarray()
    return np.asarray(np.moveaxis(a, 0, -1) if a.shape[0] == 3 else a)


def _frame(x: np.ndarray, fmt: str, like: Any, out_fmt: str) -> Any:
    f = av.VideoFrame.from_ndarray(np.ascontiguousarray(np.moveaxis(x, -1, 0)), format=fmt)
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


def _pick_codec(fmt: str) -> tuple[str, str, dict[str, str]]:
    if "10" in fmt or "12" in fmt or "p0" in fmt:
        return "libx265", "yuv420p10le", {"crf": "16", "preset": "fast", "x265-params": "log-level=error"}
    keep = fmt if fmt in ("yuv420p", "yuv422p", "yuv444p", "yuvj420p") else "yuv420p"
    return "libx264", keep, {"crf": "15", "preset": "fast"}


def _write_video(src: Path, s: Signals, repairs: list[Repair], out: Any, mux: Callable[[Any], None], stop: Callable[[], bool], cuts: list[int]) -> None:
    gain = gains(s, repairs, cuts)
    jobs = sorted((r for r in repairs if r.method in ("interpolate", "hold")), key=lambda r: r.f0)
    with open_media(src) as c:
        v = c.streams.video[0]
        v.codec_context.thread_type, v.codec_context.thread_count = "AUTO", THREADS
        codec, fmt, opts = _pick_codec(v.codec_context.pix_fmt or "yuv420p")
        work = "yuv444p16le" if "10" in fmt else "yuv444p"
        e = out.add_stream(codec, rate=v.average_rate or Fraction(25), options=opts)
        # x264 needs even sizes for 4:2:0
        size = (v.codec_context.width // 2 * 2, v.codec_context.height // 2 * 2)
        e.codec_context.width, e.codec_context.height = size
        e.codec_context.pix_fmt = fmt
        e.codec_context.time_base = v.time_base
        for k in ("color_primaries", "color_trc", "colorspace", "color_range"):
            with contextlib.suppress(AttributeError, ValueError, TypeError):
                setattr(e.codec_context, k, getattr(v.codec_context, k))
        if v.codec_context.sample_aspect_ratio:
            e.codec_context.sample_aspect_ratio = v.codec_context.sample_aspect_ratio
        if s.info.rotation:
            if not hasattr(e, "set_display_rotation"):
                raise GlitchLensError("Repairing a rotated phone video needs PyAV 15 or later: pip install -U av")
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
    if m.trust < 0.25:
        if job.kind == "freeze":
            job.method, job.note = "", "the picture changes too much across the gap to follow the motion, so a repair would be guesswork"
            return held
        job.method, job.note = "hold", "the motion could not be followed, so the frame before it is repeated"
        return [_frame(pa, work, h, fmt) for h in held]
    t0, t1 = float(a.time or 0), float(b.time or 1)
    out = []
    for k, h in enumerate(held):
        t = (float(h.time) - t0) / (t1 - t0) if h.time is not None and t1 > t0 else (k + 1) / (len(held) + 1)
        out.append(_frame(m.at(float(np.clip(t, 0, 1))), work, h, fmt))
    return out


# ---- sound ------------------------------------------------------------------------------------


def _write_sound(src: Path, repairs: list[Repair], out: Any, mux: Callable[[Any], None], tmp: Path, t0: float) -> None:
    """Decode the first sound track to disk, repair it there and encode it again."""
    with open_media(src) as c:
        a = c.streams.audio[0]
        rate = a.codec_context.sample_rate or 48000
        layout = "mono" if a.codec_context.channels == 1 else "stereo"
        rate = rate if rate in (32000, 44100, 48000) else 48000
        ch = 1 if layout == "mono" else 2
        rs = av.AudioResampler(format="fltp", layout=layout, rate=rate)
        begin: float | None = None
        n = 0
        with tmp.open("wb") as w:
            for p in c.demux(a):
                try:
                    frames = p.decode()
                except av.FFmpegError:
                    continue
                for f in frames:
                    if f.time is not None:
                        begin = float(f.time) if begin is None else begin
                        gap = int((float(f.time) - begin) * rate) - n
                        if gap > rate // 50:
                            w.write(np.zeros((gap, ch), np.float32).tobytes())
                            n += gap
                    f.pts = None
                    for q in rs.resample(f):
                        x = q.to_ndarray().T.astype(np.float32)
                        w.write(np.ascontiguousarray(x).tobytes())
                        n += len(x)
    begin = begin or 0.0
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
            r.note = f"{lost:.0%} of the samples were cut off and had to be estimated" + (", so some roughness can remain" if lost > 0.3 else "")
        elif r.method == "fill":
            k, pad = rate // 100, rate // 500
            i, j = i - pad, j + pad
            if i - k < 0 or j + k > n:
                r.method, r.note = "", "the gap touches the start or end of the sound"
                continue
            x[i - k : j + k] = fill_gap(x, i, j, rate)
    e = out.add_stream("aac", rate=rate, layout=layout)
    e.codec_context.bit_rate = 256000 if ch == 2 else 160000
    shift = round(begin * rate)
    for k in range(0, n, 1024):
        block = np.ascontiguousarray(x[k : k + 1024].T)  # not limited to 1.0: lossy sound goes a little above, and cutting it there would clip it
        f = av.AudioFrame.from_ndarray(block, format="fltp", layout=layout)
        f.sample_rate, f.pts, f.time_base = rate, k + shift, Fraction(1, rate)
        mux(e.encode(f))
    mux(e.encode(None))
    del x


def _copy_streams(src: Path, out: Any, mux: Callable[[Any], None], skip_first_sound: bool, warnings: list[str]) -> None:
    with open_media(src) as c:
        pairs = {}
        for st in [*c.streams.audio[1 if skip_first_sound else 0 :], *c.streams.subtitles]:
            try:
                pairs[st.index] = out.add_stream_from_template(st)
            except (av.FFmpegError, ValueError, TypeError):
                warnings.append(f"a {st.type} track ({st.codec_context.name if st.codec_context else 'unknown'}) could not be kept in this file type")
        if not pairs:
            return
        for p in c.demux([c.streams[i] for i in pairs]):
            if p.dts is None:
                continue
            p.stream = pairs[p.stream.index]
            mux(p)


def default_output(src: Path) -> Path:
    ext = src.suffix.lower() if src.suffix.lower() in (".mp4", ".mov", ".mkv", ".m4v") else ".mp4"
    out = src.with_name(f"{src.stem}.fixed{ext}")
    k = 2
    while out.exists():
        out = src.with_name(f"{src.stem}.fixed{k}{ext}")
        k += 1
    return out


def fix(s: Signals, cands: list[Candidate], cuts: list[int], output: str | Path | None = None, overwrite: bool = False,
        stop: Callable[[], bool] = lambda: False) -> FixResult:  # fmt: skip
    src = s.info.path
    if output and (str(output).startswith(("\\\\", "//")) or "\0" in str(output)):
        raise GlitchLensError("Give a local path for the output. Network addresses are not used.")
    out = Path(output).expanduser() if output else default_output(src)
    if out.suffix.lower() not in (".mp4", ".mov", ".mkv", ".m4v"):
        raise GlitchLensError("The output name must end in .mp4, .mov, .m4v or .mkv")
    if out.exists() and (out.resolve() == src.resolve() or out.samefile(src)):
        raise GlitchLensError("The output is the original file. GlitchLens never overwrites the original: choose another name.")
    if out.exists() and not overwrite:
        raise GlitchLensError(f"{out.name} already exists. Choose another name, or allow overwriting it.")
    if not out.parent.is_dir():
        raise GlitchLensError(f"The output folder does not exist: {out.parent}")
    repairs = plan(cands, s, cuts)
    for i, r in enumerate(repairs):
        r.index = i
    result = FixResult(None, repairs)
    if not any(r.done for r in repairs):
        return result
    part = out.with_name(f".{out.stem}.part{out.suffix}")
    pcm = out.with_name(f".{out.stem}.part.pcm")
    size = src.stat().st_size
    if shutil.disk_usage(out.parent).free < size + 50_000_000:
        raise GlitchLensError(f"Not enough free disk space next to {out.name}: at least {(size + 50_000_000) / 1e6:.0f} MB is needed.")
    sound = [r for r in repairs if r.method in ("declip", "fill")]
    picture = [r for r in repairs if r.method in ("interpolate", "hold", "gain")]
    try:
        with av.open(part, "w", options={"movflags": "+faststart"} if out.suffix.lower() != ".mkv" else {}) as c:
            _assemble(src, s, picture, sound, c, pcm, result.warnings, stop, cuts)
        if any(r.done for r in repairs):
            part.replace(out)
            result.output = out
    except OSError as e:  # PyAV errors are OSErrors too
        full = shutil.disk_usage(out.parent).free < 1_000_000 or getattr(e, "errno", 0) == 28
        raise GlitchLensError("The disk is full, so the repaired file could not be written." if full else f"Could not write {out.name}: {e}") from e
    finally:
        for p in (part, pcm):
            with contextlib.suppress(OSError):
                p.unlink(missing_ok=True)
    return result


def _assemble(src: Path, s: Signals, picture: list[Repair], sound: list[Repair], c: Any, pcm: Path, warnings: list[str],
              stop: Callable[[], bool], cuts: list[int]) -> None:  # fmt: skip
    """Write each track to memory-light packet queues in turn; the container interleaves them."""
    queue: list[Any] = []

    def keep(p: Any) -> None:
        queue.extend(p if isinstance(p, list) else [p])

    if picture:
        _write_video(src, s, picture, c, keep, stop, cuts)
    else:
        with open_media(src) as i:
            v = i.streams.video[0]
            o = c.add_stream_from_template(v)
            for p in i.demux(v):
                if p.dts is not None:
                    p.stream = o
                    queue.append(p)
    if s.info.has_audio and sound:
        _write_sound(src, sound, c, keep, pcm, s.t0)
    _copy_streams(src, c, keep, bool(sound), warnings)
    queue.sort(key=lambda p: float((p.dts if p.dts is not None else p.pts or 0) * p.time_base))
    for p in queue:
        c.mux(p)
