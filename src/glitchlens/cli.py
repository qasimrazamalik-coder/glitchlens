"""Command line: glitchlens scan | look | fix | verify | site | app | mcp."""

from __future__ import annotations

import argparse
import contextlib
import itertools
import json
import sys
from pathlib import Path

from . import __version__
from .errors import GlitchLensError, reason


def _ids(text: str) -> list[int]:
    try:
        return [int(x.strip().lstrip("#")) for x in text.split(",") if x.strip()]
    except ValueError:
        raise argparse.ArgumentTypeError(f"'{text}' is not a list of item numbers such as 1,4") from None


def parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="glitchlens", description="Find, explain and repair technical mistakes in videos, and check websites and desktop apps.")
    p.add_argument("--version", action="version", version=f"glitchlens {__version__}")
    sub = p.add_subparsers(dest="command", required=True, metavar="scan | look | fix | verify | site | app | mcp")
    s = sub.add_parser("scan", help="list the mistakes and unsure cases")
    s.add_argument("video")
    s.add_argument("--all", action="store_true", help="also list the style choices, with no length limit")
    s.add_argument("--json", action="store_true", help="print the full result as JSON")
    k = sub.add_parser("look", help="save a picture of the unsure cases")
    k.add_argument("video")
    k.add_argument("--ids", type=_ids, help="item numbers from scan, such as 1,4")
    k.add_argument("--picture", help="where to save the picture (default: look.jpg, or the next free name)")
    f = sub.add_parser("fix", help="repair the mistakes into a new file")
    f.add_argument("video")
    f.add_argument("-o", "--output", help="new file (default: NAME.fixed.mp4 next to the original)")
    f.add_argument("--ids", type=_ids, help="repair only these items, such as 1,4")
    f.add_argument("--overwrite", action="store_true", help="replace the output file if it exists; never the original")
    v = sub.add_parser("verify", help="compare a repaired file with the original")
    v.add_argument("original")
    v.add_argument("repaired")
    v.add_argument("--ids", type=_ids, help="the items that were meant to be repaired")
    v.add_argument("--picture", help="save a before and after picture here")
    w = sub.add_parser("site", help="check a website on a phone and a desktop screen")
    w.add_argument("url")
    w.add_argument("--pages", type=int, default=5, help="how many pages to open, 1 to 30 (default: 5)")
    w.add_argument("--click", action="store_true", help="also press the buttons; only for a site on this computer")
    d = sub.add_parser("app", help="check the window of a desktop app (Windows)")
    d.add_argument("window", help="the window's title, or a part of it")
    d.add_argument("--seconds", type=float, default=6, help="how long to record, 2 to 60 (default: 6)")
    d.add_argument("--step", action="append", default=[], metavar="STEP", help="something SeaDive should do meanwhile, such as 'click Settings'; repeatable")
    d.add_argument("--drive", action="store_true", help="really do the steps; without it SeaDive only says what it would press")
    for x in (w, d):
        x.add_argument("--keep", metavar="FOLDER", help="save pictures and recordings here")
        x.add_argument("--all", action="store_true", help="list everything, with no length limit")
        x.add_argument("--json", metavar="FILE", help="also save the result, for --before")
        x.add_argument("--before", metavar="FILE", help="compare with an earlier --json result")
    sub.add_parser("mcp", help="run the MCP server for AI agents (stdio)")
    return p


def _save(image: object, where: str) -> None:
    from .look import encode

    path = Path(where)
    if path.exists():
        raise GlitchLensError(f"{path.name} already exists. Choose another name for the picture.")
    fmt = path.suffix.lower()
    if fmt not in (".jpg", ".jpeg", ".png"):
        raise GlitchLensError("The picture name must end in .jpg or .png")
    try:
        path.write_bytes(encode(image, ".png" if fmt == ".png" else ".jpg"))  # type: ignore[arg-type]
    except OSError as e:
        raise GlitchLensError(f"Could not write {path.name}: {reason(e)}") from e
    print(f"Picture: {path}")


def _check(a: argparse.Namespace) -> int:
    from . import findings

    before = None
    try:
        if a.before:
            before = findings.Check.from_dict(json.loads(Path(a.before).read_text("utf8")))
    except (OSError, ValueError, RecursionError) as e:
        raise GlitchLensError(f"Could not read the earlier result: {reason(e)}") from e
    if a.command == "site":
        from .site import check_site

        r = check_site(a.url, a.pages, a.click, a.keep)
    else:
        from .app import check_app

        r = check_app(a.window, a.seconds, a.step, a.drive, a.keep)
    print(findings.text(r, before, a.all))
    if a.json:
        try:
            Path(a.json).write_text(json.dumps(r.as_dict(), ensure_ascii=False, indent=1), "utf8")
        except OSError as e:
            raise GlitchLensError(f"Could not write the result: {reason(e)}") from e
    return 1 if any(f.verdict == "mistake" for f in r.findings) else 0


def run(a: argparse.Namespace) -> int:
    if a.command == "mcp":
        from .server import main as serve

        serve()
        return 0
    if a.command in ("site", "app"):
        return _check(a)
    from . import core, report

    if a.command == "scan":
        r = core.scan(a.video)
        print(json.dumps(report.as_dict(r), ensure_ascii=False, indent=1) if a.json else report.scan_text(r, a.all))
    elif a.command == "look":
        text, image = core.look(a.video, a.ids)
        print(text)
        if image is not None:
            _save(image, a.picture or next(n for i in itertools.count(1) if not Path(n := f"look{i if i > 1 else ''}.jpg").exists()))
    elif a.command == "fix":
        done, ids = core.fix(a.video, a.output, a.ids, a.overwrite)
        print(report.fix_text(done, ids))
    else:
        rep, image = core.verify(a.original, a.repaired, a.ids)
        print(report.verify_text(rep))
        if a.picture and image is not None:
            _save(image, a.picture)
        return 0 if rep.ok else 1
    return 0


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):  # names in any language, also on an old Windows console
        with contextlib.suppress(AttributeError, ValueError):
            stream.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[union-attr]
    try:
        return run(parser().parse_args(argv))
    except GlitchLensError as e:
        print(f"glitchlens: {e}", file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        print("glitchlens: cancelled", file=sys.stderr)
        return 130


if __name__ == "__main__":
    sys.exit(main())
