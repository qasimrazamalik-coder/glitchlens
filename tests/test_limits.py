"""Speed and memory limits. They fail the build when a change makes scanning much slower or hungrier."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import clips

MEASURE = """
import json, sys, time
sys.path.insert(0, {bench!r})
from cost import peak_mb
from glitchlens import core
t = time.perf_counter()
s = core.scan({video!r})
print(json.dumps([s.signals.duration / (time.perf_counter() - t), peak_mb()]))
"""


def test_speed_and_memory_of_a_scan(tmp_path: Path) -> None:
    video = clips.make(tmp_path / "clip.mp4", seconds=12)
    code = MEASURE.format(bench=str(Path(__file__).parents[1] / "benchmarks"), video=str(video))
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True, timeout=300)
    speed, memory = json.loads(out.stdout.splitlines()[-1])
    assert speed > 2, f"scanning ran at {speed:.1f} times real time; the limit is 2"
    assert memory < 700, f"scanning used {memory:.0f} MB; the limit is 700"
