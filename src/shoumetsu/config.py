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
    auto_refuel: bool = True
    dpi: int = 220
    fix_density: bool = True
    tap_repeat: int = 3
    tap_repeat_gap_s: float = 0.08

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


def _mumu_bases() -> list[Path]:
    """从注册表和常见目录收集可能的 MuMu 安装根目录。"""
    import os

    bases: list[Path] = []
    try:
        import winreg

        for root in (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER):
            for sub in (
                r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall",
                r"SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall",
            ):
                try:
                    with winreg.OpenKey(root, sub) as key:
                        count = winreg.QueryInfoKey(key)[0]
                        for i in range(count):
                            name = winreg.EnumKey(key, i)
                            if "MuMu" not in name and "mumu" not in name:
                                continue
                            try:
                                with winreg.OpenKey(key, name) as sk:
                                    loc, _ = winreg.QueryValueEx(sk, "InstallLocation")
                                    if loc:
                                        bases.append(Path(loc))
                            except OSError:
                                pass
                except OSError:
                    pass
    except Exception:
        pass

    roots = []
    for env in ("ProgramFiles", "ProgramFiles(x86)", "LOCALAPPDATA"):
        val = os.environ.get(env)
        if val:
            roots.append(Path(val) / "Netease")
    for drive in "CDEFGH":
        roots += [
            Path(f"{drive}:/Program Files/Netease"),
            Path(f"{drive}:/Netease"),
            Path(f"{drive}:/MuMu模拟器"),
            Path(f"{drive}:/MuMuPlayer"),
        ]
    for root in roots:
        for name in ("MuMuPlayer-12.0", "MuMuPlayer-12", "MuMuPlayer"):
            bases.append(root / name)
    return bases


def _detect_mumu() -> Path | None:
    for base in _mumu_bases():
        if (base / "nx_main" / "MuMuManager.exe").exists() and (base / "shell" / "adb.exe").exists():
            return base
    return None


def _fix_backslashes(text: str) -> str:
    """把 TOML 双引号字符串里未转义的单个反斜杠补成 \\\\（Windows 路径常见写法）。"""
    out: list[str] = []
    in_str = False
    i = 0
    while i < len(text):
        c = text[i]
        if c == '"':
            in_str = not in_str
            out.append(c)
            i += 1
            continue
        if in_str and c == "\\":
            nxt = text[i + 1] if i + 1 < len(text) else ""
            if nxt in ("\\", '"'):
                out.append(c)
                out.append(nxt)
                i += 2
                continue
            out.append("\\\\")
            i += 1
            continue
        out.append(c)
        i += 1
    return "".join(out)


def _parse_toml(p: Path) -> dict:
    text = p.read_text(encoding="utf-8-sig")
    try:
        return tomllib.loads(text)
    except tomllib.TOMLDecodeError as exc:
        fixed = _fix_backslashes(text)
        if fixed != text:
            try:
                data = tomllib.loads(fixed)
                print(f"[config] config.toml 里有未转义的反斜杠，已自动修正后继续（{exc}）")
                return data
            except tomllib.TOMLDecodeError:
                pass
        print("=" * 56)
        print(f"config.toml 解析失败：{exc}")
        print("常见原因：Windows 路径里的反斜杠没有转义。改成以下任一种即可：")
        print(r'  executable = "D:/MuMu/MuMuPlayer-12.0/shell/adb.exe"   # 正斜杠')
        print(r"  executable = 'D:\MuMu\MuMuPlayer-12.0\shell\adb.exe'   # 单引号")
        print(r'  executable = "D:\\MuMu\\MuMuPlayer-12.0\\shell\\adb.exe" # 双反斜杠')
        print("=" * 56)
        raise SystemExit(2)


def load(path: str | Path) -> Config:
    p = Path(path).resolve()
    raw = _parse_toml(p)

    adb = raw.get("adb", {})
    exe = Path(str(adb.get("executable", "")))
    mgr = Path(str(adb.get("manager", "")))
    if not exe.exists() or not mgr.exists():
        base = _detect_mumu()
        if base is not None:
            adb["executable"] = str(base / "shell" / "adb.exe")
            adb["manager"] = str(base / "nx_main" / "MuMuManager.exe")
            print(f"[config] 配置里的 adb 路径不存在，已自动检测到 MuMu：{base}")
        else:
            print(
                "[config] 找不到 adb.exe，请修改 config.toml 的 [adb] executable/manager "
                f"（当前配置：{adb.get('executable')}）"
            )
    raw["adb"] = adb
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
    fuel = raw.get("fuel", {})
    screen = raw.get("screen", {})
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
        tap_repeat=int(battle.get("tap_repeat", 3)),
        tap_repeat_gap_s=float(battle.get("tap_repeat_gap_s", 0.08)),
        timeouts={k: float(v) for k, v in raw.get("timeouts", {}).items()},
        recovery={k: float(v) for k, v in raw.get("recovery", {}).items()},
        artifact_dir=artifact,
        start_mode=room.get("start_mode", "members_ready"),
        start_delay_s=float(room.get("start_delay_s", 20)),
        battle_capture=bool(debug.get("battle_capture", False)),
        battle_capture_interval_s=float(debug.get("battle_capture_interval_s", 2.0)),
        auto_refuel=bool(fuel.get("auto_refill", True)),
        dpi=int(screen.get("dpi", 220)),
        fix_density=bool(screen.get("fix_density", True)),
    )
