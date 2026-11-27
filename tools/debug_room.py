r"""调试：逐步执行建房/加入并截图，定位卡在哪一步。

用法：python tools\debug_room.py --steps host
      python tools\debug_room.py --steps member
"""

from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from shoumetsu.config import load  # noqa: E402
from shoumetsu.device import Device  # noqa: E402
from shoumetsu.imgio import imwrite  # noqa: E402

OUT = ROOT / "runs" / "debug_room"


def snap(dev: Device, tag: str) -> None:
    img = dev.screenshot()
    imwrite(OUT / f"{tag}.png", img)
    print(f"  {tag}: {img.shape[1]}x{img.shape[0]}")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--steps", choices=["host", "member"], required=True)
    ap.add_argument("--config", default=str(ROOT / "config.toml"))
    args = ap.parse_args()

    cfg = load(args.config)
    OUT.mkdir(parents=True, exist_ok=True)
    name = "host" if args.steps == "host" else "m1"
    inst = cfg.instance(name)
    dev = Device(inst.name, inst.serial, cfg.adb_executable)
    dev.connect()

    if args.steps == "host":
        steps = [
            ("01_before", None),
            ("02_after_create", cfg.coord("coop_create")),
            ("03_after_task", cfg.coord("task_special")),
            ("04_after_banner", cfg.coord("event_banner")),
            ("05_after_quest", cfg.coord("quest_6")),
            ("06_after_recruit", cfg.coord("recruit")),
        ]
    else:
        steps = [
            ("11_before", None),
            ("12_after_join_btn", cfg.coord("coop_join")),
        ]
        for ch in cfg.room_code:
            steps.append((f"13_key_{ch}", cfg.keypad[ch]))
        steps.append(("14_after_submit", cfg.coord("join_ok")))

    for tag, xy in steps:
        if xy is not None:
            dev.tap(*xy)
            time.sleep(1.6)
        snap(dev, tag)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
