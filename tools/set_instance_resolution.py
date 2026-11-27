r"""把 MuMu 各实例的分辨率统一成脚本要求的值（默认 960x480 / 220dpi）。

注意：脚本识别用的是 ADB 截图（设备分辨率），**桌面窗口大小无关**；
只有实例内部分辨率不一致时才需要跑这个工具。

用法：
    python tools\set_instance_resolution.py --check          # 只看当前每个实例的分辨率
    python tools\set_instance_resolution.py                  # 改成 960x480/220（不自动重启）
    python tools\set_instance_resolution.py --restart        # 改完自动重启实例使其生效

改完重启后，请重新跑 `run.bat detect` 确认模板能命中。
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from shoumetsu.config import load  # noqa: E402

KEYS = ("resolution_mode", "resolution_width.custom", "resolution_height.custom", "resolution_dpi.custom")


def read_settings(manager: str, vm_index: int) -> dict:
    raw = subprocess.run(
        [manager, "setting", "-v", str(vm_index), "--all_writable"],
        capture_output=True,
    ).stdout.decode("utf-8", errors="replace")
    try:
        return json.loads(raw)
    except Exception:
        return {}


def current_res(settings: dict) -> tuple[str, str, str, str]:
    return (
        settings.get("resolution_mode", "?"),
        settings.get("resolution_width.custom", "?"),
        settings.get("resolution_height.custom", "?"),
        settings.get("resolution_dpi.custom", "?"),
    )


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", default=str(ROOT / "config.toml"))
    ap.add_argument("--width", type=int, default=960)
    ap.add_argument("--height", type=int, default=480)
    ap.add_argument("--dpi", type=int, default=220)
    ap.add_argument("--check", action="store_true", help="只查看，不修改")
    ap.add_argument("--restart", action="store_true", help="修改后重启实例")
    args = ap.parse_args()

    cfg = load(args.config)
    if not cfg.manager:
        print("config.toml 里没有配置 [adb] manager")
        return 2

    print(f"目标分辨率：{args.width}x{args.height} / {args.dpi}dpi（custom）")
    changed = []
    for inst in cfg.instances:
        settings = read_settings(cfg.manager, inst.vm_index)
        if not settings:
            print(f"[{inst.name}] vm_index={inst.vm_index} 读取设置失败（检查 manager 路径/实例是否在运行）")
            continue
        mode, w, h, dpi = current_res(settings)
        print(f"[{inst.name}] vm_index={inst.vm_index} 当前：mode={mode} {w}x{h} / {dpi}dpi")
        if args.check:
            continue
        if str(int(float(w))) == str(args.width) and str(int(float(h))) == str(args.height):
            print(f"[{inst.name}] 已是目标分辨率，跳过")
            continue
        cmd = [cfg.manager, "setting", "-v", str(inst.vm_index), "-k", KEYS[0], "-val", "custom"]
        cmd += ["-k", KEYS[1], "-val", str(args.width)]
        cmd += ["-k", KEYS[2], "-val", str(args.height)]
        cmd += ["-k", KEYS[3], "-val", str(args.dpi)]
        proc = subprocess.run(cmd, capture_output=True)
        out = (proc.stdout + proc.stderr).decode("utf-8", errors="replace").strip()
        print(f"[{inst.name}] 写入结果: {out[:120] or 'ok'}")
        changed.append(inst)

    if args.restart and changed:
        for inst in changed:
            print(f"[{inst.name}] 重启实例使其生效...")
            subprocess.run([cfg.manager, "control", "-v", str(inst.vm_index), "restart"], capture_output=True)
            time.sleep(5)
        print("已提交重启请求，建议等 30~60 秒后再执行 run.bat detect")
    elif changed:
        print("设置已写入，但需要重启实例才会生效（加 --restart 或手动重启模拟器）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
