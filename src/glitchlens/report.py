"""Everything GlitchLens says, as short plain text that is useful without any picture."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

import numpy as np

from .detect import HOP_S, Candidate
from .media import Signals

if TYPE_CHECKING:
    from .core import Scan
    from .fix import FixResult
    from .verify import Report

NAMES = {
    "black": "black frame", "glitch": "wrong or damaged frame", "freeze": "freeze", "flicker": "flicker",
    "dropout": "sound dropout", "clip": "clipped sound",
}  # fmt: skip
SOUND = ("dropout", "clip")


def clean(text: str, limit: int = 120) -> str:
    """Text that came from outside (file names, decoder messages): one line, printable, bounded."""
    t = "".join(ch if ch.isprintable() else " " for ch in str(text))
    return t if len(t) <= limit else t[: limit - 1] + "…"


def clock(t: float) -> str:
    m, s = divmod(round(max(0.0, t), 2), 60)
    return f"{int(m)}:{s:05.2f}"


def _len(c: Any) -> str:
    n = c.f1 - c.f0
    d = c.end - c.start
    if c.kind in SOUND:
        return f"{d * 1000:.0f} ms" if d < 1 else f"{d:.1f} s"
    return f"{n} frame{'s' if n != 1 else ''}" if n <= 12 else f"{d:.1f} s"


def line(i: int, c: Candidate, why: bool = True) -> str:
    text = f"#{i} {clock(c.start)} {NAMES[c.kind]}, {_len(c)}, P(mistake) {c.p:.2f}"
    return text + (": " + "; ".join(c.reasons) if why and c.reasons else "")


def _brief(items: list[tuple[int, Candidate]], room: int) -> str:
    """As many '#id time kind' entries as fit in room characters."""
    out: list[str] = []
    used = 0
    for i, c in items:
        t = f"#{i} {clock(c.start)} {c.kind}"
        if used + len(t) + 2 > room:
            out.append(f"and {len(items) - len(out)} more")
            break
        out.append(t)
        used += len(t) + 2
    return ", ".join(out)


def scan_text(scan: Scan, everything: bool = False) -> str:
    """The normal answer stays under about 600 tokens however many problems there are."""
    s, cands = scan.signals, scan.candidates
    i = s.info
    w, h = i.display_size
    by: dict[str, list[tuple[int, Candidate]]] = {"mistake": [], "unsure": [], "style": []}
    for k, c in enumerate(cands, 1):
        by[c.verdict].append((k, c))
    head = f"{clean(i.path.name)}: {clock(s.duration)} long, {w}x{h}, {i.fps:.4g} fps, {'with sound' if i.has_audio else 'no sound'}"
    out = [head, f"{len(by['mistake'])} mistakes, {len(by['unsure'])} unsure, {len(by['style'])} style choices left alone"]
    if s.warnings:
        out.append("Note: " + clean("; ".join(s.warnings[:2]), 200))
    budget = 10**9 if everything else 1500
    for word, title in (("mistake", "MISTAKES"), ("unsure", "UNSURE (call look to decide)")):
        items = by[word]
        if not items:
            continue
        out.append(title)
        # the least certain mistakes matter least, but the list reads best in time order
        shown = 0
        room = budget if word == "mistake" else max(300, budget)
        for k, c in items:
            t = line(k, c)
            if len(t) + 1 > room - (120 if shown + 1 < len(items) else 0):
                break
            out.append(t)
            room -= len(t) + 1
            shown += 1
        budget = room
        if shown < len(items):
            out.append(f"also {_brief(items[shown:], 180)}")
    if everything and by["style"]:
        out.append("STYLE")
        out += [line(k, c) for k, c in by["style"]]
    if by["mistake"]:
        out.append("Next: fix repairs the mistakes into a new file" + ("; look shows the unsure ones" if by["unsure"] else "") + ".")
    elif by["unsure"]:
        out.append("Next: look shows the unsure ones.")
    else:
        out.append("No technical mistakes found.")
    return "\n".join(out)


def as_dict(scan: Scan) -> dict[str, Any]:
    i = scan.signals.info
    return {
        "file": str(i.path), "seconds": round(scan.signals.duration, 3), "width": i.display_size[0], "height": i.display_size[1],
        "fps": round(i.fps, 3), "sound": i.has_audio, "warnings": scan.signals.warnings,
        "found": [
            {"id": k, "kind": c.kind, "start": round(c.start, 3), "end": round(c.end, 3), "first_frame": c.f0, "last_frame": c.f1 - 1,
             "p_mistake": round(c.p, 3), "verdict": c.verdict, "reasons": c.reasons}
            for k, c in enumerate(scan.candidates, 1)
        ],
    }  # fmt: skip


def _db(s: Signals, a: float, b: float) -> float:
    x = s.rms[max(0, int(a / HOP_S)) : max(1, int(b / HOP_S))]
    return float(20 * np.log10(np.sqrt((x**2).mean()) + 1e-5)) if len(x) else -100.0


def evidence(k: int, c: Candidate, scan: Scan) -> str:
    """The numbers around one case, for readers who cannot see the picture."""
    s = scan.signals
    out = [line(k, c)]
    if c.kind in SOUND:
        out.append(f"  loudness before {_db(s, c.start - 0.2, c.start):.0f} dB, during {_db(s, c.start, c.end):.0f} dB, after {_db(s, c.end, c.end + 0.2):.0f} dB")
        if c.kind == "clip":
            h = slice(int(c.start / HOP_S), max(int(c.end / HOP_S), int(c.start / HOP_S) + 1))
            out.append(f"  flat-topped samples {np.median(s.crush[h]):.0%}, peak {s.peak[h].max():.2f} of 1.00")
    else:
        a, b, e = max(0, c.f0 - 1), c.f0, min(s.n - 1, c.f1)
        out.append(f"  brightness before {s.luma[a]:.0f}, during {s.luma[b : max(b + 1, c.f1)].mean():.0f}, after {s.luma[e]:.0f} (0 to 255)")
        near = s.diff[0][max(1, b - 8) : min(s.n, c.f1 + 9)]
        across = float(np.abs(s.thumbs[a].astype(int) - s.thumbs[e]).mean())
        out.append(f"  picture change entering {s.diff[0][b]:.1f}, leaving {s.diff[0][e]:.1f}, usual here {np.median(near):.1f}; picture before against picture after {across:.1f}")
    bits = []
    cuts = [s.time(x) for x in scan.rhythm.cuts]
    if cuts:
        d = min(abs(x - c.start) for x in cuts)
        bits.append(f"nearest cut {d:.2f} s away")
    if len(scan.rhythm.beats) and scan.rhythm.beat_strength > 0.15:
        bits.append(f"nearest beat {float(np.abs(scan.rhythm.beats - c.start).min()):.2f} s away")
    same = sum(x.kind == c.kind for x in scan.candidates)
    bits.append(f"{same} event{'s' if same != 1 else ''} of this type in the video")
    out.append("  " + ", ".join(bits))
    return "\n".join(out)


def fix_text(r: FixResult, ids: list[int]) -> str:
    done = [(i, x) for i, x in zip(ids, r.repairs, strict=True) if x.done]
    left = [(i, x) for i, x in zip(ids, r.repairs, strict=True) if not x.done]
    out = [f"Wrote {r.output}" if r.output else "Nothing was written: no repair was possible."]
    words = {"interpolate": "rebuilt from the frames around it", "hold": "replaced by the frame next to it", "gain": "brightness evened out",
             "declip": "peaks restored", "fill": "gap filled"}  # fmt: skip
    if done:
        out.append(f"REPAIRED ({len(done)})")
        out += [f"#{i} {clock(x.start)} {NAMES[x.kind]}: {words[x.method]}" + (f". {x.note}" if x.note else "") for i, x in done[:15]]
        if len(done) > 15:
            out.append(f"and {len(done) - 15} more of the same kinds")
    if left:
        out.append(f"REFUSED ({len(left)})")
        out += [f"#{i} {clock(x.start)} {NAMES[x.kind]}: {x.note}" for i, x in left[:8]]
        if len(left) > 8:
            out.append(f"and {len(left) - 8} more")
    out += [f"Note: {clean(w)}" for w in r.warnings[:3]]
    if r.output:
        out.append("Next: verify compares the new file with the original.")
    return "\n".join(out)


def verify_text(r: Report) -> str:
    good = sum(c.status == "pass" for c in r.checks)
    bad = [c for c in r.checks if c.status == "fail"]
    left = [c for c in r.checks if c.status == "left"]
    out = [f"{'PASS' if r.ok else 'FAIL'}: {good} of {good + len(bad)} repairs confirmed, {len(r.new)} new problems"]
    out += [f"PROBLEM: {p}" for p in r.problems]
    for c in [*bad, *[c for c in r.checks if c.status == "pass"]][:15]:
        out.append(f"#{c.index + 1} {clock(c.start)} {NAMES[c.kind]}: {c.status}, {c.detail}")
    if good + len(bad) > 15:
        out.append(f"and {good + len(bad) - 15} more")
    if left:
        out.append(f"Mistakes still in the file ({len(left)}): " + _brief([(c.index + 1, c) for c in left], 200))  # type: ignore[misc]
    for x in r.new[:5]:
        out.append(f"NEW: {clock(x.start)} {NAMES[x.kind]}, {_len(x)}")
    out += [f"Checked: {f}" for f in r.facts]
    if not r.checks:
        out.append("No repaired place was found: the two files look the same.")
    return "\n".join(out)
