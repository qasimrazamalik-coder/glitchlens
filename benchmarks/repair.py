"""Measure repairs: python benchmarks/repair.py dev|test [--oracle]

Runs scan, fix and verify as a user would, on every clip with planted mistakes. A planted mistake counts as
fixed only if its repair was written, a rescan no longer finds it, and the whole file passes: no new problem,
nothing else changed, same length and sync. Mistakes that were missed or refused count as not fixed.
With --oracle the planted mistakes are chosen by their labels, to measure repair apart from judgement.
"""

from __future__ import annotations

import json
import sys
import time
from typing import Any

from common import ROOT, assign, labels, overlaps, same_kind


def run(clip: dict[str, Any], split: str, oracle: bool) -> dict[str, Any]:
    from glitchlens import core

    src = ROOT / "media" / "bench" / split / clip["file"]
    out = ROOT / "media" / "bench" / f"repair_{clip['file']}"
    s = core.scan(src)
    ids = None
    if oracle:
        ids = [i for i, c in enumerate(s.candidates, 1) if assign(clip["events"], c.kind, c.start, c.end) == "mistake"]
        if not ids:
            return {"file": clip["file"], "events": [], "ok": True, "notes": []}
    r, ids = core.fix(src, out, ids, overwrite=True)
    planted = [e for e in clip["events"] if e["label"] == "mistake" and e["visible"]]
    rows, notes, ok = [], [], True
    passed: list[Any] = []
    if r.output:
        v, _ = core.verify(src, out, ids)
        ok = not v.problems and not v.new
        notes = v.problems + [f"new {x.kind} {x.start:.2f}" for x in v.new] + [f"{c.kind} {c.start:.2f} {c.status}: {c.detail}" for c in v.checks if c.status != "pass"]
        passed = [c for c in v.checks if c.status == "pass"]
    done = [x for x in r.repairs if x.done]
    refused = [x for x in r.repairs if not x.done]
    for e in planted:
        def hit(xs: list[Any], e: dict[str, Any] = e) -> bool:
            return any(same_kind(x.kind, e["kind"]) and overlaps(e, x.start, x.end) for x in xs)

        state = "fixed" if ok and hit(passed) else "failed" if hit(done) else "refused" if hit(refused) else "missed"
        rows.append({"kind": e["kind"], "state": state})
    out.unlink(missing_ok=True)
    core._cache.clear()
    return {"file": clip["file"], "events": rows, "ok": ok, "notes": notes, "refused": [f"{x.kind}: {x.note}" for x in refused]}


if __name__ == "__main__":
    split, oracle = sys.argv[1], "--oracle" in sys.argv
    from glitchlens.errors import OutOfMemory

    store = ROOT / "logs" / f"repair_{split}{'_oracle' if oracle else ''}.json"
    res = json.loads(store.read_text("utf8")) if "--resume" in sys.argv and store.exists() else []
    known = {r["file"] for r in res}
    for c in labels(split):
        if c["file"] in known or not any(e["label"] == "mistake" for e in c["events"]):
            continue
        for attempt in range(40):
            try:
                res.append(run(c, split, oracle))
                break
            except OutOfMemory:  # the computer is busy with something else: wait and measure the same clip again
                if attempt == 39:
                    raise
                time.sleep(30)
        store.write_text(json.dumps(res, indent=1), "utf8")
    table: dict[str, dict[str, int]] = {}
    for r in res:
        for e in r["events"]:
            t = table.setdefault(e["kind"], {})
            t[e["state"]] = t.get(e["state"], 0) + 1
    total = {k: sum(t.get(k, 0) for t in table.values()) for k in ("fixed", "failed", "refused", "missed")}
    n = sum(total.values())
    print(f"planted {n}: " + ", ".join(f"{k} {v} ({v / n:.1%})" for k, v in total.items()))
    tried = total["fixed"] + total["failed"] + total["refused"]
    print(f"of the {tried} that were found and judged mistakes, fixed {total['fixed'] / max(1, tried):.1%}")
    print(f"files that pass as a whole: {sum(r['ok'] for r in res)} of {len(res)}")
    for k, t in sorted(table.items()):
        print(f"  {k:8s}", t)
