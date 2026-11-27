r"""分析录屏帧：统计每个技能位的 READY / WAIT 文本出现情况。

用法：
    python tools\scan_skills.py runs\20261126_185418_capture --template assets\templates\battle\ready.png
"""

from __future__ import annotations

import argparse
import csv
from pathlib import Path

import cv2
import numpy as np

SLOT_CENTERS = [245, 345, 445, 535, 625]
DIRS = ["host", "m1", "m2"]


def imread(path: Path) -> np.ndarray | None:
    data = np.fromfile(str(path), dtype=np.uint8)
    if data.size == 0:
        return None
    return cv2.imdecode(data, cv2.IMREAD_GRAYSCALE)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("capture")
    ap.add_argument("--template", default="assets/templates/battle/ready.png")
    ap.add_argument("--template2", default=None, help="第二套模板（如 WAIT）")
    ap.add_argument("--threshold", type=float, default=0.72)
    args = ap.parse_args()

    root = Path(args.capture)
    tpl = imread(Path(args.template))
    tpl2 = imread(Path(args.template2)) if args.template2 else None
    th, tw = tpl.shape[:2]

    times: dict[str, dict[int, float]] = {}
    for row in csv.DictReader((root / "index.csv").open(encoding="utf-8")):
        times.setdefault(row["instance"], {})[int(row["frame"])] = float(row["elapsed_s"])

    for inst in DIRS:
        if inst not in times:
            continue
        print(f"===== {inst}")
        frames = sorted(times[inst])
        prev_hits: list[str] = []
        for idx in frames:
            img = imread(root / inst / f"{idx:06d}.jpg")
            if img is None:
                continue
            hits = []
            for si, cx in enumerate(SLOT_CENTERS, start=1):
                roi = img[388:418, cx - 45 : cx + 45]
                if roi.shape[0] < th or roi.shape[1] < tw:
                    continue
                score = float(cv2.matchTemplate(roi, tpl, cv2.TM_CCOEFF_NORMED).max())
                label = f"{si}R" if score >= args.threshold else ""
                if tpl2 is not None and tpl2.shape[0] <= roi.shape[0] and tpl2.shape[1] <= roi.shape[1]:
                    score2 = float(cv2.matchTemplate(roi, tpl2, cv2.TM_CCOEFF_NORMED).max())
                    if score2 >= args.threshold:
                        label = f"{si}W"
                if label:
                    hits.append(label)
            if hits and hits != prev_hits:
                print(f"  {times[inst][idx]:7.1f}s  {' '.join(hits)}")
                prev_hits = hits
            elif not hits:
                prev_hits = []
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
