"""打包入口：exe 直接运行刷本；也支持 detect/snap/watch 子命令与纯数字局数。"""

from __future__ import annotations

import sys
from pathlib import Path


def _base() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parents[1]


def main() -> int:
    base = _base()
    if not getattr(sys, "frozen", False):
        sys.path.insert(0, str(base / "src"))

    argv = sys.argv[1:]
    config = str(base / "config.toml")

    if any(a in ("snap", "detect", "watch", "windowmap", "resolution", "mark") for a in argv):
        from shoumetsu.cli import main as cli_main

        if not any(a == "--config" or a.startswith("--config=") for a in argv):
            argv = ["--config", config] + argv
        return cli_main(argv)

    if len(argv) == 1 and argv[0].isdigit():
        argv = ["--runs", argv[0]]
    if not argv:
        argv = ["--runs", "0"]
    if not any(a == "--config" or a.startswith("--config=") for a in argv):
        argv = ["--config", config] + argv

    from shoumetsu.run import main as run_main

    return run_main(argv)


if __name__ == "__main__":
    raise SystemExit(main())
