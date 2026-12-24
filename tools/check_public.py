"""Look for things that must not be published, in the files and in the whole git history.

    python tools/check_public.py

Finds secrets, personal folders, e-mail addresses, video or sound files, and files over 10 MB.
"""

from __future__ import annotations

import re
import subprocess
import sys

PATTERNS = {
    "secret": rb"(?:ghp|gho|ghs|ghu|github_pat)_[A-Za-z0-9_]{20,}|sk-[A-Za-z0-9_-]{20,}|AKIA[0-9A-Z]{16}|-----BEGIN [A-Z ]*PRIVATE KEY|xox[abpr]-[0-9A-Za-z-]{10,}"
    rb"|AIza[0-9A-Za-z_-]{35}",
    "personal folder": rb"[A-Za-z]:[\\/]+Users[\\/]+(?!you|name|Public)[A-Za-z]|/home/(?!runner|you)[a-z]|/Users/(?!you)[a-z]",
    "e-mail address": rb"[A-Za-z0-9._%+-]+@(?!users\.noreply\.github\.com|github\.com|anthropic\.com|example\.)[A-Za-z0-9-]+\.(?:com|net|org|io|dev|co)\b",
}
MEDIA = re.compile(r"\.(mp4|mov|mkv|webm|avi|m4v|wav|mp3|m4a|flac|ogg)$", re.I)
SKIP = {"uv.lock"}


def git(*args: str, data: bytes | None = None) -> bytes:
    return subprocess.run(["git", *args], input=data, capture_output=True, check=True).stdout


def main() -> int:
    bad: list[str] = []
    seen: dict[str, str] = {}
    for line in git("rev-list", "--objects", "--all").decode("utf8", "replace").splitlines():
        sha, _, path = line.partition(" ")
        if path:
            seen.setdefault(sha, path)
    for path in git("ls-files", "-co", "--exclude-standard", "-z").decode("utf8").split("\0"):
        if path:
            seen.setdefault(git("hash-object", "-w", path).decode().strip(), path)
    for sha, path in seen.items():
        if git("cat-file", "-t", sha).strip() != b"blob":
            continue
        blob = git("cat-file", "blob", sha)
        if len(blob) > 10_000_000:
            bad.append(f"{path}: {len(blob) / 1e6:.0f} MB")
        if MEDIA.search(path) and not path.startswith("site/"):
            bad.append(f"{path}: video or sound file")
        if path in SKIP or b"\0" in blob[:8000]:
            continue
        for name, pattern in PATTERNS.items():
            for m in re.finditer(pattern, blob):
                bad.append(f"{path} ({sha[:8]}): {name}: {m.group(0)[:12].decode('utf8', 'replace')}...")
    for who in set(git("log", "--all", "--format=%ae%n%ce").decode().split()):
        if not who.endswith(("@users.noreply.github.com", "noreply@github.com")):
            bad.append("a commit uses a private e-mail address")
    print("\n".join(sorted(set(bad))) or f"clean: {len(seen)} objects checked")
    return bool(bad)


if __name__ == "__main__":
    sys.exit(main())
