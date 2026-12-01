"""命令行入口：snap / detect / watch。"""

from __future__ import annotations

import argparse
import time

from .artifacts import RunDir
from .config import load
from .device import AdbError, Device
from .vision import Matcher


def _devices(cfg):
    return [Device(i.name, i.serial, cfg.adb_executable) for i in cfg.instances]


def cmd_snap(cfg, args) -> int:
    rd = RunDir(cfg.artifact_dir, "snap")
    ok = True
    for dev in _devices(cfg):
        try:
            if not dev.is_online() and not dev.connect():
                print(f"[{dev.name}] 离线")
                ok = False
                continue
            img = dev.screenshot()
            path = rd.save_screen(dev.name, img)
            print(f"[{dev.name}] {img.shape[1]}x{img.shape[0]} -> {path}")
        except AdbError as exc:
            print(f"[{dev.name}] {exc}")
            ok = False
    print(f"产物目录: {rd.dir}")
    return 0 if ok else 1


def cmd_detect(cfg, args) -> int:
    matcher = Matcher(cfg)
    if matcher.missing:
        print("缺少模板:", *matcher.missing, sep="\n  ")
    for dev in _devices(cfg):
        if not dev.is_online() and not dev.connect():
            print(f"[{dev.name}] 离线")
            continue
        img = dev.screenshot()
        results = matcher.evaluate(img)
        print(f"[{dev.name}] {img.shape[1]}x{img.shape[0]}")
        for name, res in sorted(results.items(), key=lambda kv: -kv[1].score):
            flag = "命中" if res.ok else "    "
            print(f"  {flag} {name:<14} {res.score:.3f} @ {res.center}")
    return 0


def cmd_watch(cfg, args) -> int:
    """持续打印三个实例的识别结果，用于人工观察状态切换。"""
    matcher = Matcher(cfg)
    devices = _devices(cfg)
    for dev in devices:
        dev.connect()
    interval = float(args.interval)
    print("观察中，Ctrl+C 结束")
    try:
        while True:
            line = [time.strftime("%H:%M:%S")]
            for dev in devices:
                try:
                    img = dev.screenshot()
                except AdbError as exc:
                    line.append(f"{dev.name}=离线")
                    continue
                name, res = matcher.best(img)
                line.append(f"{dev.name}={name or '-'}({res.score:.2f})" if res else f"{dev.name}=-")
            print("  ".join(line), flush=True)
            time.sleep(interval)
    except KeyboardInterrupt:
        return 0
    return 0


def cmd_windowmap(cfg, args) -> int:
    import ctypes
    import json
    import subprocess
    from ctypes import wintypes

    class RECT(ctypes.Structure):
        _fields_ = [
            ("left", ctypes.c_long),
            ("top", ctypes.c_long),
            ("right", ctypes.c_long),
            ("bottom", ctypes.c_long),
        ]

    user32 = ctypes.windll.user32
    rows = []
    for inst in cfg.instances:
        try:
            raw = subprocess.run(
                [cfg.manager, "info", "-v", str(inst.vm_index)],
                capture_output=True,
            ).stdout.decode("utf-8", errors="replace")
            info = json.loads(raw)
        except Exception:
            print(f"[{inst.name}] 读取实例信息失败（检查 manager 路径与实例是否运行）")
            continue
        rect = None
        hwnd = 0
        try:
            hwnd = int(info.get("main_wnd", "0"), 16)
            rect = RECT()
            user32.GetWindowRect(wintypes.HWND(hwnd), ctypes.byref(rect))
        except Exception:
            rect = None
        minimized = bool(rect and rect.left <= -30000)
        if rect and minimized:
            pos = "位置=最小化（-32000,-32000 是假坐标）"
        elif rect:
            pos = f"位置=({rect.left},{rect.top}) 大小={rect.right - rect.left}x{rect.bottom - rect.top}"
        else:
            pos = "位置未知"
        print(f"[{inst.name}] vm_index={inst.vm_index} port={info.get('adb_port')} serial={inst.serial} {pos}")
        rows.append((inst, info, rect, hwnd))
    if rows:
        print("\n按窗口位置排序（左上 -> 右下）：")
        ordered = sorted(rows, key=lambda r: ((r[2].top if r[2] else 0), (r[2].left if r[2] else 0)))
        for rank, (inst, info, _rect, _hwnd) in enumerate(ordered, 1):
            print(f"  {rank}. {inst.name}  vm_index={inst.vm_index}  port={info.get('adb_port')}")

    if not (args.restore or args.arrange):
        return 0

    SW_RESTORE = 9
    SWP_NOZORDER = 0x0004
    screen_w = user32.GetSystemMetrics(0)
    screen_h = user32.GetSystemMetrics(1)
    for inst, _info, _rect, hwnd in rows:
        if not hwnd:
            continue
        user32.ShowWindow(wintypes.HWND(hwnd), SW_RESTORE)
    if args.arrange and rows:
        cols = max(1, min(args.cols, len(rows)))
        rows_n = (len(rows) + cols - 1) // cols
        gap = 8
        w = max(320, (screen_w - gap * (cols + 1)) // cols)
        h = max(240, (screen_h - gap * (rows_n + 1)) // rows_n)
        # 三个实例默认摆成：左上 / 左下 / 右下（与常见三开布局一致）
        layout = [(0, 0), (1, 0), (1, 1)] if (len(rows) == 3 and cols == 2) else None
        for idx, (inst, _info, _rect, hwnd) in enumerate(rows):
            if not hwnd:
                continue
            if layout:
                col, row = layout[idx]
            else:
                col = idx // rows_n
                row = idx % rows_n
            x = gap + col * (w + gap)
            y = gap + row * (h + gap)
            user32.SetWindowPos(wintypes.HWND(hwnd), 0, x, y, w, h, SWP_NOZORDER)
            print(f"[{inst.name}] 已排列到 ({x},{y}) 大小 {w}x{h}")
    elif args.restore:
        print("已请求还原所有实例窗口")
    return 0


RES_KEYS = (
    "resolution_mode",
    "resolution_width.custom",
    "resolution_height.custom",
    "resolution_dpi.custom",
)


def _read_mumu_settings(manager: str, vm_index: int) -> dict:
    import json
    import subprocess

    raw = subprocess.run(
        [manager, "setting", "-v", str(vm_index), "--all_writable"],
        capture_output=True,
    ).stdout.decode("utf-8", errors="replace")
    try:
        return json.loads(raw)
    except Exception:
        return {}


def cmd_resolution(cfg, args) -> int:
    import subprocess
    import time

    changed = []
    print(f"目标分辨率：{args.width}x{args.height} / {args.dpi}dpi")
    for inst in cfg.instances:
        settings = _read_mumu_settings(cfg.manager, inst.vm_index)
        if not settings:
            print(f"[{inst.name}] 读取设置失败（检查 manager 路径/实例状态）")
            continue
        w = settings.get("resolution_width.custom", "?")
        h = settings.get("resolution_height.custom", "?")
        dpi = settings.get("resolution_dpi.custom", "?")
        print(f"[{inst.name}] vm_index={inst.vm_index} 当前 {w}x{h} / {dpi}dpi")
        if args.check:
            continue
        try:
            same = int(float(w)) == args.width and int(float(h)) == args.height
        except Exception:
            same = False
        if same:
            print(f"[{inst.name}] 已是目标分辨率，跳过")
            continue
        cmd = [cfg.manager, "setting", "-v", str(inst.vm_index), "-k", RES_KEYS[0], "-val", "custom"]
        cmd += ["-k", RES_KEYS[1], "-val", str(args.width)]
        cmd += ["-k", RES_KEYS[2], "-val", str(args.height)]
        cmd += ["-k", RES_KEYS[3], "-val", str(args.dpi)]
        proc = subprocess.run(cmd, capture_output=True)
        out = (proc.stdout + proc.stderr).decode("utf-8", errors="replace").strip()
        print(f"[{inst.name}] 写入: {out[:100] or 'ok'}")
        changed.append(inst)
    if args.restart and changed:
        for inst in changed:
            print(f"[{inst.name}] 重启实例使其生效...")
            subprocess.run([cfg.manager, "control", "-v", str(inst.vm_index), "restart"], capture_output=True)
            time.sleep(5)
        print("已提交重启，建议等 30~60 秒后执行 detect 验证")
    elif changed:
        print("设置已写入，需要重启实例才会生效（加 --restart 或手动重启模拟器）")
    return 0


def cmd_mark(cfg, args) -> int:
    """把三个实例当前画面 + 最近日志尾部存到 runs/marks/<时间>/，便于排查。"""
    from datetime import datetime
    from pathlib import Path

    from .imgio import imwrite

    root = Path(cfg.artifact_dir) / "marks" / datetime.now().strftime("%Y%m%d_%H%M%S")
    root.mkdir(parents=True, exist_ok=True)
    for dev in _devices(cfg):
        try:
            img = dev.screenshot()
            imwrite(root / f"{dev.name}.png", img)
            print(f"[{dev.name}] 截图已保存")
        except Exception as exc:
            print(f"[{dev.name}] 截图失败: {exc}")
    sessions = sorted(Path(cfg.artifact_dir).glob("*_session"), key=lambda p: p.stat().st_mtime)
    if sessions:
        log = sessions[-1] / "app.log"
        if log.exists():
            tail = log.read_text(encoding="utf-8", errors="replace").splitlines()[-400:]
            (root / "app_tail.log").write_text("\n".join(tail), encoding="utf-8")
            print("已附带最近 400 行日志")
    print(f"现场已保存到：{root}")
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="shoumetsu", description="消灭都市三开自动刷本")
    ap.add_argument("--config", default="config.toml")
    sub = ap.add_subparsers(dest="command", required=True)

    sub.add_parser("snap", help="抓取三个实例当前画面")
    sub.add_parser("detect", help="抓图并输出模板匹配得分")
    sub.add_parser("mark", help="记录现场：三个实例截图 + 最近 400 行日志")
    p_map = sub.add_parser("windowmap", help="列出三个实例的端口与窗口位置")
    p_map.add_argument("--restore", action="store_true", help="还原被最小化的实例窗口")
    p_map.add_argument("--arrange", action="store_true", help="自动平铺排列三个窗口")
    p_map.add_argument("--cols", type=int, default=2, help="平铺列数（默认 2）")

    p_watch = sub.add_parser("watch", help="持续观察识别结果")
    p_watch.add_argument("--interval", default=2.0)

    p_res = sub.add_parser("resolution", help="把实例分辨率统一为 960x480")
    p_res.add_argument("--check", action="store_true", help="只查看当前分辨率")
    p_res.add_argument("--restart", action="store_true", help="改完自动重启实例")
    p_res.add_argument("--width", type=int, default=960)
    p_res.add_argument("--height", type=int, default=480)
    p_res.add_argument("--dpi", type=int, default=220)

    args = ap.parse_args(argv)
    cfg = load(args.config)

    if args.command == "snap":
        return cmd_snap(cfg, args)
    if args.command == "detect":
        return cmd_detect(cfg, args)
    if args.command == "watch":
        return cmd_watch(cfg, args)
    if args.command == "windowmap":
        return cmd_windowmap(cfg, args)
    if args.command == "resolution":
        return cmd_resolution(cfg, args)
    if args.command == "mark":
        return cmd_mark(cfg, args)
    ap.error("未知命令")
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
