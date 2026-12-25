"""Score the runs of Claude Code with and without GlitchLens stored in compare.json: python benchmarks/compare.py

Six fresh subagents of one Claude Code session (model: Sonnet) got the same question about three clips of the frozen
test set: the first clip with both mistakes and style edits, by name, of the music, talk and film genres. All had a
shell, FFmpeg and Python. Three also had the GlitchLens command and skill, and were told to use them. Tokens include
what the session loads before any work, about 170,000 each here, so only the difference says something.
"""

from __future__ import annotations

import json

from common import HERE, labels, overlaps, same_kind

if __name__ == "__main__":
    clips = {c["file"]: c for c in labels("test")}
    total: dict[str, list[float]] = {}
    for r in json.loads((HERE / "compare.json").read_text("utf8")):
        events = [e for e in clips[r["clip"]]["events"] if e["label"] == "mistake"]
        planted = [e for e in events if e["visible"]]

        def hit(e: dict, f: list) -> bool:
            return same_kind(f[0], e["kind"]) and overlaps(e, f[1], f[2])

        caught = sum(any(hit(e, f) for f in r["found"]) for e in planted)
        false = sum(not any(hit(e, f) for e in events) for f in r["found"])
        print(f"{r['side']:8s} {r['clip']:22s} found {caught} of {len(planted)}, {false} false, {r['seconds']} s, {r['tools']} tool calls, {r['tokens']} tokens")
        t = total.setdefault(r["side"], [0] * 6)
        for i, v in enumerate((caught, len(planted), false, r["seconds"], r["tools"], r["tokens"])):
            t[i] += v
    for side, t in total.items():
        print(f"{side:8s} total: found {t[0]} of {t[1]}, {t[2]} false, {t[3]:.0f} s, {t[4]} tool calls, {t[5]} tokens")
