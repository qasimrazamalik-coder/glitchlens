"""Matching rules and statistics shared by evaluate.py and train.py."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

import numpy as np

HERE = Path(__file__).parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT / "src"))
SLACK = 0.1  # seconds, as in the seed benchmark


def labels(split: str) -> list[dict[str, Any]]:
    return json.loads((HERE / f"labels_{split}.json").read_text("utf8"))  # type: ignore[no-any-return]


def same_kind(a: str, b: str) -> bool:
    return a == b or {a, b} == {"black", "glitch"}


def overlaps(e: dict[str, Any], a: float, b: float) -> bool:
    return a < e["end"] + SLACK and b > e["start"] - SLACK


def assign(events: list[dict[str, Any]], kind: str, a: float, b: float) -> str:
    """What a detection really is: 'mistake', 'style' (planted edit) or 'natural' (nothing planted)."""
    if any(e["label"] == "mistake" and same_kind(e["kind"], kind) and overlaps(e, a, b) for e in events):
        return "mistake"
    sound = kind in ("dropout", "clip")
    if any(e["label"] == "style" and (e["kind"] in ("dropout", "clip")) == sound and overlaps(e, a, b) for e in events):
        return "style"
    # a planted mistake of another type explains the detection, but it does not count as a catch
    return "natural"


def tally(rows: list[dict[str, Any]], use: tuple[str, ...] = ("mistake",)) -> dict[str, Any]:
    """rows: one per clip with 'events' and 'found' (kind, start, end, verdict)."""
    hit: dict[str, list[int]] = {}
    hidden = [0, 0]
    tp = fp = 0
    fps: dict[str, dict[str, int]] = {}
    for r in rows:
        found = [f for f in r["found"] if f["verdict"] in use]
        for e in r["events"]:
            if e["label"] != "mistake":
                continue
            ok = any(same_kind(e["kind"], f["kind"]) and overlaps(e, f["start"], f["end"]) for f in found)
            if e["visible"]:
                h = hit.setdefault(e["kind"], [0, 0])
                h[0] += ok
                h[1] += 1
                tp += ok
            else:
                hidden[0] += ok
                hidden[1] += 1
        for f in found:
            what = assign(r["events"], f["kind"], f["start"], f["end"])
            if what != "mistake":
                fp += 1
                fps.setdefault(f["kind"], {}).setdefault(what, 0)
                fps[f["kind"]][what] += 1
    total = sum(h[1] for h in hit.values())
    return {"recall": tp / max(1, total), "precision": tp / max(1, tp + fp), "caught": tp, "planted": total, "false": fp,
            "per": {k: tuple(v) for k, v in sorted(hit.items())}, "false_by": fps, "hidden": tuple(hidden)}  # fmt: skip


def interval(rows: list[dict[str, Any]], key: str, use: tuple[str, ...] = ("mistake",), times: int = 1000) -> tuple[float, float]:
    """Bootstrap 95% interval, resampling whole sources because clips of one source are alike."""
    by: dict[str, list[dict[str, Any]]] = {}
    for r in rows:
        by.setdefault(r["source"], []).append(r)
    parts = [tally(v, use) for v in by.values()]
    c = np.array([[p["caught"], p["planted"], p["false"]] for p in parts], float)
    g = np.random.default_rng(0)
    s = c[g.integers(0, len(c), (times, len(c)))].sum(1)
    v = s[:, 0] / np.maximum(1, s[:, 1]) if key == "recall" else s[:, 0] / np.maximum(1, s[:, 0] + s[:, 2])
    return float(np.percentile(v, 2.5)), float(np.percentile(v, 97.5))
