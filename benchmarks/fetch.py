"""Download the openly licensed benchmark sources and record licence, link and hash.

Usage: python benchmarks/fetch.py [media/src]
Reads candidates.txt, writes sources.json. Footage itself is never committed.
"""

from __future__ import annotations

import concurrent.futures as cf
import hashlib
import json
import sys
import urllib.parse
import urllib.request
from pathlib import Path

HERE = Path(__file__).parent
UA = {"User-Agent": "GlitchLens-benchmark/0.1"}
MAX_BYTES = 260_000_000


def get_json(url: str) -> dict:
    with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=60) as r:
        return json.load(r)


def peertube(ref: str) -> dict:
    host, uuid = ref.split("/")
    v = get_json(f"https://{host}/api/v1/videos/{uuid}")
    if not v.get("downloadEnabled", True):
        raise PermissionError("the author has disabled downloads")
    # resolution 0 is an audio-only file; HLS files are complete fragmented MP4s
    files = v["files"] + [f for p in v["streamingPlaylists"] for f in p["files"]]
    files = [f for f in files if f["resolution"]["id"] >= 240 and f["size"] < MAX_BYTES]
    # prefer the largest file not above 720 lines, otherwise the smallest one above it
    low = [f for f in files if f["resolution"]["id"] <= 720]
    f = max(low, key=lambda f: f["resolution"]["id"]) if low else min(files, key=lambda f: f["size"])
    return {
        "title": v["name"], "author": v["account"]["displayName"],
        "licence": (v["licence"] or {}).get("label", "none"),
        "page": f"https://{host}/videos/watch/{uuid}", "file_url": f["fileDownloadUrl"],
    }  # fmt: skip


def archive(ident: str) -> dict:
    m = get_json(f"https://archive.org/metadata/{ident}")
    vids = [f for f in m["files"] if f["name"].lower().endswith((".mp4", ".mov", ".ogv", ".avi", ".mpg", ".mpeg"))]
    vids = [f for f in vids if 500_000 < int(f.get("size", 0)) < MAX_BYTES]
    f = max(vids, key=lambda f: (f["name"].lower().endswith(".mp4"), int(f["size"])))
    d = m["metadata"]
    return {
        "title": d.get("title", ident), "author": d.get("creator", "unknown"),
        "licence": d.get("licenseurl", "none"), "page": f"https://archive.org/details/{ident}",
        "file_url": f"https://archive.org/download/{ident}/" + urllib.parse.quote(f["name"]),
    }  # fmt: skip


def fetch(line: str, out: Path) -> dict:
    genre, group, ref = (x.strip() for x in line.split("|"))
    sid = f"{group}_{hashlib.md5(ref.encode()).hexdigest()[:4]}"
    rec: dict = {"id": sid, "genre": genre, "group": group}
    try:
        rec |= archive(ref[3:]) if ref.startswith("ia:") else peertube(ref)
        ext = Path(urllib.parse.urlparse(rec["file_url"]).path).suffix or ".mp4"
        path = out / f"{sid}{ext}"
        if not path.exists():
            tmp = path.with_suffix(".part")
            with urllib.request.urlopen(urllib.request.Request(rec["file_url"], headers=UA), timeout=120) as r, tmp.open("wb") as w:
                if "html" in r.headers.get("Content-Type", ""):
                    raise PermissionError("the host answered with a web page, not the video")
                while chunk := r.read(1 << 20):
                    w.write(chunk)
            tmp.rename(path)
        rec["file"], rec["bytes"] = path.name, path.stat().st_size
        with path.open("rb") as r:
            rec["sha256"] = hashlib.file_digest(r, "sha256").hexdigest()
    except Exception as e:  # noqa: BLE001 - one dead host must not stop the rest
        rec["error"] = f"{type(e).__name__}: {e}"
    print(sid, rec.get("error") or f"{rec['bytes'] / 1e6:.0f} MB {rec['licence']}", flush=True)
    return rec


if __name__ == "__main__":
    out = Path(sys.argv[1] if len(sys.argv) > 1 else "media/src")
    out.mkdir(parents=True, exist_ok=True)
    lines = [x for x in (HERE / "candidates.txt").read_text("utf8").splitlines() if x and x[0] != "#"]
    with cf.ThreadPoolExecutor(4) as ex:
        recs = list(ex.map(lambda x: fetch(x, out), lines))
    (HERE / "sources.json").write_text(json.dumps(recs, indent=1, ensure_ascii=False), "utf8")
    print("ok", sum("error" not in r for r in recs), "of", len(recs))
