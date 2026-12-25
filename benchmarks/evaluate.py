"""Score GlitchLens, or the seed detector, on a split.

python benchmarks/evaluate.py dev                 development data, as often as needed
python benchmarks/evaluate.py test "why"          frozen test set; the run is logged in TEST_LOG.md
Add --recall-only to print what the detectors find before any judgement, --misses to list misses.
"""

from __future__ import annotations

import concurrent.futures as cf
import datetime as dt
import hashlib
import json
import os
import sys
import time
from typing import Any

from common import HERE, ROOT, interval, labels, overlaps, same_kind, tally


def run(clip: dict[str, Any], split: str) -> dict[str, Any]:
    from glitchlens import detect, judge, media

    t = time.perf_counter()
    s = media.read(ROOT / "media" / "bench" / split / clip["file"])
    c, r = detect.detect(s)
    judge.judge(c, s, r)
    found = [{"kind": x.kind, "start": x.start, "end": x.end, "verdict": x.verdict, "p": round(x.p, 3), "features": x.features} for x in c]
    return clip | {"found": found, "took": time.perf_counter() - t}


def results(split: str, workers: int = int(os.environ.get("WORKERS", "3"))) -> list[dict[str, Any]]:
    todo = labels(split)
    with cf.ProcessPoolExecutor(workers) as ex:
        return list(ex.map(run, todo, [split] * len(todo), chunksize=4))


def frozen_ok() -> None:
    want = json.loads((HERE / "test_hashes.json").read_text("utf8"))
    for f, h in want["clips"].items():
        if hashlib.sha256((ROOT / "media" / "bench" / "test" / f).read_bytes()).hexdigest() != h:
            raise SystemExit(f"{f} differs from the frozen test set")
    text = (HERE / "labels_test.json").read_text("utf8").replace("\n", "\r\n")  # it had Windows line ends when it was frozen
    if hashlib.sha256(text.encode()).hexdigest() != want["labels"]:
        raise SystemExit("labels_test.json differs from the frozen test set")


def show(rows: list[dict[str, Any]], use: tuple[str, ...]) -> str:
    t = tally(rows, use)
    r, p = interval(rows, "recall", use), interval(rows, "precision", use)
    out = [f"recall {t['recall']:.1%} [{r[0]:.1%}, {r[1]:.1%}] ({t['caught']}/{t['planted']})  "
           f"precision {t['precision']:.1%} [{p[0]:.1%}, {p[1]:.1%}] ({t['false']} false)  hidden caught {t['hidden'][0]}/{t['hidden'][1]}",
           "  by type: " + ", ".join(f"{k} {a}/{b}" for k, (a, b) in t["per"].items()),
           f"  false alarms: {t['false_by']}"]  # fmt: skip
    for g in sorted({x["genre"] for x in rows}):
        q = tally([x for x in rows if x["genre"] == g], use)
        out.append(f"  {g:10s} recall {q['recall']:.1%} ({q['caught']}/{q['planted']}) precision {q['precision']:.1%} ({q['false']} false)")
    return "\n".join(out)


if __name__ == "__main__":
    split = sys.argv[1]
    if split == "test":
        frozen_ok()
        why = sys.argv[2]
    rows = results(split)
    (ROOT / "logs" / f"rows_{split}.json").write_text(json.dumps(rows), "utf8")
    log: list[str] = []

    def say(text: str) -> None:
        print(text)
        log.append(text)

    say("== everything the detectors raise (before judgement)")
    say("\n".join(show(rows, ("mistake", "unsure", "style")).splitlines()[:3]))
    if "--recall-only" not in sys.argv:
        say("== verdict: mistake")
        say(show(rows, ("mistake",)))
        say("== verdict: mistake or unsure")
        say(show(rows, ("mistake", "unsure")).splitlines()[0])
        n = sum(len(x["found"]) for x in rows)
        say(f"unsure: {sum(f['verdict'] == 'unsure' for x in rows for f in x['found'])} of {n}")
    if "--misses" in sys.argv:
        for x in rows:
            for e in x["events"]:
                if e["label"] == "mistake" and e["visible"] and not any(same_kind(e["kind"], f["kind"]) and overlaps(e, f["start"], f["end"]) for f in x["found"]):
                    print("  MISS", x["file"], e["start"], e["kind"], e["sub"], e["strength"])
    say(f"seconds of video per second of work, one worker: {sum(x['seconds'] for x in rows) / sum(x['took'] for x in rows):.1f}")
    if split == "test":
        text = "\n".join(log)
        with (HERE / "TEST_LOG.md").open("a", encoding="utf8") as f:
            f.write(f"\n## {dt.date.today()} - {why}\n\n```text\n{text}\n```\n")
