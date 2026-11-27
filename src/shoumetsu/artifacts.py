"""产物目录：截图、日志、每局结果。"""

from __future__ import annotations

import csv
import json
import time
from datetime import datetime
from pathlib import Path

import cv2
import numpy as np

from .imgio import imwrite


class RunDir:
    def __init__(self, root: Path, tag: str = "run") -> None:
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        self.dir = root / f"{stamp}_{tag}"
        self.dir.mkdir(parents=True, exist_ok=True)
        self.events_path = self.dir / "events.jsonl"

    def sub(self, name: str) -> Path:
        p = self.dir / name
        p.mkdir(parents=True, exist_ok=True)
        return p

    def save_screen(self, name: str, img: np.ndarray, sub: str = "shots") -> Path:
        path = self.sub(sub) / f"{name}.png"
        imwrite(path, img)
        return path

    def save_json(self, name: str, data: dict) -> Path:
        path = self.dir / name
        path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        return path

    def event(self, kind: str, message: str, **extra) -> None:
        record = {"ts": round(time.time(), 3), "kind": kind, "message": message}
        record.update(extra)
        with self.events_path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(record, ensure_ascii=False) + "\n")


def write_summary(path: Path, rows: list[dict]) -> None:
    fields = ["run", "started", "duration_s", "result", "reason", "recoveries"]
    with path.open("w", newline="", encoding="utf-8-sig") as fh:
        writer = csv.DictWriter(fh, fieldnames=fields)
        writer.writeheader()
        for row in rows:
            writer.writerow({k: row.get(k, "") for k in fields})
