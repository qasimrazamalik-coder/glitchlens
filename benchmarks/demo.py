"""Make the demo video: The Daily Dweebs with six planted mistakes and one deliberate flash.

    python benchmarks/fetch.py && python benchmarks/demo.py     writes media/demo/dweebs_broken.mp4

The Daily Dweebs, (c) 2017 Blender Animation Studio, CC BY 4.0, https://studio.blender.org/films/dailydweebs/
"""

from __future__ import annotations

from fractions import Fraction

import av
import numpy as np
from build import RATE, solid
from common import ROOT

SRC = ROOT / "media" / "src" / "blender_3855.mp4"
OUT = ROOT / "media" / "demo" / "dweebs_broken.mp4"


def main() -> None:
    OUT.parent.mkdir(parents=True, exist_ok=True)
    with av.open(SRC) as c:
        r = av.AudioResampler("fltp", "stereo", RATE)
        parts = [g.to_ndarray() for f in c.decode(audio=0) for g in r.resample(f)]
        sound = np.concatenate(parts, 1).T.copy()
    with av.open(SRC) as c:
        frames = [f.to_ndarray(format="yuv420p") for f in c.decode(video=0)]
    h = frames[0].shape[0] * 2 // 3
    fps = 24
    order = list(range(len(frames)))
    cut = next(i for i in range(60, 120) if np.abs(frames[i][:h].astype(int) - frames[i - 1][:h]).mean() > 30)
    order[round(8.75 * fps)] = round(44 * fps)  # one frame from another scene
    for i in range(round(14.5 * fps), round(14.5 * fps) + 7):  # the picture sticks for seven frames
        order[i] = round(14.5 * fps) - 1
    out = [frames[i] for i in order]
    out[cut] = solid(frames[cut], h, 235)  # style: a white flash on the first cut
    out[round(20.25 * fps)] = solid(frames[0], h, 16)  # one black frame
    for i in range(round(31 * fps), round(32.6 * fps)):  # brightness flicker
        y = out[i].astype(np.float32)
        y[:h] = np.clip(16 + (y[:h] - 16) * (1.07 if i % 2 else 0.93), 16, 235)
        out[i] = np.round(y).astype(np.uint8)
    a, b = int(25.31 * RATE), int(25.45 * RATE)
    sound[a:b] = 0  # the sound drops out for 140 ms
    a, b = int(46.13 * RATE), int(46.43 * RATE)
    sound[a:b] = np.clip(sound[a:b] * 5 / np.abs(sound[a:b]).max(), -1, 1)  # overdriven for 300 ms
    with av.open(OUT, "w") as c:
        v = c.add_stream("libx264", rate=fps, options={"crf": "17", "preset": "medium", "threads": "4"})
        v.codec_context.width, v.codec_context.height, v.codec_context.pix_fmt = frames[0].shape[1], h, "yuv420p"
        s = c.add_stream("aac", rate=RATE, layout="stereo")
        s.codec_context.bit_rate = 192000
        for i, x in enumerate(out):
            f = av.VideoFrame.from_ndarray(x, format="yuv420p")
            f.pts, f.time_base = i, Fraction(1, fps)
            c.mux(v.encode(f))
        c.mux(v.encode(None))
        for k in range(0, len(sound), 1024):
            q = av.AudioFrame.from_ndarray(np.ascontiguousarray(sound[k : k + 1024].T), format="fltp", layout="stereo")
            q.sample_rate, q.pts, q.time_base = RATE, k, Fraction(1, RATE)
            c.mux(s.encode(q))
        c.mux(s.encode(None))
    print(OUT)


if __name__ == "__main__":
    main()
