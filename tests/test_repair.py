"""Requirement: repairs go to a new file, remove the problem, add nothing and leave the rest alone."""

from __future__ import annotations

import hashlib
import shutil
import tempfile
from collections.abc import Callable
from pathlib import Path

import av
import clips
import numpy as np
import pytest

from glitchlens import core
from glitchlens.errors import GlitchLensError


def sha(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def all_ids(p: Path) -> list[int]:
    return list(range(1, len(core.scan(p).candidates) + 1))


def test_fix_and_verify_every_type(bad: Path, tmp_path: Path) -> None:
    before = sha(bad)
    ids = all_ids(bad)
    r, _ = core.fix(bad, tmp_path / "out.mp4", ids)
    assert all(x.done for x in r.repairs), r.repairs
    rep, image = core.verify(bad, tmp_path / "out.mp4", ids)
    assert rep.ok, rep
    assert len(rep.checks) == len(ids)
    assert {c.status for c in rep.checks} == {"pass"}
    assert image is not None
    assert sha(bad) == before
    assert not list(tmp_path.glob(".*part*"))


def test_a_blast_is_turned_down_and_verify_can_tell(tmp_path: Path) -> None:
    """Hardly any sample of a blast is flat, so verify has to compare its loudness with the sound around it."""
    bad = clips.make(tmp_path / "bad.mp4", edit=clips.blast)
    r, _ = core.fix(bad, tmp_path / "out.mp4", [1])
    assert "turned down" in r.repairs[0].note
    rep, _ = core.verify(bad, tmp_path / "out.mp4", [1])
    assert rep.ok, rep
    weak = clips.make(tmp_path / "weak.mp4", edit=lambda f, x: [clips.blast(f, x), x.__setitem__(slice(163200, 177600), x[163200:177600] * 0.6)])
    rep, _ = core.verify(bad, weak, [1])
    assert [c.status for c in rep.checks] == ["fail"]


def test_a_gap_is_not_filled_with_clipped_sound() -> None:
    """The best match for a gap can lie in a clipped passage, so that passage is repaired first."""
    order: list[str] = []

    def note(name: str, real: Callable[..., object]) -> Callable[..., object]:
        return lambda *a: (order.append(name), real(*a))[1]

    from glitchlens import fix as module

    with pytest.MonkeyPatch.context() as m, tempfile.TemporaryDirectory() as d:
        m.setattr(module, "declip", note("declip", module.declip))
        m.setattr(module, "fill_gap", note("fill", module.fill_gap))
        bad = clips.make(Path(d) / "bad.mp4", edit=lambda f, x: [clips.dropout(f, x, at=3.0), clips.clip(f, x, at=3.4)])
        core.fix(bad, Path(d) / "out.mp4", all_ids(bad))
    assert order == ["declip", "fill"]


def test_repaired_frames_are_close_to_the_true_ones(tmp_path: Path) -> None:
    bad = clips.make(tmp_path / "bad.mp4", edit=lambda f, x: [clips.black(f, x), clips.freeze(f, x)])
    core.fix(bad, tmp_path / "out.mp4", all_ids(bad))
    with av.open(tmp_path / "out.mp4") as c:
        got = [f.to_ndarray(format="bgr24") for f in c.decode(video=0)]
    for i in (71, 50, 53, 57):
        wrong = np.abs(got[i].astype(int) - clips.picture(i)).mean()
        still = np.abs(clips.picture(i + 4).astype(int) - clips.picture(i)).mean()
        assert wrong < 0.45 * still, (i, wrong, still)


def test_verify_catches_a_bad_repair(bad: Path, good: Path, tmp_path: Path) -> None:
    def louder(f: list, x: np.ndarray) -> None:
        clips.broken(f, x)
        clips.black(f, x, at=20)
        x[:] = x * 0.5

    other = clips.make(tmp_path / "other.mp4", edit=louder)
    rep, _ = core.verify(bad, other)
    assert not rep.ok
    assert rep.new or rep.problems


def test_verify_same_file_is_not_a_pass(bad: Path) -> None:
    assert not core.verify(bad, bad)[0].ok


def test_verify_notices_lost_length_and_sound(bad: Path, tmp_path: Path) -> None:
    short = clips.make(tmp_path / "short.mp4", seconds=5, sound=False)
    problems = " ".join(core.verify(bad, short)[0].problems)
    assert "length changed" in problems
    assert "sound track is missing" in problems


def test_long_freeze_and_gap_are_refused(tmp_path: Path) -> None:
    def edit(f: list, x: np.ndarray) -> None:
        clips.freeze(f, x, length=30)
        clips.dropout(f, x, at=4.0, length=0.6)

    p = clips.make(tmp_path / "x.mp4", edit=edit)
    r, _ = core.fix(p, tmp_path / "out.mp4", all_ids(p))
    assert r.output is None
    assert not (tmp_path / "out.mp4").exists()
    assert {x.kind for x in r.repairs} == {"freeze", "dropout"}
    assert all("invented" in x.note or "guesswork" in x.note for x in r.repairs)


def test_original_and_existing_files_are_protected(bad: Path, tmp_path: Path) -> None:
    copy = Path(shutil.copy(bad, tmp_path / "a.mp4"))
    with pytest.raises(GlitchLensError, match="original"):
        core.fix(copy, copy, [1], overwrite=True)
    (tmp_path / "b.mp4").write_bytes(b"mine")
    with pytest.raises(GlitchLensError, match="already exists"):
        core.fix(copy, tmp_path / "b.mp4", [1])
    assert (tmp_path / "b.mp4").read_bytes() == b"mine"
    a = core.fix(copy, None, [1])[0].output
    b = core.fix(copy, None, [1])[0].output
    assert a and b and a.name == "a.fixed.mp4" and b.name == "a.fixed2.mp4"


def test_bad_output_names(bad: Path, tmp_path: Path) -> None:
    for name, words in ((tmp_path / "x.txt", "must end in"), (tmp_path / "no" / "x.mp4", "folder does not exist"), ("//host/share/x.mp4", "local path")):
        with pytest.raises(GlitchLensError, match=words):
            core.fix(bad, name, [1])


def test_full_disk(bad: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    usage = shutil.disk_usage(tmp_path)
    monkeypatch.setattr("glitchlens.fix.shutil.disk_usage", lambda p: usage._replace(free=1000))
    with pytest.raises(GlitchLensError, match="disk space"):
        core.fix(bad, tmp_path / "x.mp4", [1])
    assert list(tmp_path.iterdir()) == []


def test_disk_fills_up_while_writing(bad: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def full(*a: object, **k: object) -> None:
        raise OSError(28, "No space left on device")

    monkeypatch.setattr("glitchlens.fix._copy_streams", full)
    with pytest.raises(GlitchLensError, match="disk is full"):
        core.fix(bad, tmp_path / "x.mp4", [1])
    assert list(tmp_path.iterdir()) == []


def test_cancelled_run_leaves_nothing_behind(bad: Path, tmp_path: Path) -> None:
    def stop() -> bool:
        raise KeyboardInterrupt

    with pytest.raises(KeyboardInterrupt):
        core.fix(bad, tmp_path / "x.mp4", all_ids(bad), stop=stop)
    assert list(tmp_path.iterdir()) == []


def test_sound_only_repair_copies_the_picture_unchanged(tmp_path: Path) -> None:
    p = clips.make(tmp_path / "x.mp4", edit=clips.dropout)
    core.fix(p, tmp_path / "out.mp4", all_ids(p))

    def packets(q: Path) -> list[bytes]:
        with av.open(q) as c:
            return [bytes(k) for k in c.demux(video=0) if k.size]

    assert packets(p) == packets(tmp_path / "out.mp4")


def test_picture_only_repair_copies_the_sound_unchanged(tmp_path: Path) -> None:
    p = clips.make(tmp_path / "x.mp4", edit=clips.black)
    core.fix(p, tmp_path / "out.mp4", all_ids(p))

    def packets(q: Path) -> list[bytes]:
        with av.open(q) as c:
            return [bytes(k) for k in c.demux(audio=0) if k.size]

    assert packets(p) == packets(tmp_path / "out.mp4")
