"""Requirement: a repair changes only what it says, in every common file type, and says what it could not keep."""

from __future__ import annotations

import asyncio
import os
import sys
import threading
from fractions import Fraction
from pathlib import Path

import av
import clips
import numpy as np
import pytest

from glitchlens import core, media
from glitchlens.errors import GlitchLensError


def one(p: Path, kind: str) -> int:
    return next(i for i, c in enumerate(core.scan(p).candidates, 1) if c.kind == kind)


def broken(f: list, x: np.ndarray) -> None:
    clips.black(f, x)
    clips.dropout(f, x)


def encode(path: Path, codec: str = "libx264", fmt: str = "yuv420p", options: dict[str, str] | None = None, sound: str = "aac", rate: int = 48000,
           layout: str = "stereo", facts: bool = False, size: tuple[int, int] = (clips.W, clips.H)) -> Path:  # fmt: skip
    n = 120
    frames, x = [clips.picture(i) for i in range(n)], clips.music(n / clips.FPS)
    broken(frames, x)
    with av.open(path, "w") as c:
        v = c.add_stream(codec, rate=clips.FPS, options=options or {})
        v.codec_context.width, v.codec_context.height, v.codec_context.pix_fmt = *size, fmt
        a = c.add_stream(sound, rate=rate, layout=layout)
        if facts:
            c.metadata.update({"title": "My film", "artist": "Somebody"})
            a.metadata["language"] = "deu"
            c.set_chapters([{"id": 1, "start": 0, "end": 2000, "time_base": Fraction(1, 1000), "metadata": {"title": "One"}}])
        for i, p in enumerate(frames):
            f = av.VideoFrame.from_ndarray(np.ascontiguousarray(p), format="bgr24").reformat(size[0], size[1], fmt)
            f.pts, f.time_base = i, Fraction(1, clips.FPS)
            c.mux(v.encode(f))
        c.mux(v.encode(None))
        rs = av.AudioResampler(format=a.codec_context.format.name, layout=layout, rate=rate, frame_size=a.codec_context.frame_size or 1024)
        for k in range(0, len(x), 1024):
            q = av.AudioFrame.from_ndarray(np.ascontiguousarray(x[k : k + 1024].T), format="fltp", layout="stereo")
            q.sample_rate, q.pts, q.time_base = clips.RATE, k, Fraction(1, clips.RATE)
            for r in rs.resample(q):
                c.mux(a.encode(r))
        for r in rs.resample(None):
            c.mux(a.encode(r))
        c.mux(a.encode(None))
    return path


def pictures(p: Path) -> list[bytes]:
    with av.open(p) as c:
        return [f.to_ndarray().tobytes() for f in c.decode(video=0)]


@pytest.mark.parametrize("codec", ["libx264", "libx265"])
@pytest.mark.parametrize("out", ["out.mkv", "out.mp4"])
@pytest.mark.parametrize("gop", ["30", "250"])
def test_sound_repair_keeps_every_picture_of_an_mkv(tmp_path: Path, codec: str, out: str, gop: str) -> None:
    """Matroska stores no decoding times; packets without one were dropped, and the pictures with them."""
    p = encode(tmp_path / "a.mkv", codec, options={"bf": "3", "g": gop, "preset": "fast"} | ({"x265-params": "log-level=error"} if codec == "libx265" else {}))
    n = one(p, "dropout")
    core.fix(p, tmp_path / out, [n])
    assert pictures(p) == pictures(tmp_path / out)
    assert core.verify(p, tmp_path / out, [n])[0].ok


@pytest.mark.parametrize(("name", "codec", "fmt"), [("a.mp4", "libx265", "yuv420p10le"), ("a.mov", "prores_ks", "yuv422p10le")])
def test_ten_bit_picture_repair(tmp_path: Path, name: str, codec: str, fmt: str) -> None:
    p = encode(tmp_path / name, codec, fmt, sound="pcm_s16le" if name.endswith("mov") else "aac")
    n = one(p, "black")
    core.fix(p, tmp_path / f"out{p.suffix}", [n])
    rep = core.verify(p, tmp_path / f"out{p.suffix}", [n])[0]
    assert rep.ok, rep
    with av.open(tmp_path / f"out{p.suffix}") as c:
        v = c.streams.video[0].codec_context
        assert (v.name, v.codec_tag) == ("hevc", "hvc1")
        assert "10" in v.pix_fmt


def test_rgb_source_is_labelled_as_what_it_became(tmp_path: Path) -> None:
    p = encode(tmp_path / "a.mkv", "libx264rgb", "bgr24")
    n = one(p, "black")
    core.fix(p, tmp_path / "out.mkv", [n])
    with av.open(p) as a, av.open(tmp_path / "out.mkv") as b:
        x, y = next(a.decode(video=0)), next(b.decode(video=0))
        assert (y.colorspace, y.color_range) == (1, 1)
        # BT.709 by hand: converting back with FFmpeg rounds differently on every platform and hid a wrong range
        r, g, b = x.to_ndarray(format="rgb24").mean((0, 1)) / 255
        stored = [np.frombuffer(p, np.uint8).reshape(p.height, p.line_size)[:, : p.width].mean() for p in y.planes]
    luma = 0.2126 * r + 0.7152 * g + 0.0722 * b
    shift = np.array(stored) - [16 + 219 * luma, 128 + 224 * (b - luma) / 1.8556, 128 + 224 * (r - luma) / 1.5748]
    assert np.abs(shift).max() < 0.5, shift


def test_facts_about_the_file_are_kept(tmp_path: Path) -> None:
    for end in ("mp4", "mkv"):
        p = encode(tmp_path / f"a.{end}", facts=True)
        core.fix(p, tmp_path / f"out.{end}", [one(p, "black"), one(p, "dropout")])
        with av.open(tmp_path / f"out.{end}") as c:
            facts = {k.lower(): v for k, v in c.metadata.items()}
            assert (facts["title"], facts["artist"]) == ("My film", "Somebody")
            assert c.streams.audio[0].metadata["language"] in ("deu", "ger")
            assert len(c.chapters()) == 1


def test_sound_format_is_kept(tmp_path: Path) -> None:
    p = encode(tmp_path / "a.mkv", layout="5.1")
    core.fix(p, tmp_path / "out.mkv", [one(p, "dropout")])
    q = encode(tmp_path / "b.mov", sound="pcm_s24le", rate=96000)
    core.fix(q, tmp_path / "out.mov", [one(q, "dropout")])
    with av.open(tmp_path / "out.mkv") as c, av.open(tmp_path / "out.mov") as d:
        assert c.streams.audio[0].codec_context.layout.name == "5.1"
        a = d.streams.audio[0].codec_context
        assert (a.name, a.sample_rate) == ("pcm_s24le", 96000)


def test_a_changed_sound_format_is_said(tmp_path: Path) -> None:
    p = encode(tmp_path / "a.mkv", sound="pcm_s16le", rate=22050)
    r, _ = core.fix(p, tmp_path / "out.mp4", [one(p, "dropout")])
    assert any("22050 Hz" in w for w in r.warnings), r.warnings


def has(name: str) -> bool:
    try:
        av.Codec(name, "w")
    except (av.FFmpegError, ValueError):
        return False
    return True


@pytest.mark.skipif(not has("libsvtav1"), reason="no AV1 encoder in this PyAV")
@pytest.mark.parametrize("name", ["a.mkv", "a.mp4"])
def test_av1_sound_repair(tmp_path: Path, name: str) -> None:
    p = encode(tmp_path / name, "libsvtav1", options={"preset": "10", "svtav1-params": "enable-qm=0"})
    core.fix(p, tmp_path / f"out{p.suffix}", [one(p, "dropout")])
    assert pictures(p) == pictures(tmp_path / f"out{p.suffix}")


@pytest.mark.parametrize(
    ("name", "codec", "sound", "ext"),
    [
        ("a.avi", "mpeg4", "pcm_s16le", ".mov"),
        ("a.avi", "mpeg4", "libmp3lame", ".mp4"),
        ("a.avi", "mpeg4", "adpcm_ms", ".mp4"),
        ("a.wmv", "wmv2", "libmp3lame", ".mp4"),
        ("a.mpg", "mpeg2video", "ac3", ".mp4"),
    ],
)
@pytest.mark.parametrize("kind", ["black", "dropout"])
def test_other_containers(tmp_path: Path, name: str, codec: str, sound: str, ext: str, kind: str) -> None:
    p = encode(tmp_path / name, codec, sound=sound, options={"b": "6000000"})
    n = [one(p, kind)]
    r, _ = core.fix(p, None, n)
    assert r.output
    assert r.output.suffix == ext
    rep = core.verify(p, r.output, n)[0]
    assert rep.ok, rep


def test_a_format_that_does_not_fit(tmp_path: Path) -> None:
    p = encode(tmp_path / "a.wmv", "wmv2", sound="libmp3lame", options={"b": "6000000"})
    r, _ = core.fix(p, tmp_path / "out.mkv", [one(p, "dropout")])
    assert any("the picture (wmv2)" in w and "encoded again" in w for w in r.warnings), r.warnings
    p = encode(tmp_path / "a.avi", "mpeg4", sound="adpcm_ms", options={"b": "6000000"})
    r, _ = core.fix(p, tmp_path / "out.mp4", [one(p, "black")])
    assert any("the sound (adpcm_ms)" in w and "encoded again" in w for w in r.warnings), r.warnings
    with av.open(tmp_path / "out.mp4") as c:
        assert c.streams.audio[0].codec_context.name == "aac"


def test_fragmented_mp4(tmp_path: Path) -> None:
    p = clips.make(tmp_path / "a.mp4", edit=clips.dropout)
    q = tmp_path / "b.mp4"
    with av.open(p) as c, av.open(q, "w", options={"movflags": "frag_keyframe+empty_moov"}) as o:
        pairs = {s.index: o.add_stream_from_template(s) for s in c.streams}
        for k in c.demux():
            if k.dts is not None:
                k.stream = pairs[k.stream.index]
                o.mux(k)
    core.fix(q, tmp_path / "out.mp4", [one(q, "dropout")])
    rep = core.verify(q, tmp_path / "out.mp4", [one(q, "dropout")])[0]
    assert rep.ok, rep


def test_interlaced_video_stays_interlaced(tmp_path: Path) -> None:
    p = encode(tmp_path / "a.mp4", options={"x264-params": "tff=1"})
    core.fix(p, tmp_path / "out.mp4", [one(p, "black")])
    with av.open(tmp_path / "out.mp4") as c:
        assert next(c.decode(video=0)).interlaced_frame


def test_fix_then_verify_without_ids(tmp_path: Path) -> None:
    """An unsure case that nobody repaired must not turn a good repair into a failure."""
    p = clips.make(tmp_path / "a.mp4", edit=clips.broken)
    s = core.scan(p)
    s.candidates[one(p, "dropout") - 1].verdict = "unsure"
    core.fix(p, tmp_path / "out.mp4")
    rep = core.verify(p, tmp_path / "out.mp4")[0]
    assert rep.ok, rep
    assert "dropout" not in {c.kind for c in rep.checks}


def test_two_repairs_to_one_output_at_once(bad: Path, tmp_path: Path) -> None:
    core.scan(bad)
    said: list[str] = []

    def run() -> None:
        try:
            core.fix(bad, tmp_path / "out.mp4")
            said.append("done")
        except GlitchLensError as e:
            said.append(str(e))

    ts = [threading.Thread(target=run) for _ in range(3)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert said.count("done") == 1, said
    assert core.verify(bad, tmp_path / "out.mp4")[0].ok
    assert [p.name for p in tmp_path.iterdir()] == ["out.mp4"]


def test_no_other_file_is_touched(bad: Path, tmp_path: Path) -> None:
    mine = [tmp_path / ".out.part.mp4", tmp_path / ".out.part.pcm"]
    for p in mine:
        p.write_text("mine")
    core.fix(bad, tmp_path / "out.mp4")
    assert [p.read_text() for p in mine] == ["mine", "mine"]


@pytest.mark.parametrize("name", ["x.m3u8", "x.ffconcat", "x.mp4", "x.mpd"])
def test_playlists_cannot_open_other_files(bad: Path, tmp_path: Path, name: str) -> None:
    (tmp_path / "seg.mp4").write_bytes(bad.read_bytes())
    with av.open(bad) as c, av.open(tmp_path / "seg.ts", "w") as o:
        v = o.add_stream_from_template(c.streams.video[0])
        for p in c.demux(video=0):
            if p.dts is not None:
                p.stream = v
                o.mux(p)
    hls = "#EXTM3U\n#EXT-X-TARGETDURATION:6\n#EXTINF:6,\nseg.ts\n#EXT-X-ENDLIST\n"
    for text in (hls, "ffconcat version 1.0\nfile seg.mp4\n"):
        p = tmp_path / name
        p.write_text(text)
        with pytest.raises(GlitchLensError, match="Cannot read"):
            core.scan(p)


@pytest.mark.parametrize("start", ["\\\\", "//", "/\\", "\\/", " //"])
def test_network_shares_are_refused_however_written(bad: Path, start: str) -> None:
    address = f"{start}localhost/share/a.mp4"
    assert media.is_remote(address)
    with pytest.raises(GlitchLensError, match="local"):
        core.scan(address)
    with pytest.raises(GlitchLensError, match="local"):
        core.fix(bad, address)


def test_error_text_is_clean(tmp_path: Path) -> None:
    with pytest.raises(GlitchLensError) as e:
        core.scan(tmp_path / "a\u202eb\u200b.mp4")
    assert str(e.value).isprintable()


def test_a_folder_that_cannot_be_written(bad: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import tempfile

    def refuse(*_: object, **__: object) -> None:
        raise PermissionError(13, "Permission denied")

    monkeypatch.setattr(tempfile, "mkstemp", refuse)
    with pytest.raises(GlitchLensError, match="Could not write"):
        core.fix(bad, tmp_path / "out.mp4")


@pytest.mark.skipif(os.name != "nt", reason="these names are allowed elsewhere")
@pytest.mark.parametrize("name", ["a?.mp4", "a.mp4:b.mp4"])
def test_names_that_windows_refuses(bad: Path, tmp_path: Path, name: str) -> None:
    with pytest.raises(GlitchLensError, match="does not allow"):
        core.fix(bad, f"{tmp_path}\\{name}")
    assert list(tmp_path.iterdir()) == []


def test_cancelling_over_mcp_stops_the_repair(tmp_path: Path) -> None:
    import anyio
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client

    p = clips.make(tmp_path / "a.mp4", seconds=60, edit=clips.broken)
    out = tmp_path / "out.mp4"

    async def talk() -> None:
        params = StdioServerParameters(command=sys.executable, args=["-m", "glitchlens", "mcp"], env=dict(os.environ))
        async with stdio_client(params) as (r, w), ClientSession(r, w) as s:
            await s.initialize()
            await s.call_tool("scan", {"path": str(p)})
            with anyio.move_on_after(1.0) as limit:
                await s.call_tool("fix", {"path": str(p), "output": str(out)})
            assert limit.cancelled_caught
            for _ in range(100):
                await anyio.sleep(0.1)
                if [x.name for x in tmp_path.iterdir()] == ["a.mp4"]:
                    break
            await anyio.sleep(8)
            assert [x.name for x in tmp_path.iterdir()] == ["a.mp4"]
            again = await s.call_tool("scan", {"path": str(p)})
            assert "MISTAKES" in again.content[0].text

    asyncio.run(talk())
