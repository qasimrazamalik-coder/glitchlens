"""Requirement: each of the six mistake types is found at the right place, and clean video raises nothing."""

from __future__ import annotations

from collections.abc import Callable
from functools import partial
from pathlib import Path

import clips
import pytest

from glitchlens import core


@pytest.mark.parametrize(
    ("edit", "kind", "start", "end"),
    [
        (clips.black, "black", 71 / 30, 72 / 30),
        (clips.foreign, "glitch", 97 / 30, 98 / 30),
        (clips.freeze, "freeze", 50 / 30, 58 / 30),
        (clips.flicker, "flicker", 118 / 30, 148 / 30),
        (clips.dropout, "dropout", 1.13, 1.25),
        (clips.clip, "clip", 5.02, 5.27),
        (clips.blast, "clip", 3.4, 3.7),
    ],
)
def test_each_type_is_found_alone(tmp_path: Path, edit: Callable, kind: str, start: float, end: float) -> None:
    found = core.scan(clips.make(tmp_path / "x.mp4", edit=edit)).candidates
    hits = [c for c in found if c.kind == kind and c.start < end and c.end > start]
    assert len(hits) == 1, found
    assert abs(hits[0].start - start) < 0.11
    assert abs(hits[0].end - end) < 0.11
    assert hits[0].verdict != "style"
    assert len(found) == 1, found


def test_clean_video_has_no_mistakes(good: Path) -> None:
    assert core.scan(good).candidates == []


def test_a_loud_sound_that_dies_away_is_not_a_blast(tmp_path: Path) -> None:
    """A drum or an explosion starts hard but fades; a wrong gain also stops hard."""
    assert core.scan(clips.make(tmp_path / "x.mp4", edit=partial(clips.blast, fade=0.6))).candidates == []


def test_every_type_in_one_video(bad: Path) -> None:
    kinds = {c.kind for c in core.scan(bad).candidates}
    assert kinds == {"black", "glitch", "freeze", "flicker", "dropout", "clip"}


def test_fast_movement_is_not_a_cut(tmp_path: Path) -> None:
    """The seed prototype counted a fast object as a cut."""
    import numpy as np

    def dash(f: list, x: object) -> None:
        for k in range(5):
            f[80 + k] = f[80 + k].copy()
            f[80 + k][40:140, 60 * k : 60 * k + 70] = np.array([240, 240, 240])

    assert core.scan(clips.make(tmp_path / "x.mp4", edit=dash)).rhythm.cuts == []


def test_a_real_cut_is_a_cut_and_not_a_mistake(tmp_path: Path) -> None:
    def cut(f: list, x: object) -> None:
        for i in range(90, len(f)):
            f[i] = clips.picture(i, seed=7)

    s = core.scan(clips.make(tmp_path / "x.mp4", edit=cut))
    assert s.rhythm.cuts == [90]
    assert [c for c in s.candidates if c.verdict == "mistake"] == []
