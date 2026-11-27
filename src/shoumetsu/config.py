"""配置加载：config.toml -> 强类型对象。"""

from __future__ import annotations

import tomllib
from dataclasses import dataclass, field
from pathlib import Path

Rect = tuple[int, int, int, int]


@dataclass
class InstanceConfig:
    name: str
    serial: str
    vm_index: int
    role: str  # host / member


@dataclass
class ProbeConfig:
    name: str
    template: str
    rect: Rect
    threshold: float = 0.80
    margin: int = 6


@dataclass
class Config:
    path: Path
    adb_executable: str
    manager: str
    package: str
    room_code: str
    instances: list[InstanceConfig]
    probes: list[ProbeConfig]
    coords: dict[str, tuple[int, int]]
    keypad: dict[str, tuple[int, int]]
    slot_x: list[int]
    skill_y: int
    timeouts: dict[str, float]
    recovery: dict[str, float]
    artifact_dir: Path
    start_mode: str = "members_ready"
    start_delay_s: float = 20.0
    battle_capture: bool = False
    battle_capture_interval_s: float = 2.0

    @property
    def root(self) -> Path:
        return self.path.parent

    @property
    def templates_dir(self) -> Path:
        return self.root / "assets" / "templates"

    def instance(self, name: str) -> InstanceConfig:
        for inst in self.instances:
            if inst.name == name:
                return inst
        raise KeyError(f"配置里没有实例 {name}")

    @property
    def host(self) -> InstanceConfig:
        for inst in self.instances:
            if inst.role == "host":
                return inst
        raise KeyError("配置里没有 role=host 的实例")

    @property
    def members(self) -> list[InstanceConfig]:
        return [i for i in self.instances if i.role != "host"]

    def coord(self, name: str) -> tuple[int, int]:
        if name not in self.coords:
            raise KeyError(f"配置 [coords] 缺少 {name}")
        return self.coords[name]


def _as_rect(v) -> Rect:
    x, y, w, h = (int(n) for n in v)
    return (x, y, w, h)


def load(path: str | Path) -> Config:
    p = Path(path).resolve()
    with p.open("rb") as fh:
        raw = tomllib.load(fh)

    adb = raw.get("adb", {})
    game = raw.get("game", {})
    room = raw.get("room", {})
    run = raw.get("run", {})

    coords = {}
    keypad = {}
    for k, v in raw.get("coords", {}).items():
        if isinstance(v, dict):
            keypad = {str(kk): (int(vv[0]), int(vv[1])) for kk, vv in v.items()}
        else:
            coords[k] = (int(v[0]), int(v[1]))
    battle = raw.get("battle", {})
    probes = [
        ProbeConfig(
            name=item["name"],
            template=item["template"],
            rect=_as_rect(item["rect"]),
            threshold=float(item.get("threshold", 0.80)),
            margin=int(item.get("margin", 6)),
        )
        for item in raw.get("probes", [])
    ]
    instances = [
        InstanceConfig(
            name=item["name"],
            serial=item["serial"],
            vm_index=int(item["vm_index"]),
            role=item.get("role", "member"),
        )
        for item in raw.get("instances", [])
    ]

    artifact = Path(run.get("artifact_dir", "runs"))
    if not artifact.is_absolute():
        artifact = p.parent / artifact

    debug = raw.get("debug", {})
    return Config(
        path=p,
        adb_executable=adb.get("executable", "adb"),
        manager=adb.get("manager", ""),
        package=game.get("package", ""),
        room_code=str(room.get("code", "")),
        instances=instances,
        probes=probes,
        coords=coords,
        keypad=keypad,
        slot_x=[int(v) for v in battle.get("slot_x", [245, 345, 445, 535, 625])],
        skill_y=int(battle.get("skill_y", 420)),
        timeouts={k: float(v) for k, v in raw.get("timeouts", {}).items()},
        recovery={k: float(v) for k, v in raw.get("recovery", {}).items()},
        artifact_dir=artifact,
        start_mode=room.get("start_mode", "members_ready"),
        start_delay_s=float(room.get("start_delay_s", 20)),
        battle_capture=bool(debug.get("battle_capture", False)),
        battle_capture_interval_s=float(debug.get("battle_capture_interval_s", 2.0)),
    )
