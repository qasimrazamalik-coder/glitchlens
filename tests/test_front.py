"""Requirement: command line and MCP answers are complete as text and stay within their token budget."""

from __future__ import annotations

import asyncio
import json
import math
import os
import subprocess
import sys
from pathlib import Path

import clips
import cv2
import numpy as np
import pytest

from glitchlens import cli, core, look, report


def tokens(text: str) -> int:
    """A cautious estimate: English text averages about 4 characters a token, numbers fewer."""
    return math.ceil(len(text) / 3)


def test_scan_answer_stays_small_with_many_problems(tmp_path: Path) -> None:
    def many(f: list, x: np.ndarray) -> None:
        r = np.random.default_rng(3)
        for i in np.cumsum(r.integers(14, 34, 34)):  # irregular, so it is not one long strobe
            f[i] = np.zeros_like(f[i])
        for k in range(1, 28):
            clips.dropout(f, x, at=k + 0.1, length=0.08)

    s = core.scan(clips.make(tmp_path / "x.mp4", seconds=30, edit=many))
    assert len(s.candidates) > 45
    for c in s.candidates[::2]:
        c.verdict, c.reasons = "unsure", ["a fairly long reason that takes up space in the answer"] * 2
    text = report.scan_text(s)
    assert tokens(text) < 700
    assert len(text) / 4 < 600
    assert "more" in text
    assert len(report.scan_text(s, everything=True)) > len(text)


@pytest.mark.parametrize("budget", [400, 1200, 3000])
def test_look_respects_the_budget(bad: Path, budget: int) -> None:
    ids = list(range(1, len(core.scan(bad).candidates) + 1))
    text, image = core.look(bad, ids, budget)
    assert image is not None
    h, w = image.shape[:2]
    assert look.tokens(w, h) <= budget * 1.05
    assert "#1" in text


def test_look_shows_before_during_and_after(bad: Path) -> None:
    """Widescreen pictures must still fit three to a strip, with the damaged frame in the middle."""
    s = core.scan(bad)
    n = next(i for i, c in enumerate(s.candidates, 1) if c.kind == "black")
    _, image = core.look(bad, [n])
    assert image is not None
    third = image.shape[1] // 3
    light = [float(image[60:140, k * third + 40 : (k + 1) * third - 40].mean()) for k in range(3)]
    assert light[1] < 10 < min(light[0], light[2])


def test_look_text_is_enough_without_the_picture(bad: Path) -> None:
    text, _ = core.look(bad, [1, 2, 3, 4, 5, 6], 4000)
    for word in ("brightness before", "loudness before", "picture change entering", "flat-topped"):
        assert word in text


def test_cli_round_trip(bad: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    out = tmp_path / "out.mp4"
    assert cli.main(["scan", str(bad)]) == 0
    assert "bad.mp4: 0:06.00 long" in capsys.readouterr().out
    assert cli.main(["scan", str(bad), "--json"]) == 0
    found = json.loads(capsys.readouterr().out)["found"]
    ids = ",".join(str(x["id"]) for x in found)
    assert cli.main(["look", str(bad), "--ids", ids, "--picture", str(tmp_path / "l.png")]) == 0
    assert cv2.imread(str(tmp_path / "l.png")) is not None
    assert cli.main(["fix", str(bad), "-o", str(out), "--ids", ids]) == 0
    assert cli.main(["verify", str(bad), str(out), "--ids", ids, "--picture", str(tmp_path / "v.jpg")]) == 0
    text = capsys.readouterr().out
    assert "PASS" in text
    assert (tmp_path / "v.jpg").exists()
    assert cli.main(["verify", str(bad), str(bad)]) == 1


def test_cli_errors_are_one_line(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert cli.main(["scan", str(tmp_path / "no.mp4")]) == 2
    err = capsys.readouterr().err
    assert err.startswith("glitchlens: File not found")
    assert err.count("\n") == 1


def test_mcp_over_stdio(bad: Path, tmp_path: Path) -> None:
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client

    async def talk() -> None:
        env = dict(os.environ)
        params = StdioServerParameters(command=sys.executable, args=["-m", "glitchlens", "mcp"], env=env)
        async with stdio_client(params) as (r, w), ClientSession(r, w) as s:
            await s.initialize()
            tools = (await s.list_tools()).tools
            assert {t.name for t in tools} == {"scan", "look", "fix", "verify", "check_site", "check_app"}
            assert len(json.dumps([t.model_dump(mode="json", exclude_none=True) for t in tools])) / 4 < 1500
            a = await s.call_tool("scan", {"path": str(bad)})
            assert "bad.mp4" in a.content[0].text
            b = await s.call_tool("look", {"path": str(bad), "ids": [1, 2]})
            assert [c.type for c in b.content] == ["text", "image"]
            out = str(tmp_path / "o.mp4")
            c = await s.call_tool("fix", {"path": str(bad), "output": out, "ids": [1, 2]})
            assert "REPAIRED (2)" in c.content[0].text, c.content[0].text
            d = await s.call_tool("verify", {"original": str(bad), "repaired": out, "ids": [1, 2]})
            assert d.content[0].text.startswith("PASS"), d.content[0].text
            e = await s.call_tool("scan", {"path": "https://example.com/x.mp4"})
            assert "local file" in e.content[0].text

    asyncio.run(talk())


def test_no_heavy_import_before_the_first_tool_call() -> None:
    code = "import sys, glitchlens.server; print([m for m in ('cv2', 'av') if m in sys.modules])"
    r = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True)
    assert r.stdout.strip() == "[]"
