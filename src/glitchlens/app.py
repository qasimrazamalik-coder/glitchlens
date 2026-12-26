"""Check one window of a Windows program: its controls, and a recording of its picture and of the computer's sound.

Looking is done here. Pressing is done by SeaDive (https://github.com/qasimrazamalik-coder/seadive), if it is installed, because
it asks the person before risky actions. Only the picture of the chosen window is read, also when another window covers it.
"""

from __future__ import annotations

import contextlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unicodedata
from collections.abc import Callable
from fractions import Fraction
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import numpy as np

from .errors import GlitchLensError, check_stop
from .findings import Check, Finding
from .report import clean
from .site import free, keep_folder, sudden

RATE = 48000
FPS = 15
SILENT = 5.0  # seconds after which Windows itself calls a window hung
CONTROLS = 1500  # of one window
ACTING = ("ButtonControl", "CheckBoxControl", "ComboBoxControl", "EditControl", "HyperlinkControl", "MenuItemControl", "RadioButtonControl", "SliderControl", "TabItemControl")
ALARM = re.compile(r"\b(unhandled|exception|fatal error|has stopped|not responding|access violation|stack trace|undefined is not)\b", re.I)
# the text of a field can be anything, so only what no person writes there
TRACE = re.compile(r"Traceback \(most recent call last\)|unhandled exception|(?-i:\b[A-Z][\w.]*(?:Exception|Error): )|^\s+at [\w.$<>]+\(", re.I | re.M)
SLIP = re.compile(r"\[object Object\]|(?<!\w)NaN(?!\w)")
# SeaDive asks about risky names itself. These are never sent to it at all.
NEVER = re.compile(
    r"pay|buy|confirm|continue|checkout|upload|share|call|reply|import|restore|overwrite|discard|clear|purchase|order|send|submit|post|publish|delete|remove"
    r"|\bsave|\brun\b|apply|proceed|\bnext\b|finish|execute|\bopen|empty|shut ?down|restart|trash|wipe|donate|subscribe|deploy|trust|enable|disable|unlock|withdraw|turn o|update"
    r"|upgrade|download|start|stop|launch|\bkill|end task|move|rename|close|exit|quit|don.?t|\bno\b"
    r"|erase|format|reset|sign|log ?out|install|transfer|allow|approve|accept|agree|\byes\b|\bok\b",
    re.I,
)
KEYS = {"tab", "escape", "esc", "up", "down", "left", "right", "pageup", "pagedown", "home", "end", "f1"}
STEPS = 20


def _windows_only() -> Any:
    if sys.platform != "win32":
        raise GlitchLensError("Checking desktop apps works on Windows only for now.")
    try:
        import uiautomation
    except ImportError:
        raise GlitchLensError('Checking apps needs extra packages: pip install "glitchlens[apps]"') from None
    return uiautomation


def _open_windows() -> list[tuple[int, str]]:
    import ctypes
    from ctypes import wintypes

    user = ctypes.WinDLL("user32")
    out: list[tuple[int, str]] = []

    def each(h: int, _: int) -> bool:
        title = ctypes.create_unicode_buffer(300)
        if user.IsWindowVisible(h) and not user.IsIconic(h) and user.GetWindowTextW(h, title, 300):
            r = wintypes.RECT()
            user.GetWindowRect(h, ctypes.byref(r))
            if r.right - r.left > 60 and r.bottom - r.top > 40:
                out.append((h, title.value))
        return True

    user.EnumWindows(ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)(each), 0)
    return out


def _find(window: str) -> tuple[int, str]:
    every = _open_windows()
    exact = [w for w in every if w[1] == window]
    hits = exact or [w for w in every if window.strip() and window.lower() in w[1].lower()]
    if len(hits) != 1:
        problem = "Several windows match" if hits else "No open window has this name"
        raise GlitchLensError(f"{problem}. Choose one: " + "; ".join(f"'{t[:50]}'" for _, t in (hits or every)[:8]))
    return hits[0]


class _Camera:
    """Copies the picture of one window, wherever it is on the screen."""

    def __init__(self, hwnd: int) -> None:
        import ctypes
        from ctypes import wintypes

        self.ct, self.wt, self.hwnd = ctypes, wintypes, hwnd
        self.user, self.gdi = ctypes.WinDLL("user32"), ctypes.WinDLL("gdi32")
        h, i, p = wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p
        table: tuple[tuple[Any, list[Any], Any], ...] = (
            (self.user.GetWindowDC, [h], h), (self.user.ReleaseDC, [h, h], i), (self.user.PrintWindow, [h, h, wintypes.UINT], i),
            (self.user.GetWindowRect, [h, p], i), (self.gdi.CreateCompatibleDC, [h], h), (self.gdi.CreateCompatibleBitmap, [h, i, i], h),
            (self.gdi.SelectObject, [h, h], h), (self.gdi.DeleteObject, [h], i), (self.gdi.DeleteDC, [h], i),
            (self.gdi.GetDIBits, [h, h, wintypes.UINT, wintypes.UINT, p, p, wintypes.UINT], i),
        )  # fmt: skip
        for f, args, res in table:
            f.argtypes, f.restype = args, res

    def size(self) -> tuple[int, int]:
        r = self.wt.RECT()
        self.user.GetWindowRect(self.hwnd, self.ct.byref(r))
        return r.right - r.left, r.bottom - r.top

    def shot(self) -> np.ndarray | None:
        w, h = self.size()
        if w < 16 or h < 16 or not self.user.IsWindow(self.hwnd):
            return None
        dc = self.user.GetWindowDC(self.hwnd)
        mem = self.gdi.CreateCompatibleDC(dc)
        bmp = self.gdi.CreateCompatibleBitmap(dc, w, h)
        old = self.gdi.SelectObject(mem, bmp)
        try:
            ok = self.user.PrintWindow(self.hwnd, mem, 2)  # 2: also what the graphics card draws
            head = np.zeros(11, np.int32)  # BITMAPINFO with room for one colour
            head[:4] = 40, w, -h, 1 | 32 << 16
            x = np.empty((h, w, 4), np.uint8)
            self.gdi.SelectObject(mem, old)
            lines = self.gdi.GetDIBits(mem, bmp, 0, h, x.ctypes.data, head.ctypes.data, 0)
        finally:
            self.gdi.SelectObject(mem, old)
            self.gdi.DeleteObject(bmp)
            self.gdi.DeleteDC(mem)
            self.user.ReleaseDC(self.hwnd, dc)
        return x[..., :3].copy() if ok and lines == h else None


class _Pulse(threading.Thread):
    """Asks the window again and again whether it is alive, and keeps the longest silence."""

    def __init__(self, hwnd: int) -> None:
        super().__init__(daemon=True)
        self.hwnd, self.longest, self.done = hwnd, 0.0, threading.Event()

    def answers(self) -> bool:
        import ctypes
        from ctypes import wintypes

        ask = ctypes.WinDLL("user32").SendMessageTimeoutW
        ask.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM, wintypes.UINT, wintypes.UINT, ctypes.c_void_p]
        return bool(ask(self.hwnd, 0, 0, 0, 2, 300, ctypes.byref(ctypes.c_size_t())))  # an empty message; 2: do not wait for a hung window

    def run(self) -> None:
        import ctypes

        last = time.monotonic()
        while not self.done.wait(0.1):
            if self.answers() or not ctypes.WinDLL("user32").IsWindow(self.hwnd):
                last = time.monotonic()
            self.longest = max(self.longest, time.monotonic() - last)


class _Ear(threading.Thread):
    """Records what the computer plays."""

    def __init__(self) -> None:
        super().__init__(daemon=True)
        self.blocks: list[np.ndarray] = []
        self.done, self.ready, self.problem = threading.Event(), threading.Event(), ""

    def run(self) -> None:
        import ctypes

        com = -1
        try:
            import soundcard

            com = ctypes.WinDLL("ole32").CoInitializeEx(None, 0)  # soundcard does this only for the thread that imports it first

            mic = soundcard.get_microphone(str(soundcard.default_speaker().id), include_loopback=True)
            with mic.recorder(samplerate=RATE, channels=2, blocksize=2048) as r:
                self.ready.set()
                while not self.done.is_set():
                    self.blocks.append(r.record(numframes=RATE // 20).astype(np.float32))
        except Exception as e:  # no sound card, or a driver that refuses
            self.problem = type(e).__name__
        finally:
            self.ready.set()
            if com >= 0:
                ctypes.WinDLL("ole32").CoUninitialize()


def record(hwnd: int, seconds: float, out: Path, during: Callable[[threading.Event], None] | None = None, turned: list[float] | None = None) -> str:
    """Write picture and sound of the next seconds to a video. Returns the reason when there is no sound. `turned` gets the times when it came to the front or left it."""
    import av

    cam, ear, pulse = _Camera(hwnd), _Ear(), _Pulse(hwnd)
    first = cam.shot() if pulse.answers() else None
    if first is None:
        raise GlitchLensError("The window could not be read. It may be minimised, closed, busy, or run as administrator.")
    h, w = (n // 2 * 2 for n in first.shape[:2])
    ear.start()
    ear.ready.wait(5)
    enough = threading.Event()
    actor = threading.Thread(target=during, args=(enough,), daemon=True) if during else None
    with av.open(out, "w") as c:
        v = c.add_stream("libx264", rate=FPS, options={"preset": "ultrafast", "crf": "16"})
        v.codec_context.width, v.codec_context.height, v.codec_context.pix_fmt = w, h, "yuv420p"
        v.codec_context.time_base = Fraction(1, 1000)
        a = c.add_stream("aac", rate=RATE, layout="stereo") if not ear.problem else None
        start, last, k = time.perf_counter(), -1, 0
        front = cam.user.GetForegroundWindow() == hwnd
        if actor:
            actor.start()
        try:
            while (t := time.perf_counter() - start) < seconds or (actor and actor.is_alive() and t < seconds + 120):
                check_stop()
                if not pulse.answers():  # copying the picture of a window that hangs would wait as long as it does
                    time.sleep(0.1)
                    continue
                x = cam.shot()
                if x is None:
                    break
                if front != (front := cam.user.GetForegroundWindow() == hwnd) and turned is not None:
                    turned.append(t)
                if x.shape[:2] != (h, w) and (x.shape[0] < h or x.shape[1] < w):  # the window became smaller
                    x = np.pad(x, ((0, max(0, h - x.shape[0])), (0, max(0, w - x.shape[1])), (0, 0)))
                f = av.VideoFrame.from_ndarray(np.ascontiguousarray(x[:h, :w]), format="bgr24")
                last = max(last + 1, round(t * 1000))
                f.pts, f.time_base = last, Fraction(1, 1000)
                c.mux(v.encode(f))
                k += 1
                time.sleep(max(0.0, start + k / FPS - time.perf_counter()))
        finally:
            enough.set()  # nothing is pressed after the recording, however it ended
            ear.done.set()
            if actor and actor.ident:
                actor.join(5)
            ear.join(3)
        if last < 0:  # it hung from the start
            f = av.VideoFrame.from_ndarray(np.ascontiguousarray(first[:h, :w]), format="bgr24")
            f.pts, f.time_base, last = 0, Fraction(1, 1000), 0
            c.mux(v.encode(f))
        c.mux(v.encode(None))
        if a is not None and ear.blocks:
            x = np.concatenate(ear.blocks)[: round((last + 1000 / FPS) / 1000 * RATE)]
            for i in range(0, len(x), 1024):
                q = av.AudioFrame.from_ndarray(np.ascontiguousarray(x[i : i + 1024].T), format="fltp", layout="stereo")
                q.sample_rate, q.pts, q.time_base = RATE, i, Fraction(1, RATE)
                c.mux(a.encode(q))
            c.mux(a.encode(None))
    return ear.problem


def _controls(auto: Any, hwnd: int, where: str, check: Check) -> None:
    top = auto.ControlFromHandle(hwnd)
    if top is None:
        check.notes.append("This window does not describe its controls, so only its picture and sound were checked.")
        return
    frame = top.BoundingRectangle
    # each control with what its parents leave visible of it, and with its parents
    todo: list[tuple[Any, tuple[int, int, int, int] | None, tuple[int, ...]]] = [(top, None, ())]
    seen, acting, stop = 0, [], time.monotonic() + 15
    while todo and seen < CONTROLS and time.monotonic() < stop:
        check_stop()
        c, room, above = todo.pop()
        with contextlib.suppress(Exception):  # controls can vanish while they are read
            seen += 1
            kind, name, r = c.ControlTypeName, (c.Name or "").strip(), c.BoundingRectangle
            inner = room
            if c is not top and r.width() > 2 and r.height() > 2:
                inner = (r.left, r.top, r.right, r.bottom) if room is None else (max(r.left, room[0]), max(r.top, room[1]), min(r.right, room[2]), min(r.bottom, room[3]))
            todo += [(x, inner, (*above, seen)) for x in c.GetChildren()]
            if kind in ("EditControl", "DocumentControl") and not c.IsPassword and (hit := TRACE.search(value := _value(c))):
                line = value[value.rfind("\n", 0, hit.start() + 1) + 1 :].strip().splitlines()[0]
                check.findings.append(Finding("error text", "unsure", where, f'a text field shows "{line[:120]}"', line[:60]))
            if kind in ("TextControl", "WindowControl", "PaneControl") and c is not top and (ALARM.search(name) or SLIP.search(name) or TRACE.search(name)):
                check.findings.append(Finding("error text", "unsure", where, f'the window shows "{name[:120]}"', name[:60]))
            if kind not in ACTING or c.IsOffscreen or r.width() < 3 or r.height() < 3:
                continue
            what = kind.removesuffix("Control").lower()
            if room is not None and (min(r.right, room[2]) - max(r.left, room[0]) < 3 or min(r.bottom, room[3]) - max(r.top, room[1]) < 3):
                continue  # scrolled out of a list, for example
            at = f"{r.left - frame.left},{r.top - frame.top}"
            acting.append((name, r, seen, above))
            if not name:
                check.findings.append(
                    Finding("no name", "mistake", where, f"the {what} at {at} has no name, so a screen reader cannot announce it", c.AutomationId or f"{what} {at}")
                )
            q = r if room is None else SimpleNamespace(left=max(r.left, room[0]), top=max(r.top, room[1]), right=min(r.right, room[2]), bottom=min(r.bottom, room[3]))
            if q.right > frame.right + 2 or q.bottom > frame.bottom + 2 or q.left < frame.left - 2 or q.top < frame.top - 2:
                check.findings.append(Finding("outside the window", "unsure", where, f"the {what} '{name[:50]}' reaches outside the window", c.AutomationId or name[:60]))
    for i, (n, p, me, mine) in enumerate(acting[:300]):
        for m, q, other, its in acting[i + 1 : 300]:
            if me in its or other in mine:
                continue  # the scroll bar of a field
            w, h = min(p.right, q.right) - max(p.left, q.left), min(p.bottom, q.bottom) - max(p.top, q.top)
            inside = any(a.left >= b.left - 1 and a.right <= b.right + 1 and a.top >= b.top - 1 and a.bottom <= b.bottom + 1 for a, b in ((p, q), (q, p)))
            deep = w > 0.2 * min(p.width(), q.width()) and h > 0.2 * min(p.height(), q.height())  # neighbours may share an edge
            if w > 4 and h > 4 and not inside and deep:
                check.findings.append(Finding("overlapping controls", "unsure", where, f"'{n[:40]}' and '{m[:40]}' overlap", f"{n[:30]}|{m[:30]}"))
    if not acting:
        check.notes.append("The window names no buttons or fields to Windows. That is a fault for screen readers, unless the window has none (a game or a video, for example).")
    if todo:
        check.notes.append(f"Only the first {seen} controls were read.")


def _value(c: Any) -> str:
    with contextlib.suppress(Exception):  # not every field gives its text
        return str(c.GetValuePattern().Value)[:20_000]
    return ""


def _hung(hwnd: int) -> bool:
    import ctypes

    return bool(ctypes.WinDLL("user32").IsHungAppWindow(hwnd))


def _seadive() -> list[str]:
    name, here = "seadive.exe" if sys.platform == "win32" else "seadive", Path.cwd().resolve()
    places = [Path(p) for p in os.environ.get("PATH", "").split(os.pathsep) if p]  # shutil.which would also try the current folder
    found = next((str(p / name) for p in places if p.is_absolute() and p.resolve() != here and (p / name).is_file()), "")
    if not found:
        raise GlitchLensError("Steps need SeaDive, which does the pressing: https://github.com/qasimrazamalik-coder/seadive. Without steps, the window is only watched.")
    return [found]


def parse(steps: list[str]) -> list[tuple[str, str]]:
    """Only steps that cannot send, buy, delete, confirm or type anything."""
    out = []
    for s in steps[:STEPS]:
        verb, _, rest = s.strip().partition(" ")
        rest = unicodedata.normalize("NFKC", rest).strip()
        scripts = {unicodedata.name(c, "?").split()[0] for c in rest if c.isalpha()}  # a foreign letter can hide a word from the list
        if verb == "click" and rest and rest.isprintable() and '"' not in rest and not NEVER.search(rest) and not ("LATIN" in scripts and len(scripts) > 1):
            out.append(("click", rest))
        elif verb == "scroll" and re.fullmatch(r"(up|down)( [1-9])?", rest):
            out.append(("scroll", rest if " " in rest else rest + " 3"))
        elif verb == "press" and rest.lower() in KEYS:
            out.append(("press", rest.lower()))
        elif verb == "wait" and re.fullmatch(r"[1-5]", rest):
            out.append(("wait", rest))
        else:
            raise GlitchLensError(f"The step '{s[:60]}' is not allowed. Allowed: click NAME, scroll up|down 1-9, press {'|'.join(sorted(KEYS))}, wait 1-5. "
                                  "Names that sound like they change, send, confirm or start something are never pressed.")  # fmt: skip
    if len(steps) > STEPS:
        raise GlitchLensError(f"At most {STEPS} steps at once.")
    return out


def _act(steps: list[tuple[str, str]], hwnd: int, title: str, drive: bool, log: list[str], stop: threading.Event) -> None:
    """One step at a time, each after a new look, so that a name is never matched with an old screen."""
    tool = _seadive()
    env = os.environ | {"SEADIVE_AUTONOMY": "balanced", "SEADIVE_MODE": "drive" if drive else "dry-run"}

    def call(*args: str) -> subprocess.CompletedProcess[str]:
        if stop.is_set():
            raise InterruptedError
        with subprocess.Popen([*tool, *args], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding="utf-8", errors="replace", env=env) as p:  # noqa: S603
            end = time.monotonic() + 90
            while True:
                try:
                    out, err = p.communicate(timeout=0.2)
                    return subprocess.CompletedProcess(args, p.returncode, out, err)
                except subprocess.TimeoutExpired:
                    if stop.is_set() or time.monotonic() > end:
                        p.kill()
                        if stop.is_set():
                            raise InterruptedError from None
                        raise

    temp = Path(tempfile.mkdtemp(prefix="glitchlens-"))
    try:
        for verb, rest in steps:
            if verb == "wait":
                if stop.wait(int(rest)):
                    return
                continue
            line = f"{verb} {rest}"
            if not _in_front(hwnd):
                call("act", f'focus_window "{clean(title.replace(chr(34), ""), 200)}"')
                if drive and not _in_front(hwnd):
                    log.append(f"{line}: not done, another window is in front")
                    return
            if verb == "click":
                seen = json.loads(call("observe", "--json", "--out", str(temp / "screen.jpg")).stdout)
                hits = [e for e in seen["elements"] if str(e.get("name", "")).strip().lower() == rest.lower() and e.get("enabled", True) and _inside(hwnd, e)]
                if len(hits) != 1:
                    log.append(f"click {rest}: not done, {len(hits)} controls have this name")
                    return
                line = f"click #{int(hits[0]['id'])}"
            r = call("act", line)
            said = " ".join((r.stderr or r.stdout).split())[-200:]
            log.append(f"{verb} {rest}: " + ("done" if r.returncode == 0 and drive else "practice only, nothing was pressed" if r.returncode == 0 else f"stopped ({said})"))
            if r.returncode:
                return
            if stop.wait(0.6):
                return
            if _hung(hwnd):
                log.append(f"after {verb} {rest}: the window stopped answering")
                return
    except InterruptedError:
        log.append("stopped: the check ended before all steps were done")
    except subprocess.TimeoutExpired:
        log.append("stopped: SeaDive did not answer within 90 s. It may be waiting for your yes or no.")
    except (OSError, ValueError, KeyError, TypeError) as e:
        log.append(f"stopped: SeaDive could not be used ({type(e).__name__})")
    finally:
        shutil.rmtree(temp, ignore_errors=True)


def _inside(hwnd: int, e: dict[str, Any]) -> bool:
    """SeaDive lists the whole screen; only controls in the chosen window count."""
    import ctypes
    from ctypes import wintypes

    r = wintypes.RECT()
    ctypes.WinDLL("user32").GetWindowRect(wintypes.HWND(hwnd), ctypes.byref(r))
    x, y = e["x"] + e["w"] / 2, e["y"] + e["h"] / 2
    return bool(r.left <= x < r.right and r.top <= y < r.bottom)


def _in_front(hwnd: int) -> bool:
    import ctypes

    ctypes.WinDLL("user32").GetForegroundWindow.restype = ctypes.c_void_p
    return bool(ctypes.WinDLL("user32").GetForegroundWindow() == hwnd)


def check_app(window: str, seconds: float = 6, steps: list[str] | None = None, drive: bool = False, keep: str | Path | None = None) -> Check:
    """Watch and hear one window, optionally while SeaDive presses things in it, and list what is wrong."""
    todo = parse(steps or [])
    auto = _windows_only()
    if todo:
        _seadive()
    hwnd, title = _find(window)
    where = f"{title[:80]} window"
    check = Check(title)
    log: list[str] = []
    folder = keep_folder(keep)
    temp = Path(tempfile.mkdtemp(prefix="glitchlens-"))
    pulse = _Pulse(hwnd)
    try:
        if _hung(hwnd):
            check.findings.append(Finding("not answering", "mistake", where, "the window does not answer to Windows", "window"))
            return check
        pulse.start()
        with auto.UIAutomationInitializerInThread():
            _controls(auto, hwnd, where, check)
        check.places.append(where)
        video = temp / "app.mp4"
        turned: list[float] = []
        deaf = record(hwnd, max(2.0, min(float(seconds), 60.0)), video, (lambda stop: _act(todo, hwnd, title, drive, log, stop)) if todo else None, turned)
        check.notes += log
        pulse.done.set()
        if any("stopped answering" in x for x in log) or _hung(hwnd) or pulse.longest >= SILENT:
            check.findings.append(Finding("not answering", "mistake", where, f"the window did not answer for {pulse.longest:.0f} s during the check", "window"))
        elif pulse.longest >= 2:
            check.findings.append(Finding("not answering", "unsure", where, f"the window did not answer for {pulse.longest:.1f} s during the check", "window"))
        try:
            _judge(video, where, check, bool(deaf), turned)
        except GlitchLensError as e:
            check.notes.append(f"The recording could not be checked: {e}")
        if folder:
            folder.mkdir(parents=True, exist_ok=True)
            kept = free(folder, "app", ".mp4")
            shutil.copy(video, kept)
            check.notes.append(f"Recording: {kept}")
    finally:
        pulse.done.set()
        shutil.rmtree(temp, ignore_errors=True)
    check.merge()
    return check


def _judge(video: Path, where: str, check: Check, deaf: bool, turned: list[float]) -> None:
    from . import core

    s = core.scan(video)
    check.places += [f"{where} recording"] + ([] if deaf else [f"{where} sound"])
    words = {"black": "black flash", "glitch": "flash", "flicker": "flicker", "dropout": "sound gap", "clip": "distorted sound"}
    for c in s.candidates:
        heard = c.kind in ("dropout", "clip")
        style = c.verdict == "style"
        if c.kind not in words or (style and not sudden(c)):  # a still window is not a freeze
            continue
        if not heard and c.end - c.start < 0.5 and any(c.start - 0.3 <= t <= c.end + 0.3 for t in turned):
            # Windows itself recolours the title bar when a window comes to the front or leaves it
            check.notes.append(f"A short change at {c.start:.1f} s was left out, because the window came to the front or left it then.")
            continue
        what = f"at {c.start:.1f} s of the recording, for {1000 * (c.end - c.start):.0f} ms" + ("" if style else f", P(mistake) {c.p:.2f}")
        # the sound is that of the whole computer, and the recording itself can stumble
        verdict, place = "unsure" if heard or style else c.verdict, f"{where} {'sound' if heard else 'recording'}"
        check.findings.append(Finding(words[c.kind], verdict, place, what + (", in the sound of the whole computer" if heard else ""), words[c.kind]))
    n = s.signals.n / max(0.1, s.signals.duration)
    if deaf:
        check.notes.append("The sound could not be recorded, so only the picture was checked.")
    elif not s.signals.peak.size or float(s.signals.peak.max()) < 0.001:
        check.notes.append("The computer played no sound during the check.")
    check.notes.append(f"The window was recorded at about {n:.0f} pictures a second. Shorter flashes can be missed.")
