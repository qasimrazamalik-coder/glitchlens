"""Requirement: faults of a desktop window are found, and only harmless steps ever reach SeaDive."""

from __future__ import annotations

import json
import subprocess
import sys
import time
from collections.abc import Iterator
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from glitchlens import app, core
from glitchlens.detect import Candidate
from glitchlens.errors import GlitchLensError
from glitchlens.findings import Check

windows = pytest.mark.skipif(sys.platform != "win32", reason="desktop apps are checked on Windows only")
TITLE = "GlitchLens test window"
WINDOW = """
Add-Type -AssemblyName System.Windows.Forms
$f = New-Object Windows.Forms.Form; $f.Text = '%s'; $f.Width = 640; $f.Height = 420; $f.BackColor = 'LightSteelBlue'
function Put($x, $y, $text, $name) { $b = New-Object Windows.Forms.Button; $b.Left = $x; $b.Top = $y; $b.Width = 120; $b.Height = 40
  $b.Text = $text; $b.Name = $name; $f.Controls.Add($b) }
Put 20 20 'Settings' 'a'; Put 20 100 '' 'nameless'; Put 300 100 'Left one' 'l'; Put 350 110 'Right one' 'r'; Put 460 200 'Upper one' 'u'; Put 490 228 'Lower one' 'd'
$e = New-Object Windows.Forms.TextBox; $e.Multiline = $true; $e.ScrollBars = 'Vertical'; $e.AccessibleName = 'Log'; $e.Left = 20; $e.Top = 280; $e.Width = 200; $e.Height = 60
$e.Text = "Start`r`nTraceback (most recent call last):`r`n  File"; $f.Controls.Add($e)
$p = New-Object Windows.Forms.Panel; $p.AutoScroll = $true; $p.Left = 260; $p.Top = 280; $p.Width = 200; $p.Height = 60; $f.Controls.Add($p)
1..12 | ForEach-Object { $c = New-Object Windows.Forms.CheckBox; $c.Text = "Plant $_"; $c.Top = 30 * $_; $p.Controls.Add($c) }
$t = New-Object Windows.Forms.Label; $t.Left = 20; $t.Top = 200; $t.Width = 400; $t.Text = 'Unhandled exception in module'; $f.Controls.Add($t)
$n = New-Object Windows.Forms.Label; $n.Left = 20; $n.Top = 230; $n.Width = 400; $n.Text = 'System.NullReferenceException: no object'; $f.Controls.Add($n)
[Windows.Forms.Application]::Run($f)
"""
FAKE = """
import json, os, pathlib, sys
log = pathlib.Path(sys.argv[1]); args = sys.argv[2:]
with log.open('a') as f: f.write(json.dumps([os.environ['SEADIVE_MODE'], os.environ['SEADIVE_AUTONOMY'], *args]) + '\\n')
if args[0] == 'observe': print(json.dumps({'elements': [{'id': 7, 'name': 'Settings', 'enabled': True}, {'id': 6, 'name': 'Settings', 'elsewhere': 1}, {'id': 8, 'name': 'Twin'}, {'id': 9, 'name': 'Twin'}]}))
"""


@pytest.fixture(scope="module")
def window(tmp_path_factory: pytest.TempPathFactory) -> Iterator[str]:
    script = tmp_path_factory.mktemp("w") / "w.ps1"
    script.write_text(WINDOW % TITLE)
    p = subprocess.Popen(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(script)])
    try:
        for _ in range(100):
            if any(t == TITLE for _, t in app._open_windows()):
                break
            time.sleep(0.2)
        else:
            pytest.skip("this machine cannot show a window")
        time.sleep(1)
        yield TITLE
    finally:
        p.kill()


@pytest.fixture
def seadive(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    fake, log = tmp_path / "fake.py", tmp_path / "calls.txt"
    fake.write_text(FAKE)
    log.touch()
    monkeypatch.setattr(app, "_seadive", lambda: [sys.executable, str(fake), str(log)])
    monkeypatch.setattr(app, "_in_front", lambda _: True)
    monkeypatch.setattr(app, "_inside", lambda _, e: "elsewhere" not in e)
    return log


@windows
def test_faults_of_a_window(window: str, tmp_path: Path) -> None:
    c = app.check_app(window, seconds=3, keep=tmp_path / "keep")
    found = {f.kind for f in c.findings}
    assert {"no name", "error text", "overlapping controls"} <= found, c
    assert not {"flash", "black flash", "flicker"} & found, c.findings
    assert sum(f.kind == "overlapping controls" for f in c.findings) == 2, c.findings  # one of them only by a part
    assert {f.target for f in c.findings if f.kind == "error text"} >= {"Traceback (most recent call last):", "System.NullReferenceException: no object"}, c.findings
    assert "outside the window" not in found, c.findings  # what is scrolled out of a list
    assert sum(f.kind == "no name" for f in c.findings) == 1, c.findings
    assert (tmp_path / "keep" / "app.mp4").stat().st_size > 1000


@windows
def test_steps_are_only_practised_unless_asked(window: str, seadive: Path) -> None:
    c = app.check_app(window, seconds=2, steps=["click Settings", "scroll down"])
    calls = [json.loads(x) for x in seadive.read_text().splitlines()]
    assert ["dry-run", "balanced", "act", "click #7"] in calls
    assert ["dry-run", "balanced", "act", "scroll down 3"] in calls
    assert any("nothing was pressed" in n for n in c.notes)
    app.check_app(window, seconds=2, steps=["click Settings"], drive=True)
    assert json.loads(seadive.read_text().splitlines()[-1])[:2] == ["drive", "balanced"]


@windows
def test_a_name_that_fits_two_controls_is_not_pressed(window: str, seadive: Path) -> None:
    c = app.check_app(window, seconds=2, steps=["click Twin"], drive=True)
    assert any("2 controls have this name" in n for n in c.notes)
    assert '"act"' not in seadive.read_text()


@windows
def test_an_unknown_window_lists_the_open_ones(window: str) -> None:
    with pytest.raises(GlitchLensError, match="No open window"):
        app.check_app("no such window 4711")


@pytest.mark.parametrize("step", ["click Pay now", "click Delete", "click Yes", "click OK", "click Sign in", 'click a" enter', "press enter", "press alt+y", "press space",
                                  'type "hello"', "run calc", "scroll down 99", "open x&calc", "click", "", "set_mode drive", "wait 999",
                                  "click Open file", "click Apply", "click Empty Recycle Bin", "click Close account", "click D\u0435tails", "press f5"])  # fmt: skip
def test_steps_that_are_refused(step: str) -> None:
    with pytest.raises(GlitchLensError, match="not allowed"):
        app.parse([step])


@windows
def test_a_cancelled_check_presses_nothing_more(window: str, seadive: Path) -> None:
    from glitchlens.errors import stopped

    start = time.monotonic()
    token = stopped.set(lambda: time.monotonic() - start > 4)
    try:
        with pytest.raises(KeyboardInterrupt):
            app.check_app(window, seconds=20, steps=["click Settings"] * 20, drive=True)
    finally:
        stopped.reset(token)
    before = seadive.read_text()
    time.sleep(2)
    assert seadive.read_text() == before


@windows
def test_sound_is_recorded_in_every_check() -> None:
    problems = []
    for _ in range(3):
        ear = app._Ear()
        ear.start()
        time.sleep(0.5)
        ear.done.set()
        ear.join(3)
        problems.append(ear.problem)
    if problems[0]:
        pytest.skip("this machine has no sound output")
    assert problems == ["", "", ""]


def test_seadive_is_not_taken_from_the_current_folder(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ("seadive", "seadive.exe"):
        (tmp_path / name).write_text("x")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("PATH", f".{app.os.pathsep}{tmp_path}")
    with pytest.raises(GlitchLensError, match="need SeaDive"):
        app._seadive()


@pytest.mark.parametrize("jump", [60.0, -60.0])
def test_a_window_that_loses_the_focus_does_not_flash(monkeypatch: pytest.MonkeyPatch, jump: float) -> None:
    seen = [Candidate("glitch", 2.0, 2.07, 30, 31, p=0.95, verdict="mistake"), Candidate("glitch", 5.0, 5.1, 75, 76, {"jump": jump}, p=0.0, verdict="style")]
    signals = SimpleNamespace(n=90, duration=6.0, peak=np.ones(3))
    monkeypatch.setattr(core, "scan", lambda _: SimpleNamespace(candidates=seen, signals=signals))
    c = Check("w")
    app._judge(Path("x"), "w", c, False, [2.1])
    assert [(f.kind, f.verdict) for f in c.findings] == [("flash", "unsure")], c.findings  # Windows recoloured the title bar at 2 s
    c = Check("w")
    app._judge(Path("x"), "w", c, False, [])
    assert [f.verdict for f in c.findings] == ["mistake", "unsure"], c.findings


@windows
@pytest.mark.parametrize(("busy", "kind"), [(9, "mistake"), (0, None)])
def test_a_window_that_hangs_is_noticed_and_does_not_hold_the_check(tmp_path: Path, busy: int, kind: str | None) -> None:
    script = tmp_path / "hang.py"
    script.write_text(f"import time, tkinter\nr = tkinter.Tk(); r.title('GlitchLens hang {busy}'); r.geometry('300x200')\nr.after(2500, lambda: time.sleep({busy}))\nr.mainloop()")
    with subprocess.Popen([sys.executable, str(script)]) as p:
        try:
            for _ in range(100):
                if any(t == f"GlitchLens hang {busy}" for _, t in app._open_windows()):
                    break
                time.sleep(0.1)
            else:
                pytest.skip("this machine cannot show a window")
            began = time.monotonic()
            c = app.check_app(f"GlitchLens hang {busy}", seconds=9)
            assert time.monotonic() - began < 30
        finally:
            p.kill()
    assert [f.verdict for f in c.findings if f.kind == "not answering"] == ([kind] if kind else []), c


def test_words_that_mean_an_error() -> None:
    assert app.SLIP.search("Hello [object Object]")
    assert app.SLIP.search("Total: NaN")
    assert not app.SLIP.search("Nan Goldin")
    assert app.TRACE.search("TypeError: x is not a function")
    assert not app.TRACE.search("The Terror: a novel")


def test_other_systems_get_a_clear_answer(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(app.sys, "platform", "linux")
    with pytest.raises(GlitchLensError, match="Windows only"):
        app.check_app("x")
