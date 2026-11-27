r"""把三个实例重启并带回联机大厅（卡死/战斗中断后的清理工具）。

用法：python tools\recover_all.py
"""

from __future__ import annotations

import sys
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from shoumetsu.config import load  # noqa: E402
from shoumetsu.device import Device  # noqa: E402
from shoumetsu.flow import Flow  # noqa: E402
from shoumetsu.vision import Matcher  # noqa: E402

cfg = load(ROOT / "config.toml")
matcher = Matcher(cfg)
lock = threading.Lock()


def say(msg: str) -> None:
    with lock:
        print(msg, flush=True)


def worker(name: str) -> None:
    inst = cfg.instance(name)
    dev = Device(name, inst.serial, cfg.adb_executable)
    dev.connect()
    flow = Flow(cfg, dev, matcher, say, shots_dir=ROOT / "runs" / "probe")
    flow.vm_index = inst.vm_index
    say(f"[{name}] 先尝试软恢复（不重启实例）")
    if flow.goto_lobby(timeout=180):
        say(f"[{name}] 软恢复成功")
        return
    say(f"[{name}] 软恢复失败，重启实例")
    flow.restart_instance(timeout=360)
    ok = flow.goto_lobby(timeout=300)
    say(f"[{name}] 完成 goto_lobby={ok}")


def main() -> int:
    threads = [threading.Thread(target=worker, args=(n,), daemon=True) for n in ("host", "m1", "m2")]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=900)
    say("全部完成")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
