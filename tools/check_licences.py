"""Fail when an installed runtime dependency has a licence outside the reviewed list."""

from __future__ import annotations

import re
import sys
from importlib import metadata

ALLOWED = re.compile(r"MIT|BSD|Apache|ISC|PSF|Python Software Foundation|MPL|0BSD|Zlib|Unlicense|CC0", re.I)


def needed(name: str, seen: dict[str, str]) -> None:
    key = re.sub(r"[-_.]+", "-", name).lower()
    if key in seen:
        return
    try:
        d = metadata.distribution(name)
    except metadata.PackageNotFoundError:
        return  # a dependency of another platform or an extra
    m = d.metadata
    tags = [c for c in m.get_all("Classifier") or [] if c.startswith("License")]
    stated = [m.get("License-Expression"), (m.get("License") or "")[:60].replace("\n", " "), *tags]
    seen[key] = " | ".join(x for x in stated if x)
    for r in d.requires or []:
        if "extra ==" not in r or (key == "glitchlens" and "extra ==" in r):
            needed(re.split(r"[\s;<>=!~\[(]", r, maxsplit=1)[0], seen)


if __name__ == "__main__":
    found: dict[str, str] = {}
    needed("glitchlens", found)
    bad = {k: v for k, v in found.items() if not ALLOWED.search(v)}
    for k, v in sorted(found.items()):
        print(("BAD  " if k in bad else "ok   ") + f"{k}: {v or 'unknown'}")
    sys.exit(bool(bad))
