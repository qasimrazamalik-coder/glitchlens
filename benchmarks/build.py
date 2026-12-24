"""Build benchmark clips: real footage with planted mistakes and planted style edits.

python benchmarks/build.py split          choose dev and test sources (once, seeded, by creator)
python benchmarks/build.py make dev|test  write clips and labels to media/bench/<split>
python benchmarks/build.py make extra     more clips from the dev sources, for training only
python benchmarks/build.py freeze         store the hashes of the test clips and labels

Every source gives four clips from different parts of the video:
  0 untouched, 1 mistakes, 2 mistakes and style edits, 3 style edits only.
Mistakes fall at random times. Style edits follow the beat or a cut, as an editor would place them.
"""

from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path
from typing import Any

import av
import numpy as np

HERE = Path(__file__).parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT / "src"))
from glitchlens.media import RATE, decode_frames, probe  # noqa: E402
from glitchlens.rhythm import track_beats  # noqa: E402

SECONDS = 20.0
WIDTH = 640
SEED = "glitchlens-2026"


def rng(*key: object) -> np.random.Generator:
    return np.random.default_rng(int(hashlib.sha256("|".join(map(str, (SEED, *key))).encode()).hexdigest()[:12], 16))


def split() -> None:
    """Half of the creators of each genre go to the test set. Decided without looking at results."""
    recs = [r for r in json.loads((HERE / "sources.json").read_text("utf8")) if "error" not in r]
    out: dict[str, str] = {}
    r = rng("split")
    by_genre: dict[str, list[str]] = {}
    for x in recs:
        by_genre.setdefault(x["genre"], [])
        if x["group"] not in by_genre[x["genre"]]:
            by_genre[x["genre"]].append(x["group"])
    carry = 0
    for _, groups in sorted(by_genre.items()):
        todo = [g for g in sorted(groups) if g not in out]
        r.shuffle(todo)
        k = (len(todo) + 1 + carry) // 2 if len(todo) % 2 else len(todo) // 2
        carry = -carry if len(todo) % 2 and carry else (0 if len(todo) % 2 == 0 else -1)
        for i, g in enumerate(todo):
            out[g] = "test" if i < k else "dev"
    table = {x["id"]: out[x["group"]] for x in recs}
    (HERE / "split.json").write_text(json.dumps(table, indent=1), "utf8")
    print({k: sum(v == k for v in table.values()) for k in ("dev", "test")})


class Work:
    """One 20 second part of a source as disk-backed YUV frames, so memory use stays small."""

    def __init__(self, src: Path, start: float, tmp: Path) -> None:
        i = probe(src)
        k = min(1.0, WIDTH / max(i.width, i.height))
        self.w, self.h = round(i.width * k / 4) * 4, round(i.height * k / 4) * 4
        self.fps = i.fps
        self.size = self.w * self.h * 3 // 2
        n = 0
        first = None
        with av.open(src) as c, tmp.open("wb") as out:
            v = c.streams.video[0]
            v.codec_context.thread_type, v.codec_context.thread_count = "AUTO", 4
            if start > 1:
                c.seek(int(start * 1e6), backward=True)
            for f in decode_frames(c, v, []):
                if f.time is None or f.time < start:
                    continue
                first = f.time if first is None else first
                if f.time - first >= SECONDS or n >= SECONDS * 61:
                    break
                g = f.reformat(width=self.w, height=self.h, format="yuv420p", interpolation="AREA")
                out.write(g.to_ndarray().tobytes())
                n += 1
        self.n = n
        self.start = first or 0.0
        self.y = np.memmap(tmp, np.uint8, "r", shape=(n, self.h * 3 // 2, self.w)) if n else np.zeros((0, 2, 2), np.uint8)
        self.sound = self._sound(src) if i.has_audio else None

    def _sound(self, src: Path) -> np.ndarray | None:
        want = int(self.n / self.fps * RATE)
        out = np.zeros((want, 2), np.float32)
        rs = av.AudioResampler(format="fltp", layout="stereo", rate=RATE)
        got = 0
        with av.open(src) as c:
            a = c.streams.audio[0]
            if self.start > 2:
                c.seek(int((self.start - 1) * 1e6), backward=True)
            for f in decode_frames(c, a, []):
                if f.time is None:
                    continue
                at = int((f.time - self.start) * RATE)
                f.pts = None
                for q in rs.resample(f):
                    x = q.to_ndarray().T
                    lo, hi = max(0, at), min(want, at + len(x))
                    if hi > lo:
                        out[lo:hi] = x[lo - at : hi - at]
                        got += hi - lo
                    at += len(x)
                if at > want:
                    break
        return out if got > want // 2 and np.abs(out).max() > 0.01 else None

    def luma(self, i: int) -> np.ndarray:
        """Small grey copy (full range) used only for the visibility rules."""
        a = np.asarray(self.y[i][: self.h]).astype(np.float32)
        q = max(1, max(self.w, self.h) // 120)
        a = a[: self.h // q * q, : self.w // q * q].reshape(self.h // q, q, self.w // q, q).mean((1, 3))
        return np.clip((a - 16) * 255 / 219, 0, 255)


def scale(f: np.ndarray, h: int, g: float) -> np.ndarray:
    a = f.astype(np.float32)
    a[:h] = (a[:h] - 16) * g + 16
    a[h:] = (a[h:] - 128) * g + 128
    return np.clip(a, 16, 240).astype(np.uint8)


def solid(f: np.ndarray, h: int, level: int) -> np.ndarray:
    a = np.full_like(f, 128)
    a[:h] = level
    return a


def corrupt(f: np.ndarray, h: int, r: np.random.Generator) -> np.ndarray:
    """Damaged slices: horizontal bands displaced or lost, as after a decoding error."""
    a = f.copy()
    w = f.shape[1]
    top = int(r.integers(0, h // 2)) // 16 * 16
    tall = max(32, int(h * r.uniform(0.25, 0.5))) // 16 * 16
    for y in range(top, min(h, top + tall), 16):
        if r.random() < 0.75:
            a[y : y + 16] = np.roll(a[y : y + 16], int(r.integers(w // 6, w // 2)), 1)
        else:
            a[y : y + 16] = int(r.integers(30, 200))
    return a


def rgb_split(f: np.ndarray, h: int, px: int) -> np.ndarray:
    a = f.copy()
    a[:h] = np.roll(a[:h], px, 1)
    a[h:] = np.roll(a[h:], -px, 1)
    for y in range(0, h, 48):
        a[y : y + 12] = np.roll(a[y : y + 12], px * 3, 1)
    return a


class Plan:
    """Edits by output frame. order[i] says which input frame is shown; ops[i] changes it."""

    def __init__(self, w: Work, r: np.random.Generator) -> None:
        self.w, self.r = w, r
        self.order = np.arange(w.n)
        self.ops: dict[int, Any] = {}
        self.sound = None if w.sound is None else w.sound.copy()
        self.used = np.zeros(w.n, bool)
        self.used[:8] = self.used[-8:] = True
        self.sused = np.zeros(int(w.n / w.fps * 100) + 200, bool)
        self.events: list[dict[str, Any]] = []
        self.med = np.array([np.abs(w.luma(i) - w.luma(i - 1)).mean() if i else 0 for i in range(w.n)])

    def room(self, ln: int, near: list[int] | None = None) -> int | None:
        r = self.r
        for _ in range(80):
            a = int(r.choice(near)) if near else int(r.integers(8, max(9, self.w.n - ln - 8)))
            if a >= 8 and a + ln < self.w.n - 8 and not self.used[max(0, a - 8) : a + ln + 8].any():
                self.used[a : a + ln] = True
                return a
        return None

    def log(self, label: str, kind: str, a: float, b: float, **more: Any) -> None:
        self.events.append({"label": label, "kind": kind, "start": round(a, 4), "end": round(b, 4), **more})

    # ---- mistakes -------------------------------------------------------------------------
    def mistakes(self) -> None:
        w, r = self.w, self.r
        for kind in ("flicker", "freeze", "black", "glitch", "glitch", "glitch"):
            ln = {"flicker": int(r.integers(14, 45)), "freeze": int(r.integers(4, 13)), "black": int(r.integers(1, 3)), "glitch": 1}[kind]
            a = self.room(ln)
            if a is None:
                continue
            b = a + ln
            # style edits may already have moved frames, so look up what is shown at each place
            orig = [w.luma(int(self.order[i])) for i in (a - 1, a, min(w.n - 1, b))]
            around = float(np.median(self.med[max(1, a - 8) : b + 8]))
            sub = kind
            if kind == "black":
                for i in range(a, b):
                    self.ops[i] = lambda f, h=w.h: solid(f, h, 16)
                strength = float(orig[1].mean())
                visible = strength >= 8
            elif kind == "glitch":
                sub = str(r.choice(["foreign", "corrupt", "disorder"]))
                if sub == "foreign":
                    self.order[a] = int((a + w.n * r.uniform(0.25, 0.75)) % w.n)
                    strength = float(np.abs(w.luma(self.order[a]) - orig[1]).mean())
                elif sub == "disorder":
                    self.order[a] = self.order[max(0, a - int(r.integers(5, 16)))]
                    strength = float(np.abs(w.luma(self.order[a]) - orig[1]).mean())
                else:
                    seed = int(r.integers(1 << 30))
                    self.ops[a] = lambda f, h=w.h, s=seed: corrupt(f, h, np.random.default_rng(s))
                    now = np.asarray(w.y[int(self.order[a])])
                    c = corrupt(now, w.h, np.random.default_rng(seed))[: w.h].astype(np.float32)
                    strength = float(np.abs(c - now[: w.h]).mean())
                visible = strength >= 5 and strength >= 2 * around
            elif kind == "freeze":
                self.order[a:b] = self.order[a - 1]
                strength = float(np.abs(orig[2] - orig[0]).mean())
                visible = strength >= 3 and float(np.median(self.med[a : b + 1])) >= 0.5
            else:
                g = float(r.uniform(0.04, 0.12))
                noisy = r.random() < 0.4
                for k, i in enumerate(range(a, b)):
                    gain = 1 + (float(r.uniform(0.5, 1.3)) if noisy else 1) * (g if k % 2 else -g)
                    self.ops[i] = lambda f, h=w.h, q=gain: scale(f, h, q)
                strength = 100 * g
                visible = float(orig[1].mean()) >= 20
            self.log("mistake", kind, a / w.fps, b / w.fps, sub=sub, visible=bool(visible), strength=round(strength, 2))
        if self.sound is not None:
            self._sound_mistakes()

    def _sound_room(self, sec: float) -> int | None:
        total = len(self.sound) / RATE  # type: ignore[arg-type]
        for _ in range(80):
            t = float(self.r.uniform(0.6, total - sec - 0.6))
            a, b = int(t * 100), int((t + sec) * 100)
            if not self.sused[max(0, a - 30) : b + 30].any():
                self.sused[a:b] = True
                return int(t * RATE)
        return None

    def _sound_mistakes(self) -> None:
        x, r = self.sound, self.r
        assert x is not None
        for kind in ("dropout", "dropout", "clip"):
            sec = float(r.uniform(0.05, 0.25)) if kind == "dropout" else float(r.uniform(0.1, 0.4))
            i = self._sound_room(sec)
            if i is None:
                continue
            j = i + int(sec * RATE)
            side = np.concatenate([x[i - RATE // 5 : i], x[j : j + RATE // 5]])
            level = float(20 * np.log10(np.sqrt((side**2).mean()) + 1e-7))
            pk = float(np.abs(x[i:j]).max())
            if kind == "dropout":
                x[i:j] = 0
                visible = level > -42
                strength = level
            else:
                if pk < 0.02:
                    continue
                before = x[i:j].copy()
                x[i:j] = np.clip(before * (4 / pk), -1, 1)
                gain = 4 / pk
                strength = float(10 * np.log10(((before * gain - x[i:j]) ** 2).mean() / ((x[i:j] ** 2).mean() + 1e-9) + 1e-9))
                visible = strength > -25
            self.log("mistake", kind, i / RATE, j / RATE, sub=kind, visible=bool(visible), strength=round(strength, 2))

    # ---- style ----------------------------------------------------------------------------
    def styles(self) -> None:
        w, r = self.w, self.r
        fps = w.fps
        beats: list[int] = []
        if self.sound is not None:
            m = self.sound.mean(1)
            fr = np.lib.stride_tricks.sliding_window_view(np.pad(m, (512, 512)), 1024)[::480]
            sp = np.log1p(200 * np.abs(np.fft.rfft(fr * np.hanning(1024), axis=1))[:, 1:340:3])
            on = np.r_[0, np.maximum(np.diff(sp, axis=0), 0).mean(1)].astype(np.float32)
            t, strength = track_beats(on)
            if strength > 0.15:
                beats = [round(q * fps) for q in t]
        cuts = [i for i in range(2, w.n - 2) if self.med[i] > 12 and self.med[i] > 4 * np.median(self.med[max(1, i - 8) : i + 9])]
        if len(beats) < 8:  # no pulse: an editor would still work to a regular grid
            step = r.uniform(0.45, 0.7) * fps
            beats = [round(q * step) for q in range(1, int(w.n / step))]
        beat = max(4, int(np.median(np.diff(beats))))
        menu = ["strobe", "hold", "transition", "stutter", "flash", "dip", "break", "strobe", "flash"]
        r.shuffle(menu)
        if self.sound is not None and r.random() < 0.4:
            self.sound = np.tanh(self.sound * float(r.uniform(2.5, 5)) / (np.abs(self.sound).max() + 1e-6)) * 1.02
            self.sound = np.clip(self.sound, -1, 1)
            self.log("style", "clip", 0, w.n / fps, sub="loud_master")
        for name in menu[:6]:
            if name == "break":
                self._break(beats, beat, cuts)
                continue
            ln = {"strobe": beat * int(r.integers(1, 4)), "hold": beat * int(r.integers(1, 3)), "transition": int(r.integers(4, 9)),
                  "stutter": beat, "flash": int(r.integers(1, 3)), "dip": int(r.integers(3, 9))}[name]  # fmt: skip
            use = cuts if cuts and name in ("transition", "dip", "flash") and r.random() < 0.7 else beats
            a = self.room(ln + 1, use)
            if a is None:
                continue
            b = a + ln
            kinds = "glitch"
            if name == "strobe":
                every = int(r.integers(2, 5))
                lvl = int(r.choice([16, 235]))
                for i in range(a, b):
                    if (i - a) % every == 0:
                        self.ops[i] = lambda f, h=w.h, q=lvl: solid(f, h, q)
                kinds = "flicker"
            elif name == "hold":
                self.order[a:b] = a
                kinds = "freeze"
            elif name in ("transition", "flash", "dip") and use is beats:
                # make a hard cut on the beat, then decorate it
                jump = int(w.n * r.uniform(0.25, 0.6))
                self.order[a + ln // 2 :] = (self.order[a + ln // 2 :] + jump) % w.n
            if name == "transition":
                for i in range(a, b):
                    px = int(r.integers(6, 30)) * (1 if r.random() < 0.5 else -1)
                    self.ops[i] = lambda f, h=w.h, q=px: rgb_split(f, h, q)
            elif name == "flash":
                for k, i in enumerate(range(a, b)):
                    self.ops[i] = lambda f, h=w.h, q=k: solid(f, h, 235 - 40 * q)
            elif name == "dip":
                for i in range(a, b):
                    self.ops[i] = lambda f, h=w.h: solid(f, h, 16)
                kinds = "black"
            elif name == "stutter":
                part = max(2, ln // int(r.integers(3, 6)))
                for i in range(a, b):
                    self.order[i] = a + (i - a) % part
                if self.sound is not None:
                    i0, p = int(a / fps * RATE), int(part / fps * RATE)
                    for i in range(i0, min(len(self.sound) - p, int(b / fps * RATE)), p):
                        self.sound[i : i + p] = self.sound[i0 : i0 + p]
            self.log("style", kinds, a / fps, b / fps, sub=name)

    def _break(self, beats: list[int], beat: int, cuts: list[int]) -> None:
        """The music stops for a beat and returns on the next one."""
        if self.sound is None:
            return
        fps = self.w.fps
        r = self.r
        for _ in range(40):
            b = int(r.choice(beats))
            t1, t0 = b / fps, (b - beat * r.choice([0.5, 1])) / fps
            a, e = int(t0 * 100), int(t1 * 100)
            if t0 < 0.7 or t1 > self.w.n / fps - 0.7 or self.sused[max(0, a - 30) : e + 30].any():
                continue
            self.sused[a:e] = True
            i, j = int(t0 * RATE), int(t1 * RATE)
            fade = int(r.uniform(0.002, 0.02) * RATE)
            self.sound[i : i + fade] *= np.linspace(1, 0, fade)[:, None]
            self.sound[i + fade : j] = 0
            self.log("style", "dropout", t0, t1, sub="break")
            return


def write(w: Work, p: Plan, path: Path) -> None:
    from fractions import Fraction

    with av.open(path, "w") as c:
        rate = Fraction(w.fps).limit_denominator(1001)
        v = c.add_stream("libx264", rate=rate, options={"crf": "20", "preset": "veryfast", "threads": "4"})
        v.codec_context.width, v.codec_context.height, v.codec_context.pix_fmt = w.w, w.h, "yuv420p"
        a = c.add_stream("aac", rate=RATE, layout="stereo") if p.sound is not None else None
        if a is not None:
            a.bit_rate = 192000
        for i in range(w.n):
            f = np.asarray(w.y[int(p.order[i])])
            if i in p.ops:
                f = p.ops[i](f)
            fr = av.VideoFrame.from_ndarray(np.ascontiguousarray(f), format="yuv420p")
            fr.pts, fr.time_base = i, 1 / rate
            c.mux(v.encode(fr))
        c.mux(v.encode(None))
        if a is not None and p.sound is not None:
            for k in range(0, len(p.sound), 1024):
                q = np.ascontiguousarray(p.sound[k : k + 1024].T.astype(np.float32))
                fa = av.AudioFrame.from_ndarray(q, format="fltp", layout="stereo")
                fa.sample_rate, fa.pts, fa.time_base = RATE, k, Fraction(1, RATE)
                c.mux(a.encode(fa))
            c.mux(a.encode(None))


def make(which: str) -> None:
    out = ROOT / "media" / "bench" / which
    out.mkdir(parents=True, exist_ok=True)
    table = json.loads((HERE / "split.json").read_text("utf8"))
    recs = {r["id"]: r for r in json.loads((HERE / "sources.json").read_text("utf8")) if "error" not in r}
    labels: list[dict[str, Any]] = []
    tmp = out / "work.yuv"
    for sid in sorted(k for k, v in table.items() if v == ("dev" if which == "extra" else which)):
        src = ROOT / "media" / "src" / recs[sid]["file"]
        dur = probe(src).duration
        for rep in range(4, 16) if which == "extra" else range(4):
            path = out / f"{sid}_{rep}.mp4"
            side = path.with_suffix(".json")  # written last, so an interrupted run can continue
            if side.exists():
                labels.append(json.loads(side.read_text("utf8")))
                continue
            r = rng(sid, rep)
            room = max(0.0, dur - SECONDS - 0.5)
            w = Work(src, float(r.uniform(room * (rep % 4) / 4, room * (rep % 4 + 1) / 4)), tmp)
            if w.n < 90:
                if w.n:
                    w.y._mmap.close()
                print("skip", sid, rep, w.n, "frames")
                continue
            p = Plan(w, r)
            if rep % 4 in (2, 3):
                p.styles()
            if rep % 4 in (1, 2):
                p.mistakes()
            write(w, p, path)
            labels.append({"file": path.name, "source": sid, "genre": recs[sid]["genre"], "rep": rep, "fps": round(w.fps, 3),
                           "seconds": round(w.n / w.fps, 2), "events": sorted(p.events, key=lambda e: e["start"]),
                           "sha256": hashlib.sha256(path.read_bytes()).hexdigest()})  # fmt: skip
            side.write_text(json.dumps(labels[-1]), "utf8")
            w.y._mmap.close()  # Windows keeps the file locked while it is mapped
        print(sid, "done", flush=True)
    tmp.unlink(missing_ok=True)
    (HERE / f"labels_{which}.json").write_text(json.dumps(labels, indent=1), "utf8")
    ev = [e for x in labels for e in x["events"]]
    print(which, len(labels), "clips", sum(e["label"] == "mistake" for e in ev), "mistakes", sum(e["label"] == "style" for e in ev), "style edits")


def freeze() -> None:
    """Store the hashes of the test set. Refuses to replace an existing freeze."""
    path = HERE / "test_hashes.json"
    if path.exists():
        raise SystemExit("the test set is already frozen")
    text = (HERE / "labels_test.json").read_bytes()
    clips = {x["file"]: x["sha256"] for x in json.loads(text)}
    path.write_text(json.dumps({"labels": hashlib.sha256(text).hexdigest(), "clips": clips}, indent=1), "utf8")
    print("frozen", len(clips), "clips")


if __name__ == "__main__":
    {"split": split, "make": lambda: make(sys.argv[2]), "freeze": freeze}[sys.argv[1]]()
