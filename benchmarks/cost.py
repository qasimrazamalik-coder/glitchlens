"""Time, memory and tokens of a full check: python benchmarks/cost.py VIDEO

Runs scan, look, fix and verify in one process, as the MCP server does. Text tokens are estimated as
characters / 3.5, which is on the high side for English; picture tokens follow Claude's published formula.
"""

from __future__ import annotations

import sys
import tempfile
import time
from pathlib import Path

from common import ROOT  # noqa: F401 - also puts src on the path


def peak_mb() -> float:
    if sys.platform == "win32":
        import ctypes
        from ctypes import wintypes

        class Counters(ctypes.Structure):
            _fields_ = [("cb", wintypes.DWORD), ("faults", wintypes.DWORD)] + [(n, ctypes.c_size_t) for n in ("peak", "now", "a", "b", "c", "d", "e", "f")]

        c = Counters(cb=ctypes.sizeof(Counters))
        k = ctypes.windll.kernel32
        k.GetCurrentProcess.restype = wintypes.HANDLE
        k.K32GetProcessMemoryInfo.argtypes = [wintypes.HANDLE, ctypes.POINTER(Counters), wintypes.DWORD]
        k.K32GetProcessMemoryInfo(k.GetCurrentProcess(), ctypes.byref(c), c.cb)
        return c.peak / 1e6
    if sys.platform == "linux":  # ru_maxrss can start at the peak of the process that started this one
        return int(Path("/proc/self/status").read_text().split("VmHWM:")[1].split()[0]) * 1024 / 1e6
    import resource

    return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / (1e6 if sys.platform == "darwin" else 1e3)


def main(video: str) -> dict[str, float]:
    from glitchlens import core, look, report

    total = 0
    result: dict[str, float] = {}

    def step(name: str, start: float, text: str, image: object = None) -> None:
        nonlocal total
        t = len(text) / 3.5 + (look.tokens(image.shape[1], image.shape[0]) if image is not None else 0)  # type: ignore[attr-defined]
        total += round(t)
        result[f"{name}_s"], result[f"{name}_tokens"] = time.perf_counter() - start, t
        print(f"{name:7s} {time.perf_counter() - start:6.1f} s  {t:5.0f} tokens  peak memory {peak_mb():.0f} MB")

    t = time.perf_counter()
    s = core.scan(video)
    step("scan", t, report.scan_text(s))
    t = time.perf_counter()
    if any(c.verdict == "unsure" for c in s.candidates):
        step("look", t, *core.look(video))
    t = time.perf_counter()
    with tempfile.TemporaryDirectory() as d:
        r, ids = core.fix(video, Path(d) / "out.mp4")
        step("fix", t, report.fix_text(r, ids))
        if r.output:
            t = time.perf_counter()
            v, im = core.verify(video, r.output, ids)
            step("verify", t, report.verify_text(v), im)
    i = s.signals.info
    print(f"total {total} tokens for {s.signals.duration:.0f} s of {i.width}x{i.height}; scanning ran at {s.signals.duration / result['scan_s']:.1f}x real time")
    return result | {"tokens": total, "peak_mb": peak_mb()}


if __name__ == "__main__":
    main(sys.argv[1])
