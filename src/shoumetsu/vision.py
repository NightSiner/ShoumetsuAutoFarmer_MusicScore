"""画面识别：在固定区域做模板匹配，用于判断当前界面。"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np

from .config import Config, ProbeConfig
from .imgio import imread


@dataclass
class ProbeResult:
    name: str
    score: float
    ok: bool
    center: tuple[int, int]


class Matcher:
    def __init__(self, config: Config) -> None:
        self.config = config
        self.templates: dict[str, np.ndarray] = {}
        self.missing: list[str] = []
        for probe in config.probes:
            self._load(probe)

    def _path(self, name: str) -> Path:
        return self.config.templates_dir / name

    def _load(self, probe: ProbeConfig) -> None:
        path = self._path(probe.template)
        img = imread(path, cv2.IMREAD_GRAYSCALE)
        if img is None:
            self.missing.append(f"{probe.name} -> {path}")
            return
        self.templates[probe.name] = img

    def reload(self) -> None:
        self.templates.clear()
        self.missing.clear()
        for probe in self.config.probes:
            self._load(probe)

    def probe(self, screen: np.ndarray, probe: ProbeConfig) -> ProbeResult:
        tpl = self.templates.get(probe.name)
        if tpl is None:
            return ProbeResult(probe.name, 0.0, False, (0, 0))
        gray = screen if screen.ndim == 2 else cv2.cvtColor(screen, cv2.COLOR_BGR2GRAY)
        x, y, w, h = probe.rect
        m = max(0, int(probe.margin))
        x0, y0 = max(0, x - m), max(0, y - m)
        x1 = min(gray.shape[1], x + w + m)
        y1 = min(gray.shape[0], y + h + m)
        search = gray[y0:y1, x0:x1]
        if search.shape[0] < tpl.shape[0] or search.shape[1] < tpl.shape[1]:
            return ProbeResult(probe.name, 0.0, False, (0, 0))
        res = cv2.matchTemplate(search, tpl, cv2.TM_CCOEFF_NORMED)
        _, max_val, _, max_loc = cv2.minMaxLoc(res)
        center = (int(x0 + max_loc[0] + tpl.shape[1] / 2), int(y0 + max_loc[1] + tpl.shape[0] / 2))
        return ProbeResult(probe.name, float(max_val), max_val >= probe.threshold, center)

    def evaluate(self, screen: np.ndarray) -> dict[str, ProbeResult]:
        return {p.name: self.probe(screen, p) for p in self.config.probes}

    def best(self, screen: np.ndarray) -> tuple[str | None, ProbeResult | None]:
        results = self.evaluate(screen)
        if not results:
            return None, None
        name, res = max(results.items(), key=lambda kv: kv[1].score)
        return (name if res.ok else None), res
