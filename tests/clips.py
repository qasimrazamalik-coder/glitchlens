"""Small synthetic clips made by the tests themselves, so no footage is stored in the repository."""

from __future__ import annotations

from collections.abc import Callable
from fractions import Fraction
from pathlib import Path

import av
import cv2
import numpy as np

RATE = 48000
FPS = 30
W, H = 320, 180


def _texture(seed: int) -> np.ndarray:
    r = np.random.default_rng(seed)
    a = r.integers(30, 226, (24, 40, 3), np.uint8)
    return np.asarray(cv2.resize(a, (W * 2, H * 2), interpolation=cv2.INTER_CUBIC))


def picture(i: int, seed: int = 1) -> np.ndarray:
    """A textured scene panning steadily, with a ball crossing it. BGR."""
    t = _texture(seed)
    f = np.ascontiguousarray(t[(np.arange(H) + i // 2) % len(t)][:, (np.arange(W) + 2 * i) % t.shape[1]])
    cv2.circle(f, (20 + (3 * i) % (W - 40), 90), 14, (250, 250, 250), -1)
    return f


def music(seconds: float, seed: int = 5) -> np.ndarray:
    """Speech-like sound without a beat: harmonics with slow random loudness, plus a noise floor."""
    r = np.random.default_rng(seed)
    n = int(seconds * RATE)
    t = np.arange(n) / RATE
    env = 0.6 + 0.4 * np.interp(t, np.arange(0, seconds + 1, 0.35), r.random(len(np.arange(0, seconds + 1, 0.35))))
    x = sum(np.sin(2 * np.pi * 180 * k * t + k) / k for k in range(1, 9)) * 0.12 * env + r.normal(0, 0.004, n)
    return np.repeat(x[:, None], 2, 1).astype(np.float32)


def write(path: Path, frames: list[np.ndarray], sound: np.ndarray | None = None, fps: int = FPS, times: list[float] | None = None,
          codec: str = "libx264") -> Path:  # fmt: skip
    path.parent.mkdir(parents=True, exist_ok=True)
    with av.open(path, "w") as c:
        v = c.add_stream(codec, rate=fps, options={"crf": "14", "preset": "veryfast", "threads": "2"} if codec == "libx264" else {})
        v.codec_context.height, v.codec_context.width = frames[0].shape[:2]
        v.codec_context.pix_fmt = "yuv420p"
        v.codec_context.time_base = Fraction(1, 90000)
        a = c.add_stream("aac", rate=RATE, layout="stereo") if sound is not None else None
        for i, x in enumerate(frames):
            f = av.VideoFrame.from_ndarray(np.ascontiguousarray(x), format="bgr24")
            f.pts, f.time_base = round((times[i] if times else i / fps) * 90000), Fraction(1, 90000)
            c.mux(v.encode(f))
        c.mux(v.encode(None))
        if a is not None and sound is not None:
            for k in range(0, len(sound), 1024):
                q = av.AudioFrame.from_ndarray(np.ascontiguousarray(sound[k : k + 1024].T), format="fltp", layout="stereo")
                q.sample_rate, q.pts, q.time_base = RATE, k, Fraction(1, RATE)
                c.mux(a.encode(q))
            c.mux(a.encode(None))
    return path


Edit = Callable[[list[np.ndarray], np.ndarray], None]


def make(path: Path, seconds: float = 6, edit: Edit | None = None, sound: bool = True, seed: int = 1, **kw: object) -> Path:
    n = int(seconds * FPS)
    frames, x = [picture(i, seed) for i in range(n)], music(seconds)
    if edit:
        edit(frames, x)
    return write(path, frames, x if sound else None, **kw)  # type: ignore[arg-type]


# ---- one function per mistake; each says where it put it -------------------------------------


def black(f: list[np.ndarray], x: np.ndarray, at: int = 71) -> None:
    f[at] = np.zeros_like(f[at])


def foreign(f: list[np.ndarray], x: np.ndarray, at: int = 97) -> None:
    f[at] = picture(at + 400, seed=9)


def freeze(f: list[np.ndarray], x: np.ndarray, at: int = 50, length: int = 8) -> None:
    for i in range(at, at + length):
        f[i] = f[at - 1]


def flicker(f: list[np.ndarray], x: np.ndarray, at: int = 118, length: int = 30) -> None:
    for i in range(at, at + length):
        f[i] = np.clip(f[i] * (1.09 if i % 2 else 0.91), 0, 255).astype(np.uint8)


def dropout(f: list[np.ndarray], x: np.ndarray, at: float = 1.13, length: float = 0.12) -> None:
    x[int(at * RATE) : int((at + length) * RATE)] = 0


def clip(f: list[np.ndarray], x: np.ndarray, at: float = 5.02, length: float = 0.25) -> None:
    i, j = int(at * RATE), int((at + length) * RATE)
    x[i:j] = np.clip(x[i:j] * 4 / np.abs(x[i:j]).max(), -1, 1)


def blast(f: list[np.ndarray], x: np.ndarray, at: float = 3.4, length: float = 0.3, fade: float = 0.0) -> None:
    """Far too loud for a moment, but with so few cut peaks that hardly any sample is flat. fade: seconds it takes to die away."""
    r = np.random.default_rng(8)
    x[:] = np.repeat(r.normal(0, 0.02, len(x))[:, None], 2, 1)
    i, j = int(at * RATE), int((at + length) * RATE)
    k = min(len(x), j + int(fade * RATE))
    gain = np.r_[np.full(j - i, 20.0), np.geomspace(20, 1, k - j)][:, None]
    x[i:k] = np.clip(x[i:k] * gain, -1, 1)


def broken(f: list[np.ndarray], x: np.ndarray) -> None:
    for e in (black, foreign, freeze, flicker, dropout, clip):
        e(f, x)
