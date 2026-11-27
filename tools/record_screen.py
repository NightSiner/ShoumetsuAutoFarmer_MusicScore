r"""整屏录制 / 单帧抓取工具（纯 Python，无需 ffmpeg）。

用法（在项目根目录执行）：
    python tools\record_screen.py --out runs\demo            # 一直录，Ctrl+C 停止
    python tools\record_screen.py --out runs\demo --seconds 240
    python tools\record_screen.py --once --out runs\shot.png # 抓一张图

产物：
    <out>/frames/000123.jpg   按顺序保存的画面
    <out>/frames/index.csv    frame,epoch_ms,elapsed_s
    <out>/demo.mp4            可选视频（--mp4 指定路径）
说明：按默认 4 fps 抓图，时间精度 250ms，足够标注技能点击时刻；
      每帧都带时间戳，方便事后把「第几秒点了什么」对齐到录屏。
"""

from __future__ import annotations

import argparse
import csv
import ctypes
import sys
import time
from ctypes import wintypes
from pathlib import Path

import cv2
import numpy as np

SRCCOPY = 0x00CC0020
DIB_RGB_COLORS = 0


class BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [
        ("biSize", wintypes.DWORD),
        ("biWidth", wintypes.LONG),
        ("biHeight", wintypes.LONG),
        ("biPlanes", wintypes.WORD),
        ("biBitCount", wintypes.WORD),
        ("biCompression", wintypes.DWORD),
        ("biSizeImage", wintypes.DWORD),
        ("biXPelsPerMeter", wintypes.LONG),
        ("biYPelsPerMeter", wintypes.LONG),
        ("biClrUsed", wintypes.DWORD),
        ("biClrImportant", wintypes.DWORD),
    ]


class BITMAPINFO(ctypes.Structure):
    _fields_ = [("bmiHeader", BITMAPINFOHEADER), ("bmiColors", wintypes.DWORD * 3)]


user32 = ctypes.windll.user32
gdi32 = ctypes.windll.gdi32


def enable_dpi_awareness() -> None:
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except Exception:
        try:
            user32.SetProcessDPIAware()
        except Exception:
            pass


def screen_size() -> tuple[int, int]:
    return int(user32.GetSystemMetrics(0)), int(user32.GetSystemMetrics(1))


def grab(rect: tuple[int, int, int, int] | None = None) -> np.ndarray:
    """抓取屏幕，返回 BGR ndarray。rect=(x, y, w, h)，默认整屏。"""
    if rect is None:
        w, h = screen_size()
        x, y = 0, 0
    else:
        x, y, w, h = rect

    hdc = user32.GetDC(0)
    if not hdc:
        raise OSError("GetDC 失败")
    memdc = gdi32.CreateCompatibleDC(hdc)
    bmp = gdi32.CreateCompatibleBitmap(hdc, w, h)
    old = gdi32.SelectObject(memdc, bmp)
    ok = gdi32.BitBlt(memdc, 0, 0, w, h, hdc, x, y, SRCCOPY)
    if not ok:
        gdi32.DeleteObject(bmp)
        gdi32.DeleteDC(memdc)
        user32.ReleaseDC(0, hdc)
        raise OSError("BitBlt 失败")

    bi = BITMAPINFO()
    bi.bmiHeader.biSize = ctypes.sizeof(BITMAPINFOHEADER)
    bi.bmiHeader.biWidth = w
    bi.bmiHeader.biHeight = -h  # 负数 = 自上而下
    bi.bmiHeader.biPlanes = 1
    bi.bmiHeader.biBitCount = 32
    bi.bmiHeader.biCompression = 0
    buf = ctypes.create_string_buffer(w * h * 4)
    gdi32.GetDIBits(memdc, bmp, 0, h, buf, ctypes.byref(bi), DIB_RGB_COLORS)

    gdi32.SelectObject(memdc, old)
    gdi32.DeleteObject(bmp)
    gdi32.DeleteDC(memdc)
    user32.ReleaseDC(0, hdc)

    arr = np.frombuffer(buf, dtype=np.uint8).reshape(h, w, 4)
    return np.ascontiguousarray(arr[:, :, :3])


def main() -> int:
    ap = argparse.ArgumentParser(description="整屏录制/抓图（无 ffmpeg 依赖）")
    ap.add_argument("--out", required=True, help="输出目录，或配合 --once 作为文件路径")
    ap.add_argument("--fps", type=float, default=3.0, help="抓图帧率，默认 3")
    ap.add_argument("--seconds", type=float, default=0, help="录制时长，0=直到 Ctrl+C")
    ap.add_argument("--mp4", default=None, help="额外合成视频的路径（可选）")
    ap.add_argument("--once", action="store_true", help="只抓一张图到 --out")
    ap.add_argument("--scale", type=float, default=1.0, help="缩放比例，默认 1.0")
    args = ap.parse_args()

    enable_dpi_awareness()
    w, h = screen_size()

    if args.once:
        path = Path(args.out)
        if path.suffix.lower() not in (".png", ".jpg", ".jpeg"):
            path = path / "shot.png"
        path.parent.mkdir(parents=True, exist_ok=True)
        img = grab()
        ok, enc = cv2.imencode(path.suffix, img)
        if not ok:
            print("编码失败", file=sys.stderr)
            return 1
        path.write_bytes(enc.tobytes())
        print(f"已保存 {path} ({w}x{h})")
        return 0

    out = Path(args.out)
    frames_dir = out / "frames"
    frames_dir.mkdir(parents=True, exist_ok=True)
    index_path = frames_dir / "index.csv"

    if args.scale != 1.0:
        w, h = int(w * args.scale), int(h * args.scale)

    writer = None
    if args.mp4:
        Path(args.mp4).parent.mkdir(parents=True, exist_ok=True)
        fourcc = cv2.VideoWriter_fourcc(*"mp4v")
        writer = cv2.VideoWriter(args.mp4, fourcc, max(args.fps, 1.0), (w, h))
        if not writer.isOpened():
            print("警告：VideoWriter 打开失败，仅保存图片", file=sys.stderr)
            writer = None

    interval = 1.0 / max(args.fps, 0.1)
    t0 = time.time()
    n = 0
    print(f"录制中：{w}x{h} @ {args.fps}fps -> {frames_dir}  (Ctrl+C 停止)")
    with index_path.open("w", newline="", encoding="utf-8") as fh:
        wr = csv.writer(fh)
        wr.writerow(["frame", "epoch_ms", "elapsed_s"])
        try:
            while True:
                loop_start = time.time()
                if args.seconds and loop_start - t0 >= args.seconds:
                    break
                img = grab()
                if args.scale != 1.0:
                    img = cv2.resize(img, (w, h), interpolation=cv2.INTER_AREA)
                name = f"{n:06d}.jpg"
                ok_enc, enc = cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, 80])
                if ok_enc:
                    (frames_dir / name).write_bytes(enc.tobytes())
                wr.writerow([n, int(loop_start * 1000), round(loop_start - t0, 3)])
                if writer is not None:
                    writer.write(img)
                n += 1
                if n % max(int(args.fps), 1) == 0:
                    print(f"  {n} 帧 / {loop_start - t0:.1f}s")
                sleep = interval - (time.time() - loop_start)
                if sleep > 0:
                    time.sleep(sleep)
        except KeyboardInterrupt:
            print("\n已停止")
        finally:
            fh.flush()
            if writer is not None:
                writer.release()

    print(f"完成：{n} 帧，索引 {index_path}")
    if args.mp4 and writer is not None:
        print(f"视频 {args.mp4}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
