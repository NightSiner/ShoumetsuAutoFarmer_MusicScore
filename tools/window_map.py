r"""列出各实例窗口在桌面上的位置，用于核对「实例编号 / ADB 端口 / 窗口位置」的对应关系。

用法：
    python tools\window_map.py                      # 读取 config.toml 里的 manager 与实例
    python tools\window_map.py --config other.toml
"""

from __future__ import annotations

import argparse
import ctypes
import json
import subprocess
import sys
from ctypes import wintypes
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from shoumetsu.config import load  # noqa: E402

USER32 = ctypes.windll.user32


class RECT(ctypes.Structure):
    _fields_ = [
        ("left", ctypes.c_long),
        ("top", ctypes.c_long),
        ("right", ctypes.c_long),
        ("bottom", ctypes.c_long),
    ]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", default=str(ROOT / "config.toml"))
    args = ap.parse_args()

    cfg = load(args.config)
    if not cfg.manager:
        print("config.toml 里没有配置 [adb] manager")
        return 2

    rows = []
    for inst in cfg.instances:
        raw = subprocess.run(
            [cfg.manager, "info", "-v", str(inst.vm_index)], capture_output=True
        ).stdout.decode("utf-8", errors="replace")
        try:
            info = json.loads(raw)
        except Exception:
            print(f"[{inst.name}] 解析 MuMuManager 输出失败: {raw[:120]}")
            continue
        hwnd = int(info.get("main_wnd", "0"), 16)
        rect = RECT()
        USER32.GetWindowRect(wintypes.HWND(hwnd), ctypes.byref(rect))
        print(
            f"[{inst.name}] vm_index={inst.vm_index} port={info.get('adb_port')} "
            f"serial={inst.serial} 位置=({rect.left},{rect.top}) "
            f"大小={rect.right - rect.left}x{rect.bottom - rect.top}"
        )
        rows.append((inst, info, rect))

    if rows:
        print("\n按窗口位置排序（左上 -> 右下）：")
        for rank, (inst, info, rect) in enumerate(sorted(rows, key=lambda r: (r[2].top, r[2].left)), 1):
            print(f"  {rank}. {inst.name}  vm_index={inst.vm_index}  port={info.get('adb_port')}  ({rect.left},{rect.top})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
