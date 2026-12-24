"""Score the prototype detector this project started from: python benchmarks/baseline.py dev|test SEED_FOLDER

The prototype has no intent judgement, so everything it finds counts as a mistake. It needs ffmpeg on the PATH.
It is not part of this repository; its rules are described in docs/how-it-works.md.
"""

from __future__ import annotations

import json
import sys

from common import ROOT, labels
from evaluate import frozen_ok, show

if __name__ == "__main__":
    split = sys.argv[1]
    sys.path.insert(0, sys.argv[2])
    import detectors

    if split == "test":
        frozen_ok()
    rows = []
    for clip in labels(split):
        s, fps, a = detectors.load(str(ROOT / "media" / "bench" / split / clip["file"]))
        found = [{"start": x, "end": y, "kind": k, "verdict": "mistake"} for x, y, k in detectors.v1(s, fps, a)]
        rows.append(clip | {"found": found})
    (ROOT / "logs" / f"seed_{split}.json").write_text(json.dumps(rows, default=float), "utf8")
    print(show(rows, ("mistake",)))
