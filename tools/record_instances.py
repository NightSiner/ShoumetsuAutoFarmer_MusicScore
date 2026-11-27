r"""三开逐实例录屏：直接抓每个模拟器的原生画面，比录桌面更清晰。

用法（在项目根目录执行）：
    python tools\record_instances.py                          # 默认 180 秒，2 fps
    python tools\record_instances.py --seconds 300 --fps 3
    python tools\record_instances.py --all-frames             # 不做变化检测，逐帧保存

产物：runs\<时间>_capture\<实例名>\000123.jpg + index.csv（frame, epoch_ms, elapsed_s）
"""

from __future__ import annotations

import argparse
import csv
import sys
import threading
import time
from pathlib import Path

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from shoumetsu.artifacts import RunDir  # noqa: E402
from shoumetsu.config import load  # noqa: E402
from shoumetsu.device import AdbError, Device  # noqa: E402
from shoumetsu.imgio import imwrite  # noqa: E402


def worker(
    dev: Device,
    out_dir: Path,
    stop: threading.Event,
    fps: float,
    change_only: bool,
    started: float,
    rows: list,
    lock: threading.Lock,
) -> None:
    interval = 1.0 / max(fps, 0.1)
    last_small: np.ndarray | None = None
    index = 0
    errors = 0
    while not stop.is_set():
        t0 = time.time()
        try:
            img = dev.screenshot()
            errors = 0
        except AdbError as exc:
            errors += 1
            print(f"[{dev.name}] 截图失败 {errors}: {exc}")
            if errors >= 10:
                print(f"[{dev.name}] 连续失败，停止该实例录制")
                return
            time.sleep(1.0)
            continue
        small = cv2.resize(cv2.cvtColor(img, cv2.COLOR_BGR2GRAY), (160, 80))
        changed = last_small is None or float(np.mean(cv2.absdiff(small, last_small))) >= 0.6
        if changed or not change_only:
            path = out_dir / f"{index:06d}.jpg"
            imwrite(path, img, [cv2.IMWRITE_JPEG_QUALITY, 82])
            with lock:
                rows.append((dev.name, index, int(t0 * 1000), round(t0 - started, 3)))
            index += 1
            last_small = small
        remaining = interval - (time.time() - t0)
        if remaining > 0:
            time.sleep(remaining)


def main() -> int:
    ap = argparse.ArgumentParser(description="逐实例抓帧录制")
    ap.add_argument("--config", default=str(ROOT / "config.toml"))
    ap.add_argument("--seconds", type=float, default=180.0)
    ap.add_argument("--fps", type=float, default=2.0)
    ap.add_argument("--all-frames", action="store_true", help="保存所有帧（默认只存变化帧）")
    ap.add_argument("--out", default=None)
    args = ap.parse_args()

    cfg = load(args.config)
    rd = RunDir(cfg.artifact_dir, "capture")
    root = Path(args.out) if args.out else rd.dir
    root.mkdir(parents=True, exist_ok=True)

    devices = [Device(i.name, i.serial, cfg.adb_executable) for i in cfg.instances]
    for dev in devices:
        if not dev.connect():
            print(f"[{dev.name}] 无法连接 {dev.serial}")

    stop = threading.Event()
    rows: list = []
    lock = threading.Lock()
    started = time.time()

    threads = []
    for dev in devices:
        out_dir = root / dev.name
        out_dir.mkdir(parents=True, exist_ok=True)
        th = threading.Thread(
            target=worker,
            args=(dev, out_dir, stop, args.fps, not args.all_frames, started, rows, lock),
            daemon=True,
        )
        th.start()
        threads.append(th)

    print(f"录制 {args.seconds:.0f}s，{len(devices)} 个实例 -> {root}（Ctrl+C 提前结束）")
    end = started + args.seconds
    try:
        while time.time() < end and any(t.is_alive() for t in threads):
            time.sleep(0.5)
    except KeyboardInterrupt:
        pass
    stop.set()
    for th in threads:
        th.join(timeout=5)

    with (root / "index.csv").open("w", newline="", encoding="utf-8") as fh:
        wr = csv.writer(fh)
        wr.writerow(["instance", "frame", "epoch_ms", "elapsed_s"])
        wr.writerows(rows)

    print(f"完成，共 {len(rows)} 帧 -> {root}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
