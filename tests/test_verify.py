"""Requirement: verify passes a good repair, and fails a file that differs anywhere else."""

from __future__ import annotations

import asyncio
import os
import struct
import sys
import time
from collections.abc import Callable
from fractions import Fraction
from pathlib import Path

import av
import clips
import cv2
import numpy as np
import pytest
from test_formats import encode, one

from glitchlens import cli, core
from glitchlens.compare import picture_problems, shift_seconds
from glitchlens.errors import GlitchLensError


def two(f: list, x: np.ndarray) -> None:
    clips.black(f, x)
    clips.dropout(f, x)
    # the channels differ, so that swapping them can be heard
    x[:, 1] = 0.6 * x[:, 1] + 0.05 * np.sin(np.arange(len(x)) * 2 * np.pi * 3000 / clips.RATE) * (x[:, 1] != 0)


@pytest.fixture(scope="module")
def pair(tmp_path_factory: pytest.TempPathFactory) -> tuple[Path, Path]:
    d = tmp_path_factory.mktemp("pair")
    p = clips.make(d / "a.mp4", edit=two)
    core.fix(p, d / "b.mp4", [one(p, "black"), one(p, "dropout")])
    return p, d / "b.mp4"


def again(src: Path, dst: Path, picture: Callable = lambda i, f: f, sound: Callable = lambda x: x, move: Callable = lambda i: 0.0) -> Path:
    with av.open(src) as c:
        frames = [f.to_ndarray(format="bgr24") for f in c.decode(video=0)]
    with av.open(src) as c:
        x = np.concatenate([f.to_ndarray().T for f in c.decode(audio=0)])
    return clips.write(dst, [picture(i, f.copy()) for i, f in enumerate(frames)], sound(x.copy()).astype(np.float32),
                       times=[i / clips.FPS + move(i) for i in range(len(frames))])  # fmt: skip


def third(i: int, f: np.ndarray) -> np.ndarray:
    return cv2.resize(cv2.resize(f, None, fx=0.3, fy=0.3, interpolation=cv2.INTER_AREA), (f.shape[1], f.shape[0]))


def box(i: int, f: np.ndarray) -> np.ndarray:
    f[70:100, 200:240] = (0, 0, 255)
    return f


def lowpass(x: np.ndarray) -> np.ndarray:
    f = np.fft.rfft(x, axis=0)
    f[int(len(x) * 900 / clips.RATE) :] = 0
    return np.fft.irfft(f, len(x), axis=0)


def loudness(x: np.ndarray, k: float) -> np.ndarray:
    x[int(4.0 * clips.RATE) : int(4.5 * clips.RATE)] *= k
    return x


def beep(x: np.ndarray) -> np.ndarray:
    n = clips.RATE // 2
    x[4 * clips.RATE : 4 * clips.RATE + n] += 0.2 * np.sin(np.arange(n) * 2 * np.pi * 1000 / clips.RATE)[:, None]
    return x


def test_a_good_repair_passes(pair: tuple[Path, Path], tmp_path: Path) -> None:
    rep = core.verify(*pair)[0]
    assert rep.ok, rep
    assert "picture and sound still in sync" in rep.facts
    assert core.verify(pair[0], again(pair[1], tmp_path / "x.mp4"))[0].ok  # encoded once more, nothing else


@pytest.mark.parametrize(
    ("change", "word"),
    [
        ({"picture": lambda i, f: np.repeat(f.mean(2, keepdims=True), 3, 2).astype(np.uint8)}, "picture"),
        ({"picture": lambda i, f: f[..., ::-1]}, "picture"),
        ({"picture": box}, "picture"),
        ({"picture": lambda i, f: cv2.GaussianBlur(f, (0, 0), 4)}, "p"),
        ({"picture": third}, "picture"),
        ({"picture": lambda i, f: f[:, ::-1]}, "picture"),
        ({"move": lambda i: 0.03 if 20 <= i < 60 else 0.0}, "other times"),
        ({"sound": lambda x: x[:, ::-1]}, "sound changed"),
        ({"sound": lowpass}, "sound changed"),
        ({"sound": lambda x: np.concatenate([x[:, :1], -x[:, 1:]], 1)}, "sound changed"),
        ({"sound": lambda x: loudness(x, 0.0)}, "sound changed outside the repairs at 4."),
        ({"sound": lambda x: loudness(x, 0.5)}, "sound changed outside the repairs at 4."),
        ({"sound": beep}, "sound changed outside the repairs at 4."),
        ({"sound": lambda x: np.roll(x, 18 * 48, 0)}, "moved by 18 ms"),
        ({"sound": lambda x: np.roll(x, 48000, 0)}, ""),
    ],
)
def test_other_changes_fail(pair: tuple[Path, Path], tmp_path: Path, change: dict, word: str) -> None:
    rep = core.verify(pair[0], again(pair[1], tmp_path / "x.mp4", **change))[0]
    assert not rep.ok
    assert any(word in p for p in rep.problems), rep.problems


def test_a_missing_track_fails(pair: tuple[Path, Path], tmp_path: Path) -> None:
    def tracks(src: Path, dst: Path, times: int) -> Path:
        with av.open(dst, "w") as o:
            for k in range(times + 1):
                with av.open(src) as c:
                    st = c.streams.audio[0] if k else c.streams.video[0]
                    q = o.add_stream_from_template(st)
                    ps = [p for p in c.demux(st) if p.dts is not None]
                    for p in ps:
                        p.stream = q
                    held.append(ps)
            for ps in held:
                for p in ps:
                    o.mux(p)
        held.clear()
        return dst

    held: list = []
    a = tracks(pair[0], tmp_path / "a.mkv", 2)
    b = tracks(pair[1], tmp_path / "b.mkv", 1)
    assert any("1 of 2 sound tracks" in p for p in core.verify(a, b)[0].problems)


def test_lost_detail_is_measured() -> None:
    area, sharp, free = np.zeros(10), np.full(10, np.nan), np.ones(10, bool)
    sharp[::5] = 0.4
    assert "fine detail" in picture_problems(area, sharp, free, np.arange(10.0))[0][0]
    sharp[::5] = 0.95
    assert picture_problems(area, sharp, free, np.arange(10.0))[0] == []


def test_sync_is_measured_and_not_guessed() -> None:
    r = np.random.default_rng(2)
    x, use = r.normal(0, 0.1, 80000).astype(np.float32), np.ones(100, bool)
    assert shift_seconds(x, x, use) == 0
    assert shift_seconds(x, np.roll(x, 160), use) == pytest.approx(0.02)
    assert shift_seconds(x, r.normal(0, 0.1, 80000).astype(np.float32), use) is None
    tone = np.sin(np.arange(80000) / 8000 * 2 * np.pi * 180).astype(np.float32)
    assert shift_seconds(tone, tone, use) == 0


@pytest.mark.parametrize("seed", range(6))
def test_no_invented_sync_error(tmp_path: Path, seed: int) -> None:
    def edit(f: list, x: np.ndarray) -> None:
        t = np.arange(len(x)) / clips.RATE
        r = np.random.default_rng(seed)
        notes = r.choice([220, 262, 330, 392, 440], 40)[(t * 4).astype(int)]
        x[:] = (0.2 * np.sin(2 * np.pi * np.cumsum(notes) / clips.RATE) * np.exp(-3 * (t * 4 % 1)))[:, None]
        clips.dropout(f, x, at=2.63)

    p = clips.make(tmp_path / "a.mp4", edit=edit)
    ids = [i for i, c in enumerate(core.scan(p).candidates, 1) if c.kind == "dropout" and abs(c.start - 2.63) < 0.05]
    if not core.fix(p, tmp_path / "b.mp4", ids)[0].output:
        pytest.skip("refused")
    assert not [x for x in core.verify(p, tmp_path / "b.mp4", ids)[0].problems if "moved" in x]


@pytest.mark.parametrize("length", [0.06, 0.1])
def test_repeated_gaps_are_not_filled_with_silence(tmp_path: Path, length: float) -> None:
    def edit(f: list, x: np.ndarray) -> None:
        for at in (2.0, 2.7, 3.5):
            clips.dropout(f, x, at=at, length=length)

    p = clips.make(tmp_path / "a.mp4", edit=edit)
    ids = [i for i, c in enumerate(core.scan(p).candidates, 1) if c.kind == "dropout"]
    assert len(ids) == 3
    r, _ = core.fix(p, tmp_path / "b.mp4", ids)
    s = core.scan(tmp_path / "b.mp4").signals
    for x in r.repairs:
        assert x.done
        assert s.rms[int((x.start + x.end) / 2 / 0.005)] > 0.02
    assert core.verify(p, tmp_path / "b.mp4", ids)[0].ok


def test_a_black_frame_at_a_cut_is_not_a_mixture(tmp_path: Path) -> None:
    for seed in (2, 3, 4, 5, 6, 8):

        def edit(f: list, x: np.ndarray, seed: int = seed) -> None:
            for i in range(90, 180):
                f[i] = clips.picture(i, seed)
            f[90] = np.zeros_like(f[0])

        p = clips.make(tmp_path / f"{seed}.mp4", edit=edit)
        r, _ = core.fix(p, tmp_path / f"{seed}b.mp4", [one(p, "black")])
        assert r.repairs[0].method == "hold"


def turn(src: Path, dst: Path, matrix: tuple[int, ...]) -> Path:
    with av.open(src) as c, av.open(dst, "w") as o:
        pairs = {s.index: o.add_stream_from_template(s) for s in (c.streams.video[0], c.streams.audio[0])}
        pairs[c.streams.video[0].index].set_display_matrix(matrix)
        for p in c.demux():
            if p.dts is not None:
                p.stream = pairs[p.stream.index]
                o.mux(p)
    return dst


@pytest.mark.skipif(not hasattr(av.VideoStream, "set_display_matrix"), reason="needs a newer PyAV")
def test_mirrored_video_stays_mirrored(pair: tuple[Path, Path], tmp_path: Path) -> None:
    flip = (-65536, 0, 0, 0, 65536, 0, 0, 0, 1073741824)
    p = turn(pair[0], tmp_path / "a.mp4", flip)
    n = [one(p, "black")]
    core.fix(p, tmp_path / "b.mp4", n)
    assert core.verify(p, tmp_path / "b.mp4", n)[0].ok
    with av.open(tmp_path / "b.mp4") as c:
        assert struct.unpack("<9i", bytes(next(c.decode(video=0)).side_data.get("DISPLAYMATRIX")))[:5] == flip[:5]
    assert any("mirrored" in x for x in core.verify(p, pair[1], n)[0].problems)


def test_hdr_data_is_kept(tmp_path: Path) -> None:
    hdr = "log-level=error:master-display=G(13250,34500)B(7500,3000)R(34000,16000)WP(15635,16450)L(10000000,1):max-cll=1000,400"
    p = encode(tmp_path / "a.mp4", "libx265", "yuv420p10le", {"x265-params": hdr})
    core.fix(p, tmp_path / "b.mp4", [one(p, "black")])

    def data(q: Path) -> list[tuple]:
        with av.open(q) as c:
            f = next(c.decode(video=0))
        v = struct.unpack("<20i", bytes(f.side_data.get("MASTERING_DISPLAY_METADATA"))[:80])
        return [tuple(a / b for a, b in zip(v[::2], v[1::2], strict=True)), struct.unpack("<2I", bytes(f.side_data.get("CONTENT_LIGHT_LEVEL"))[:8])]

    assert data(p) == data(tmp_path / "b.mp4")


def test_lost_picture_qualities_are_said(tmp_path: Path) -> None:
    p = encode(tmp_path / "a.mov", "prores_ks", "yuva444p10le", {"profile": "4444"}, sound="pcm_s16le")
    r, _ = core.fix(p, tmp_path / "b.mov", [one(p, "black")])
    assert any("transparency" in w for w in r.warnings), r.warnings
    with av.open(tmp_path / "b.mov") as c:
        assert c.streams.video[0].codec_context.pix_fmt == "yuv444p10le"


def test_timecode_track(tmp_path: Path) -> None:
    p = encode(tmp_path / "x.mp4")
    with av.open(p) as c, av.open(tmp_path / "a.mov", "w") as o:
        pairs = {s.index: o.add_stream_from_template(s) for s in (c.streams.video[0], c.streams.audio[0])}
        pairs[0].metadata["timecode"] = "01:00:00:00"
        o.start_encoding()
        for k in c.demux():
            if k.dts is not None:
                k.stream = pairs[k.stream.index]
                o.mux(k)
    with av.open(tmp_path / "a.mov") as c:
        assert any("timecode" in s.metadata for s in c.streams)
    for kind in ("dropout", "black"):
        r, _ = core.fix(tmp_path / "a.mov", tmp_path / f"{kind}.mov", [one(tmp_path / "a.mov", kind)])
        assert r.output
        assert any("timecode" in w for w in r.warnings)


def test_chapters_and_date_are_said_once(tmp_path: Path) -> None:
    p = tmp_path / "a.mp4"
    encode(p, facts=True)
    q = tmp_path / "b.mp4"
    with av.open(p) as c, av.open(q, "w") as o:
        pairs = {s.index: o.add_stream_from_template(s) for s in (c.streams.video[0], c.streams.audio[0])}
        o.metadata["creation_time"] = "2020-01-02T03:04:05Z"
        o.set_chapters([{"id": 1, "start": 0, "end": 2000, "time_base": Fraction(1, 1000), "metadata": {"title": "One"}}])
        for k in c.demux(c.streams.video[0], c.streams.audio[0]):
            if k.dts is not None:
                k.stream = pairs[k.stream.index]
                o.mux(k)
    r, _ = core.fix(q, tmp_path / "c.mp4", [one(q, "black")])
    assert r.warnings == []
    with av.open(tmp_path / "c.mp4") as c:
        assert c.metadata["creation_time"].count("2020") == 1
        assert len(c.chapters()) == 1


def test_pictures_never_replace_a_file(pair: tuple[Path, Path], tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    (tmp_path / "mine.png").write_bytes(b"mine")
    assert cli.main(["look", str(pair[0]), "--ids", "1", "--picture", str(tmp_path / "mine.png")]) == 2
    assert "already exists" in capsys.readouterr().err
    assert (tmp_path / "mine.png").read_bytes() == b"mine"


def test_empty_id_list(pair: tuple[Path, Path]) -> None:
    with pytest.raises(GlitchLensError, match="empty"):
        core.fix(pair[0], None, [])


def test_a_colon_in_a_name_is_not_an_address(tmp_path: Path) -> None:
    from glitchlens import media

    assert not media.is_remote("Interview: part 1.mp4")
    assert media.is_remote("http://x/y")
    assert media.is_remote("smb://x/y")


def test_a_cancelled_scan_does_not_block_the_next(tmp_path: Path) -> None:
    import anyio
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client

    some = [clips.picture(i) for i in range(30)]
    long, short = clips.write(tmp_path / "long.mp4", some * 300), clips.make(tmp_path / "short.mp4", seconds=2)

    async def talk() -> None:
        params = StdioServerParameters(command=sys.executable, args=["-m", "glitchlens", "mcp"], env=dict(os.environ))
        async with stdio_client(params) as (r, w), ClientSession(r, w) as s:
            await s.initialize()
            t = time.monotonic()
            await s.call_tool("scan", {"path": str(short)})
            alone = time.monotonic() - t
            with anyio.move_on_after(0.5) as limit:
                await s.call_tool("scan", {"path": str(long)})
            assert limit.cancelled_caught
            t = time.monotonic()
            await s.call_tool("scan", {"path": str(tmp_path / "missing.mp4")})
            await s.call_tool("look", {"path": str(short)})
            assert time.monotonic() - t < alone + 2

    asyncio.run(talk())
