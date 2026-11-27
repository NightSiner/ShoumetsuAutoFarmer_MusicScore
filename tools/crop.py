r"""从截图裁剪界面模板。

用法：
    python tools\crop.py --src runs\probe\emulator-5554.png --rect 395,8,165,40 --out assets\templates\coop\title.png
    python tools\crop.py --src shot.png --rect 395,8,165,40 --out t.png --preview 4   # 同时输出 4 倍放大图
"""

from __future__ import annotations

import argparse
from pathlib import Path

import cv2
import numpy as np


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--src", required=True)
    ap.add_argument("--rect", required=True, help="x,y,w,h")
    ap.add_argument("--out", required=True)
    ap.add_argument("--preview", type=float, default=0.0, help="额外保存放大图，便于肉眼确认")
    args = ap.parse_args()

    img = cv2.imdecode(np.fromfile(args.src, dtype=np.uint8), cv2.IMREAD_COLOR)
    if img is None:
        print(f"读不到截图: {args.src}")
        return 1
    x, y, w, h = (int(v) for v in args.rect.split(","))
    crop = img[y : y + h, x : x + w]
    if crop.size == 0:
        print("裁剪区域为空，检查 rect 是否超出图像")
        return 1

    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    ok, buf = cv2.imencode(out.suffix or ".png", crop)
    out.write_bytes(buf.tobytes())

    # 自匹配得分（应为 1.0），用于确认模板可用
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    tpl = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY)
    res = cv2.matchTemplate(gray, tpl, cv2.TM_CCOEFF_NORMED)
    _, score, _, loc = cv2.minMaxLoc(res)
    print(f"已保存 {out} ({w}x{h}) 自匹配={score:.3f} @ {loc}")

    if args.preview > 0:
        big = cv2.resize(crop, (w * int(args.preview), h * int(args.preview)), interpolation=cv2.INTER_NEAREST)
        preview_path = out.with_name(out.stem + "_preview.png")
        ok2, buf2 = cv2.imencode(".png", big)
        preview_path.write_bytes(buf2.tobytes())
        print(f"放大图 {preview_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
