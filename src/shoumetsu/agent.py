"""单个实例的执行代理：建房/加入 -> 战斗 -> 结算。"""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass, field

from .battle import Battle
from .config import Config, InstanceConfig
from .device import AdbError, Device
from .flow import Flow
from .vision import Matcher


@dataclass
class RoundContext:
    index: int
    room_open: threading.Event = field(default_factory=threading.Event)
    host_done: threading.Event = field(default_factory=threading.Event)
    lock: threading.Lock = field(default_factory=threading.Lock)
    results: dict[str, dict] = field(default_factory=dict)

    def record(self, name: str, ok: bool, reason: str = "") -> None:
        with self.lock:
            self.results[name] = {"ok": ok, "reason": reason}


class Agent:
    def __init__(self, cfg: Config, inst: InstanceConfig, matcher: Matcher, log,
                 shots_dir=None) -> None:
        self.cfg = cfg
        self.inst = inst
        self.matcher = matcher
        self.log = log
        self.dev = Device(inst.name, inst.serial, cfg.adb_executable)
        self.flow = Flow(cfg, self.dev, matcher, log, shots_dir=shots_dir)
        self.flow.vm_index = inst.vm_index

    def connect(self) -> bool:
        if self.dev.is_online():
            return True
        return self.dev.connect()

    def run_round(self, ctx: RoundContext, dry_run: bool = False) -> bool:
        tag = f"[{self.inst.name}]"
        try:
            if not self.connect():
                ctx.record(self.inst.name, False, "adb 离线")
                self.log(f"{tag} adb 离线")
                return False

            # DPI 与基准不一致时改回（UI 比例变化会让所有模板/坐标整体偏移）
            self.flow.ensure_density()

            # 每局开始前都先把三号拉回联机大厅（大厅闲置会自动退回主界面）
            if not self.flow.goto_lobby():
                ctx.record(self.inst.name, False, "回不到联机大厅")
                return False

            if self.inst.role == "host":
                if not self.flow.host_create_room():
                    ctx.record(self.inst.name, False, "建房失败")
                    return False
                ctx.room_open.set()
                if dry_run:
                    self.log(f"{tag} dry-run：停在房间界面")
                    ctx.record(self.inst.name, True, "dry-run")
                    return True
                if not self.flow.host_start_battle():
                    ctx.record(self.inst.name, False, "开局失败")
                    return False
            else:
                self.log(f"{tag} 等待房主建房")
                if not ctx.room_open.wait(timeout=float(self.cfg.timeouts.get("room_create_s", 60))):
                    ctx.record(self.inst.name, False, "房主没建房")
                    return False
                joined = False
                for attempt in range(3):
                    if self.flow.member_join_room():
                        joined = True
                        break
                    self.log(f"{tag} 加入失败，第 {attempt + 1} 次重试")
                    time.sleep(5)
                if not joined:
                    ctx.record(self.inst.name, False, "加入房间失败")
                    return False
                if dry_run:
                    self.log(f"{tag} dry-run：停在房间界面")
                    ctx.record(self.inst.name, True, "dry-run")
                    return True
                self.flow.member_ready()

            battle = Battle(self.cfg, self.dev, self.matcher, self.log, self.inst.name,
                            capture_dir=self.flow.shots_dir)
            delay = 0.0
            if self.inst.role == "member":
                delay = 3.0 if self.inst.name.endswith("1") else 6.0
            ok = battle.run(self.inst.role, ctx.host_done, member_delay=delay)
            back = False
            if not battle.dead:
                # 正常打完：走结算点击
                back = self.flow.skip_results()
            if not back:
                # 不管是战斗失败还是结算点不动，都走统一恢复
                self.log(f"{tag} 尝试从异常界面恢复")
                back = self.flow.recover_to_lobby()
            reason = "" if (ok and back) else ("战斗失败" if not ok else "结算后没回到大厅")
            ctx.record(self.inst.name, ok and back, reason)
            return ok and back
        except AdbError as exc:
            self.log(f"{tag} adb 异常: {exc}")
            ctx.record(self.inst.name, False, f"adb 异常 {exc}")
            return False
        except Exception as exc:  # 任何意外都不让线程静默死掉
            self.log(f"{tag} 异常: {exc!r}")
            ctx.record(self.inst.name, False, repr(exc))
            return False


def run_round(cfg: Config, matcher: Matcher, log, index: int, dry_run: bool = False,
              shots_dir=None) -> RoundContext:
    ctx = RoundContext(index=index)
    agents = [Agent(cfg, inst, matcher, log, shots_dir=shots_dir) for inst in cfg.instances]
    threads = []

    def worker(agent: Agent) -> None:
        agent.run_round(ctx, dry_run=dry_run)

    for agent in agents:
        th = threading.Thread(target=worker, args=(agent,), daemon=True, name=f"agent-{agent.inst.name}")
        th.start()
        threads.append(th)

    deadline = time.time() + float(cfg.timeouts.get("battle_max_s", 300)) + 240
    for th in threads:
        remaining = max(1.0, deadline - time.time())
        th.join(timeout=remaining)
    for th in threads:
        if th.is_alive():
            log(f"线程未结束: {th.name}")
    return ctx
