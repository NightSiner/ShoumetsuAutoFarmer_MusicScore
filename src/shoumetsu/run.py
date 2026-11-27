"""自动刷本入口：连刷 N 局。

用法：
    python -m shoumetsu.run --runs 1 --dry-run     # 只走建房/加入，不点技能
    python -m shoumetsu.run --runs 20
"""

from __future__ import annotations

import argparse
import os
import sys
import threading
import time
import traceback
from datetime import datetime

from pathlib import Path

from .agent import run_round
from .artifacts import RunDir, write_summary
from .config import load
from .vision import Matcher


class Logger:
    def __init__(self, rd: RunDir) -> None:
        self.rd = rd
        self.path = rd.dir / "app.log"
        self.last_ts = time.time()

    def __call__(self, message: str) -> None:
        self.last_ts = time.time()
        line = f"{datetime.now().strftime('%H:%M:%S')} {message}"
        print(line, flush=True)
        with self.path.open("a", encoding="utf-8") as fh:
            fh.write(line + "\n")


def notify_attention(log, reason: str) -> None:
    """需要人工处理时：写标记文件 + 提示音，方便用户发现。"""
    try:
        marker = Path("runs") / "NEED_ATTENTION.txt"
        marker.parent.mkdir(parents=True, exist_ok=True)
        marker.write_text(f"{datetime.now():%Y-%m-%d %H:%M:%S} {reason}\n", encoding="utf-8")
    except Exception:
        pass
    try:
        import winsound

        winsound.Beep(1200, 600)
    except Exception:
        pass
    log(f"⚠ 需要人工处理：{reason}")


def start_watchdog(log: Logger, stall_s: float = 300) -> None:
    """看门狗：超过 stall_s 秒没有日志就强制退出，交给外层守护脚本重启。"""

    def loop() -> None:
        while True:
            time.sleep(30)
            if time.time() - log.last_ts > stall_s:
                try:
                    print(f"看门狗：{stall_s:.0f} 秒无日志，强制退出以便守护脚本重启", flush=True)
                finally:
                    os._exit(3)

    threading.Thread(target=loop, daemon=True, name="watchdog").start()


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="shoumetsu.run")
    ap.add_argument("--config", default="config.toml")
    ap.add_argument("--runs", type=int, default=1, help="局数；0 = 无限循环")
    ap.add_argument("--dry-run", action="store_true", help="只走建房/加入流程，不执行战斗")
    ap.add_argument("--start-from", type=int, default=1)
    args = ap.parse_args(argv)

    cfg = load(args.config)
    matcher = Matcher(cfg)
    if matcher.missing:
        print("缺少模板：\n  " + "\n  ".join(matcher.missing))
        return 2

    rd = RunDir(cfg.artifact_dir, "session")
    log = Logger(rd)
    start_watchdog(log)
    log(f"会话目录 {rd.dir}")
    log(f"计划 {args.runs} 局，从第 {args.start_from} 局开始")

    rows = []
    remaining = args.runs
    i = args.start_from
    consecutive_failures = 0
    while remaining == 0 or i < args.start_from + remaining:
        log(f"===== 第 {i} 局 =====")
        started = time.time()
        shots = rd.sub(f"run_{i:03d}_shots")
        try:
            ctx = run_round(cfg, matcher, log, i, dry_run=args.dry_run, shots_dir=shots)
            duration = round(time.time() - started, 1)
            ok = all(v.get("ok") for v in ctx.results.values()) and len(ctx.results) == len(cfg.instances)
            reasons = "; ".join(f"{k}:{v.get('reason')}" for k, v in ctx.results.items() if not v.get("ok"))
            log(f"第 {i} 局结果 {'成功' if ok else '失败'} ({duration}s) {reasons}")
            rd.save_json(f"run_{i:03d}.json", {"run": i, "duration_s": duration, "ok": ok,
                                               "results": ctx.results})
        except KeyboardInterrupt:
            log("收到中断，退出")
            break
        except Exception:
            duration = round(time.time() - started, 1)
            ok = False
            reasons = "exception"
            log("本局抛异常:\n" + traceback.format_exc())
        rows.append({"run": i, "started": started, "duration_s": duration,
                     "result": "ok" if ok else "fail", "reason": reasons, "recoveries": 0})
        write_summary(rd.dir / "summary.csv", rows)

        if args.dry_run:
            break
        if ok:
            consecutive_failures = 0
        else:
            consecutive_failures += 1
            if consecutive_failures >= 3:
                notify_attention(log, f"连续失败 {consecutive_failures} 局，最近原因：{reasons}")
            if consecutive_failures >= 6:
                log("连续失败 6 局，冷却 5 分钟再继续（期间不再消耗燃料）")
                time.sleep(300)
                consecutive_failures = 0
        i += 1
        time.sleep(2)

    write_summary(rd.dir / "summary.csv", rows)
    ok_count = sum(1 for r in rows if r["result"] == "ok")
    log(f"结束：{ok_count}/{len(rows)} 局成功，汇总 {rd.dir / 'summary.csv'}")
    return 0 if rows and ok_count == len(rows) else 1


if __name__ == "__main__":
    raise SystemExit(main())
