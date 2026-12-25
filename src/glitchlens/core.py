"""The four steps, scan, look, fix and verify, for callers such as the command line and the MCP server."""

from __future__ import annotations

import threading
from collections import OrderedDict
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from functools import wraps
from pathlib import Path
from typing import ParamSpec, TypeVar

import cv2
import numpy as np

from . import look as looking
from . import media, report
from .detect import Candidate, detect
from .errors import GlitchLensError, OutOfMemory, check_stop, stopped
from .fix import FixResult
from .fix import fix as repair
from .judge import judge
from .rhythm import Rhythm
from .verify import Report
from .verify import verify as compare

P = ParamSpec("P")
T = TypeVar("T")


@dataclass
class Scan:
    signals: media.Signals
    candidates: list[Candidate]  # in time order; the id shown to people is the position plus one
    rhythm: Rhythm

    def pick(self, ids: Sequence[int] | None, verdict: str) -> list[int]:
        """Positions of the asked ids, or of everything with the given verdict."""
        if ids is None:
            return [i for i, c in enumerate(self.candidates) if c.verdict == verdict]
        if not ids:
            raise GlitchLensError("The list of item numbers is empty. Leave it out to use the default choice.")
        bad = [i for i in ids if not 1 <= i <= len(self.candidates)]
        if bad:
            top = len(self.candidates)
            raise GlitchLensError(f"There is no item #{bad[0]}. " + (f"This video has items #1 to #{top}." if top else "Nothing was found in this video."))
        return sorted({i - 1 for i in ids})


_cache: OrderedDict[tuple[str, int, int], Scan] = OrderedDict()
_lock = threading.Lock()


def _guard[**P, T](work: Callable[P, T]) -> Callable[P, T]:
    """Running out of memory shows up in several shapes; callers get one."""

    @wraps(work)
    def run(*args: P.args, **kwargs: P.kwargs) -> T:
        try:
            return work(*args, **kwargs)
        except (MemoryError, cv2.error) as e:
            if isinstance(e, cv2.error) and "memory" not in str(e).lower():
                raise
            raise OutOfMemory("This computer ran out of memory. Close other programs and try again.") from e

    return run


@_guard
def scan(path: str | Path) -> Scan:
    """Measure and judge a video. The last few results are kept while the program runs."""
    if "\0" in str(path):
        raise GlitchLensError("The path contains an invalid character.")
    p = Path(path).expanduser()
    key = None
    # is_file() would already contact another computer for a network path, so check that first
    if not media.is_remote(path) and p.is_file():
        st = p.stat()
        key = (str(p.resolve()), st.st_mtime_ns, st.st_size)
    if known := _cache.get(key) if key else None:
        return known
    while not _lock.acquire(timeout=0.2):  # one scan at a time, to keep memory low
        check_stop()
    try:
        if key and key in _cache:
            _cache.move_to_end(key)
            return _cache[key]
        s = media.read(str(path) if key is None else p)
        cands, rhythm = detect(s)
        judge(cands, s, rhythm)
        out = Scan(s, cands, rhythm)
        if key:
            _cache[key] = out
            while len(_cache) > 4:
                _cache.popitem(last=False)
        return out
    finally:
        _lock.release()


@_guard
def look(path: str | Path, ids: Sequence[int] | None = None, budget: int = 1200) -> tuple[str, np.ndarray | None]:
    """Text evidence, and one picture, for the unsure cases or for the given ids."""
    s = scan(path)
    chosen = s.pick(ids, "unsure")
    if not chosen:
        return "Nothing is unsure in this video. Give ids to look at particular items.", None
    cases = [(i + 1, s.candidates[i]) for i in chosen]
    image, shown = looking.sheet(cases, s.signals, max(200, min(budget, 4000)))
    text = [report.evidence(k, c, s) for k, c in cases if k in shown]
    rest = [k for k, _ in cases if k not in shown]
    if rest:
        text.append("Not shown, ask for them by id: " + ", ".join(f"#{k}" for k in rest[:30]) + (" and more" if len(rest) > 30 else ""))
    text.append("To repair one that is a mistake, call fix with its id.")
    return "\n".join(text), image


@_guard
def fix(path: str | Path, output: str | Path | None = None, ids: Sequence[int] | None = None, overwrite: bool = False,
        stop: Callable[[], bool] = lambda: False) -> tuple[FixResult, list[int]]:  # fmt: skip
    """Repair the mistakes, or the given ids, into a new file."""
    token = stopped.set(stop)
    try:
        s = scan(path)
    finally:
        stopped.reset(token)
    chosen = s.pick(ids, "mistake")
    result = repair(s.signals, [s.candidates[i] for i in chosen], s.rhythm.cuts, output, overwrite, stop)
    return result, [i + 1 for i in chosen]


@_guard
def verify(original: str | Path, repaired: str | Path, ids: Sequence[int] | None = None, budget: int = 1200) -> tuple[Report, np.ndarray | None]:
    """Rescan the repaired file and compare it with the original."""
    a, b = scan(original), scan(repaired)
    chosen = None if ids is None else a.pick(ids, "mistake")
    r = compare(a.signals, a.candidates, b.signals, b.candidates, chosen)
    spots = [(c.index + 1, c) for c in r.checks if c.status in ("pass", "fail")]
    return r, looking.before_after(a.signals, b.signals, spots, max(400, min(budget, 4000)))
