"""Scores check_site and check_app on pages and windows with planted faults. Usage: screens.py {dev|test} {pages|apps} FOLDER"""

import collections
import functools
import hashlib
import json
import subprocess
import sys
import threading
import time
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from glitchlens.app import check_app
from glitchlens.errors import GlitchLensError
from glitchlens.site import check_site

# the kinds of finding that name each planted fault
MEANS = {
    "broken_link": {"broken link"},
    "broken_file": {"missing file", "broken picture"},
    "script_error": {"script error"},
    "sideways_scroll": {"sideways scroll", "no phone layout"},
    "overlapping_text": {"overlapping text"},
    "cut_text": {"cut-off text"},
    "covered_control": {"covered control", "button cannot be pressed"},
    "no_name": {"no name"},
    "no_picture_text": {"no picture text"},
    "jumping_layout": {"jumping layout"},
    "flash": {"black flash", "flash", "flicker"},
    "dead_button": {"dead button"},
    "overlapping_controls": {"overlapping controls"},
    "outside_window": {"outside the window"},
    "error_text": {"error text"},
    "not_answering": {"not answering"},
    "freeze": {"freeze"},
}


class Quiet(SimpleHTTPRequestHandler):
    def log_message(self, *_: object) -> None:
        pass


def half(name: str) -> str:
    """Fixed before the first score: it depends on the name only."""
    return "dev" if hashlib.sha256(f"screens {name}".encode()).digest()[0] % 2 else "test"


def page(folder: Path) -> Any:
    server = ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(Quiet, directory=str(folder)))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        return check_site(f"http://localhost:{server.server_port}/", pages=1, click=True)
    finally:
        server.shutdown()


def window(script: Path) -> Any:
    run = [sys.executable, str(script)] if script.suffix == ".py" else ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(script)]
    p = subprocess.Popen(run, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=subprocess.CREATE_NO_WINDOW)
    try:
        for _ in range(60):
            time.sleep(0.25)
            try:
                return check_app(f"Bench {script.stem}", seconds=9)
            except GlitchLensError as e:
                if "window" not in str(e).lower():
                    raise
        raise GlitchLensError(f"{script.name} did not open a window")
    finally:
        p.kill()


def main() -> None:
    part, what, folder = sys.argv[1], sys.argv[2], Path(sys.argv[3])
    labels = json.loads((folder / "labels.json").read_text("utf8"))[what]
    found, planted, wrong, unclear, rows = collections.Counter(), collections.Counter(), 0, 0, []
    clean = clean_ok = 0
    for name in sorted(n for n in labels if half(n) == part):
        for _ in range(3):  # a computer without memory says nothing about the page
            try:
                c = page(folder / "pages" / name) if what == "pages" else window(next((folder / "apps").glob(f"{name}.*")))
            except GlitchLensError as e:
                print(name, "again:", str(e)[:120])
                time.sleep(20)
                continue
            if not any("this computer" in n.lower() or "ran out of memory" in n for n in c.notes):
                break
            time.sleep(20)
        else:
            sys.exit(f"{name} could not be checked")
        fault = labels[name]["fault"]
        kind = fault["kind"] if fault else None
        hits = [f for f in c.findings if kind and f.kind in MEANS[kind]]
        rest = [f for f in c.findings if f not in hits]
        planted[kind] += 1
        found[kind] += bool(hits)
        wrong += sum(f.verdict == "mistake" for f in rest)
        unclear += sum(f.verdict != "mistake" for f in rest)
        clean += not kind
        clean_ok += not kind and not c.findings
        rows.append({"name": name, "fault": kind, "found": bool(hits), "extra": [[f.kind, f.verdict, f.what, f.target] for f in rest]})
        print(
            name,
            kind or "clean",
            "found" if hits else "MISSED" if kind else "",
            "; ".join(f"EXTRA {f.kind} ({f.verdict}) {f.what[:110]} [{f.target[:60]}]" for f in rest),
            flush=True,
        )
    faults = {k: v for k, v in planted.items() if k}
    print(
        f"\n{part} {what}: found {sum(found[k] for k in faults)} of {sum(faults.values())}; {clean_ok} of {clean} clean have no finding; extra: {wrong} wrong, {unclear} unsure"
    )
    for k, v in sorted(faults.items()):
        print(f"  {k}: {found[k]} of {v}")
    (folder / f"result_{part}_{what}.json").write_text(json.dumps(rows, indent=1), "utf8")


if __name__ == "__main__":
    main()
