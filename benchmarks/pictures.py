"""Pictures for the README and website, taken from the demo video and its repaired copy.

    python benchmarks/demo.py
    glitchlens fix media/demo/dweebs_broken.mp4 -o media/demo/dweebs_fixed.mp4 --ids 2,4,5,6,9
    python benchmarks/pictures.py

Frames: The Daily Dweebs, (c) 2017 Blender Animation Studio, CC BY 4.0. Changed: scaled down.
"""

from __future__ import annotations

import av
import cv2
import numpy as np
from common import ROOT

DEMO = ROOT / "media" / "demo"
WANT = range(208, 213)  # the stray frame is number 210, at 8.75 s


def frames(name: str) -> list[np.ndarray]:
    with av.open(DEMO / name) as c:
        out = [f.to_ndarray(format="bgr24") for i, f in zip(range(max(WANT) + 1), c.decode(video=0), strict=False) if i in WANT]
    return out


def label(im: np.ndarray, text: str, x: int, y: int, col: tuple[int, int, int]) -> None:
    cv2.putText(im, text, (x, y), cv2.FONT_HERSHEY_DUPLEX, 0.7, col, 1, cv2.LINE_AA)


def main() -> None:
    web, docs = ROOT / "site" / "img", ROOT / "docs" / "img"
    web.mkdir(parents=True, exist_ok=True)
    docs.mkdir(parents=True, exist_ok=True)
    sets = {"before": frames("dweebs_broken.mp4"), "after": frames("dweebs_fixed.mp4")}
    for word, fs in sets.items():
        for k, f in enumerate(fs):
            cv2.imwrite(str(web / f"{word}-{k}.webp"), cv2.resize(f, (640, 360), interpolation=cv2.INTER_AREA), [cv2.IMWRITE_WEBP_QUALITY, 78])
    w, h, gap, head = 480, 270, 6, 34
    im = np.full((2 * (h + head) + gap, 3 * w + 2 * gap, 3), 255, np.uint8)
    for row, (word, col) in enumerate((("before", (38, 38, 215)), ("after", (60, 130, 20)))):
        y = row * (h + head + gap)
        label(im, {"before": "Before: one frame from another scene", "after": "After: glitchlens fix, checked by glitchlens verify"}[word], 4, y + 24, col)
        for k in range(3):
            x = k * (w + gap)
            im[y + head : y + head + h, x : x + w] = cv2.resize(sets[word][k + 1], (w, h), interpolation=cv2.INTER_AREA)
            if k == 1:
                cv2.rectangle(im, (x + 1, y + head + 1), (x + w - 2, y + head + h - 2), col, 3)
            cv2.putText(im, f"{(WANT[k + 1]) / 24:.2f} s", (x + 10, y + head + 26), cv2.FONT_HERSHEY_DUPLEX, 0.6, (255, 255, 255), 1, cv2.LINE_AA)
    cv2.imwrite(str(docs / "before-after.jpg"), im, [cv2.IMWRITE_JPEG_QUALITY, 88])
    for name in ("look", "verify"):
        (docs / f"{name}.jpg").write_bytes((DEMO / f"{name}.jpg").read_bytes())


if __name__ == "__main__":
    main()
