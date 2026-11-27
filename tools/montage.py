r"""把连续帧拼成带编号的缩略图墙，便于快速定位阶段。

用法：
    python tools\montage.py --dir runs\xxx\host --step 8 --cols 6 --out runs\xxx\host_sheet.png
"""

from __future__ import annotations

import argparse
from pathlib import Path

import cv2
import numpy as np


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", required=True)
    ap.add_argument("--step", type=int, default=8)
    ap.add_argument("--cols", type=int, default=6)
    ap.add_argument("--scale", type=float, default=0.333)
    ap.add_argument("--out", default=None)
    args = ap.parse_args()

    files = sorted(Path(args.dir).glob("*.jpg"))
    selected = files[:: max(args.step, 1)]
    if not selected:
        print("没有帧")
        return 1

    probe = cv2.imdecode(np.fromfile(str(selected[0]), np.uint8), cv2.IMREAD_COLOR)
    h, w = probe.shape[:2]
    tw, th = int(w * args.scale), int(h * args.scale)
    rows = (len(selected) + args.cols - 1) // args.cols
    sheet = np.zeros((rows * (th + 18), args.cols * tw, 3), np.uint8)

    for i, f in enumerate(selected):
        img = cv2.imdecode(np.fromfile(str(f), np.uint8), cv2.IMREAD_COLOR)
        if img is None:
            continue
        img = cv2.resize(img, (tw, th), interpolation=cv2.INTER_AREA)
        r, c = divmod(i, args.cols)
        y, x = r * (th + 18), c * tw
        sheet[y : y + th, x : x + tw] = img
        label = f.name.replace(".jpg", "")
        cv2.putText(sheet, label, (x + 4, y + th + 13), cv2.FONT_HERSHEY_SIMPLEX, 0.45, (255, 255, 255), 1)

    out = Path(args.out) if args.out else Path(args.dir) / "sheet.png"
    ok, buf = cv2.imencode(".png", sheet)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_bytes(buf.tobytes())
    print(f"{out}  帧数={len(selected)} 尺寸={sheet.shape[1]}x{sheet.shape[0]}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
