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


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="shoumetsu", description="消灭都市三开自动刷本")
    ap.add_argument("--config", default="config.toml")
    sub = ap.add_subparsers(dest="command", required=True)

    sub.add_parser("snap", help="抓取三个实例当前画面")
    sub.add_parser("detect", help="抓图并输出模板匹配得分")

    p_watch = sub.add_parser("watch", help="持续观察识别结果")
    p_watch.add_argument("--interval", default=2.0)

    args = ap.parse_args(argv)
    cfg = load(args.config)

    if args.command == "snap":
        return cmd_snap(cfg, args)
    if args.command == "detect":
        return cmd_detect(cfg, args)
    if args.command == "watch":
        return cmd_watch(cfg, args)
    ap.error("未知命令")
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
