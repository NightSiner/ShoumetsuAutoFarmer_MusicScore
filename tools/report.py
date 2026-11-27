r"""从 app.log 汇总每局结果，便于验收复盘。

用法：python tools\report.py runs\20261126_205647_session
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

RUN_RE = re.compile(r"===== 第 (\d+) 局 =====")
RESULT_RE = re.compile(r"第 (\d+) 局结果 (成功|失败) \(([\d.]+)s\)\s*(.*)")
ENTER_RE = re.compile(r"\[(\w+)\] 进入战斗")
END_RE = re.compile(r"\[(\w+)\] 画面持续无底栏")
TAP_RE = re.compile(r"\[(\w+)\] 点击 (\d) 号位")


def main() -> int:
    root = Path(sys.argv[1] if len(sys.argv) > 1 else ".")
    log = root / "app.log"
    if not log.exists():
        print(f"没有日志: {log}")
        return 1

    lines = log.read_text(encoding="utf-8", errors="replace").splitlines()
    runs: dict[int, dict] = {}
    current = 0
    taps: dict[int, dict[str, dict[int, int]]] = {}
    for line in lines:
        m = RUN_RE.search(line)
        if m:
            current = int(m.group(1))
            runs[current] = {"enter": {}, "end": {}, "taps": {}, "result": None}
            taps[current] = {}
            continue
        if not current:
            continue
        m = TAP_RE.search(line)
        if m:
            inst, slot = m.group(1), int(m.group(2))
            taps[current].setdefault(inst, {})
            taps[current][inst][slot] = taps[current][inst].get(slot, 0) + 1
            continue
        m = ENTER_RE.search(line)
        if m:
            runs[current]["enter"].setdefault(m.group(1), line.split()[0])
            continue
        m = END_RE.search(line)
        if m:
            runs[current]["end"].setdefault(m.group(1), line.split()[0])
            continue
        m = RESULT_RE.search(line)
        if m:
            runs[current]["result"] = (m.group(2), float(m.group(3)), m.group(4).strip())

    ok = sum(1 for r in runs.values() if r["result"] and r["result"][0] == "成功")
    print(f"总局数 {len(runs)}，成功 {ok}，失败 {len(runs) - ok}\n")
    print(f"{'局':>3} {'结果':<4} {'耗时':>7}  各号位点击(host/m1/m2)")
    for idx in sorted(runs):
        r = runs[idx]
        result = r["result"][0] if r["result"] else "进行中"
        dur = f"{r['result'][1]:.0f}s" if r["result"] else "-"
        detail = []
        for inst in ("host", "m1", "m2"):
            counts = taps[idx].get(inst, {})
            detail.append("/".join(f"{counts.get(s, 0)}" for s in range(1, 6)))
        print(f"{idx:>3} {result:<4} {dur:>7}  " + "  ".join(detail))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
