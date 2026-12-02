"""大厅/房间/结算流程：靠模板识别驱动，识别不到就重试点击。"""

from __future__ import annotations

import subprocess
import time
from pathlib import Path

import numpy as np

from .config import Config
from .device import Device
from .imgio import imwrite
from .vision import Matcher


class Flow:
    def __init__(self, cfg: Config, dev: Device, matcher: Matcher, log,
                 shots_dir: Path | None = None) -> None:
        self.cfg = cfg
        self.dev = dev
        self.matcher = matcher
        self.log = log
        self.shots_dir = shots_dir
        self.vm_index: int | None = None

    # ---------- 基础 ----------

    def screen(self) -> np.ndarray:
        return self.dev.screenshot()

    def save_shot(self, tag: str) -> None:
        if self.shots_dir is None:
            return
        try:
            img = self.dev.screenshot()
            path = self.shots_dir / f"{self.dev.name}_{tag}_{int(time.time())}.png"
            imwrite(path, img)
            self.log(f"留证截图 {path.name}")
        except Exception as exc:
            self.log(f"留证截图失败: {exc}")

    def probe(self, name: str, screen: np.ndarray | None = None) -> bool:
        img = screen if screen is not None else self.dev.screenshot()
        for probe in self.cfg.probes:
            if probe.name == name:
                return self.matcher.probe(img, probe).ok
        raise KeyError(name)

    def is_state(self, name: str, screen: np.ndarray | None = None) -> bool:
        return self.probe(name, screen)

    def _try_refuel(self, img: np.ndarray) -> bool:
        """识别「补满燃料」/「燃料已补满」弹窗并完成补满流程（是 -> OK）。"""
        if not getattr(self.cfg, "auto_refuel", True):
            return False
        for probe in self.cfg.probes:
            if probe.name == "refilled_dialog" and self.matcher.probe(img, probe).ok:
                self.log("燃料已补满，点 OK")
                self.tap(self.cfg.coord("dialog_ok"), gap=1.5)
                return True
            if probe.name == "fuel_dialog" and self.matcher.probe(img, probe).ok:
                self.log("燃料不足：使用 1 张福泽补满燃料")
                self.tap(self.cfg.coord("fuel_yes"), gap=1.2)
                time.sleep(1.2)
                try:
                    img2 = self.dev.screenshot()
                except Exception:
                    return True
                for p2 in self.cfg.probes:
                    if p2.name == "refilled_dialog" and self.matcher.probe(img2, p2).ok:
                        self.log("燃料已补满，点 OK")
                        self.tap(self.cfg.coord("dialog_ok"), gap=1.5)
                        break
                return True
        return False

    def wait_state(self, name: str, timeout: float, interval: float = 0.35) -> bool:
        deadline = time.time() + timeout
        while time.time() < deadline:
            try:
                img = self.dev.screenshot()
            except Exception as exc:  # 截图失败时继续等
                self.log(f"截图异常: {exc}")
                time.sleep(interval)
                continue
            if self._try_refuel(img):
                continue
            for probe in self.cfg.probes:
                if probe.name == name:
                    if self.matcher.probe(img, probe).ok:
                        return True
                    break
            time.sleep(interval)
        return False

    def tap(self, xy: tuple[int, int], gap: float = 0.2) -> None:
        self.dev.tap(*xy)
        time.sleep(gap)

    def tap_until(self, xy: tuple[int, int], expect: str, timeout: float, tries: int = 4) -> bool:
        per = max(timeout / tries, 3.0)
        for _ in range(tries):
            self.tap(xy)
            if self.wait_state(expect, per):
                return True
        return False

    # ---------- 房主 ----------

    def ensure_private_room(self) -> bool:
        """把招募范围从「好友房间」切到「私密房间」。"""
        for attempt in range(4):
            img = self.dev.screenshot()
            try:
                is_public = self.is_state("recruit_public", img)
            except KeyError:
                return False
            if not is_public:
                self.log("招募范围已是私密房间")
                return True
            self.log(f"切换私密房间（第 {attempt + 1} 次点右箭头）")
            self.tap(self.cfg.coord("recruit_switch"), gap=0.8)
            time.sleep(0.6)
        self.save_shot("recruit_not_private")
        return False

    def host_create_room(self) -> bool:
        for attempt in range(2):
            if self._host_create_room_once():
                return True
            self.log(f"建房失败（第 {attempt + 1} 次），先回大厅再重试")
            if not self.goto_lobby():
                return False
            time.sleep(2)
        return False

    def _host_create_room_once(self) -> bool:
        if not self.wait_state("coop_lobby", 20):
            if self.is_state("room"):
                self.log("当前已在房间里，为安全起见不自动解散，请先手动退出")
                self.save_shot("already_in_room")
            else:
                self.log("不在协力模式大厅")
                self.save_shot("not_lobby")
            return False
        steps = [
            (self.cfg.coord("coop_create"), "task_menu", 15),
            (self.cfg.coord("task_special"), "event_list", 15),
            (self.cfg.coord("event_banner"), "quest_list", 15),
            (self.cfg.coord("quest_6"), "recruit_dialog", 20),
        ]
        for xy, expect, timeout in steps:
            if not self.tap_until(xy, expect, timeout):
                self.log(f"建房卡在等待 {expect}")
                self.save_shot(f"stuck_{expect}")
                return False
        if not self.ensure_private_room():
            self.log("没能切到私密房间，放弃建房")
            return False
        if not self._ensure_room_created(60):
            self.log("招募后没进入房间")
            self.save_shot("no_room_after_recruit")
            return False
        self.log("房间已创建（私密房间）")
        return True

    def _ensure_room_created(self, timeout: float = 60) -> bool:
        """从招募设置/关卡列表/补燃料后的任意状态把房间开出来。"""
        deadline = time.time() + timeout
        while time.time() < deadline:
            try:
                img = self.dev.screenshot()
            except Exception:
                time.sleep(0.5)
                continue
            if self._try_refuel(img):
                continue
            if self.is_state("room", img):
                return True
            if self.is_state("recruit_dialog", img):
                self.ensure_private_room()
                self.tap(self.cfg.coord("recruit"), gap=1.5)
                continue
            if self.is_state("quest_list", img):
                self.log("回到关卡列表，重新选【☆6】")
                self.tap(self.cfg.coord("quest_6"), gap=1.5)
                continue
            time.sleep(0.6)
        return False

    def host_start_battle(self) -> bool:
        """等两名队员都显示「準備完了！」再开局；不强行单人开打。"""
        deadline = time.time() + 60
        ready = False
        while time.time() < deadline:
            try:
                img = self.dev.screenshot()
            except Exception:
                time.sleep(0.5)
                continue
            if self._try_refuel(img):
                continue
            if self.is_state("battle", img):
                return True
            if self.is_state("ready_badge2", img) and self.is_state("ready_badge3", img):
                self.log("两名队员已准备，立即开始副本")
                ready = True
                break
            time.sleep(0.5)
        if not ready:
            self.log("两名队员未全部准备，放弃本局（避免单人开打浪费燃料）")
            self.save_shot("members_not_ready")
            return False
        # 点开始后只要离开房间界面就算开局成功（加载可能要几十秒）
        for _ in range(6):
            self.tap(self.cfg.coord("room_start"))
            deadline = time.time() + 8
            while time.time() < deadline:
                try:
                    img = self.dev.screenshot()
                except Exception:
                    time.sleep(0.5)
                    continue
                if self._try_refuel(img):
                    continue
                if not self.is_state("room", img):
                    self.log("已离开房间，进入战斗加载")
                    return True
                time.sleep(0.5)
        self.save_shot("start_battle_timeout")
        return False

    # ---------- 队员 ----------

    def _type_room_code(self) -> bool:
        self.tap(self.cfg.coord("keypad_clear"), gap=0.25)
        for ch in self.cfg.room_code:
            xy = self.cfg.keypad.get(ch)
            if xy is None:
                self.log(f"键盘没有数字 {ch}")
                return False
            self.tap(xy, gap=0.15)
        time.sleep(0.25)
        return True

    def _dismiss_join_error(self) -> bool:
        """识别「房间不存在或已满员」弹窗并点 OK。"""
        try:
            img = self.dev.screenshot()
        except Exception:
            return False
        if self.is_state("join_error", img):
            self.tap(self.cfg.coord("error_ok"), gap=0.8)
            return True
        return False

    def member_join_room(self, attempts: int = 5) -> bool:
        if not self.wait_state("coop_lobby", 5):
            # 上一次失败可能把弹窗留在屏幕上，先关掉再回大厅
            if self.is_state("join_dialog"):
                self.log("关闭残留的输入招募号弹窗")
                self.tap(self.cfg.coord("join_cancel"), gap=1.0)
            self._dismiss_join_error()
        if not self.wait_state("coop_lobby", 15):
            self.log("不在协力模式大厅")
            self.save_shot("member_not_lobby")
            return False
        if not self.tap_until(self.cfg.coord("coop_join"), "join_dialog", 15):
            self.log("没打开输入招募号弹窗")
            self.save_shot("no_join_dialog")
            return False

        for attempt in range(attempts):
            if not self._type_room_code():
                return False
            self.tap(self.cfg.coord("join_ok"), gap=0.5)
            # 结果可能是：进入房间 / 报错弹窗 / 仍停在弹窗
            deadline = time.time() + 8
            while time.time() < deadline:
                try:
                    img = self.dev.screenshot()
                except Exception:
                    break
                if self.is_state("room", img):
                    self.log(f"已加入房间（第 {attempt + 1} 次尝试）")
                    return True
                if self.is_state("join_error", img):
                    self.log(f"提示“房间不存在或已满员”，第 {attempt + 1} 次重试")
                    self.tap(self.cfg.coord("error_ok"), gap=1.0)
                    break
                if not self.is_state("join_dialog", img):
                    break
                time.sleep(0.5)
            time.sleep(0.5)
        self.save_shot("join_failed")
        return False

    def member_ready(self) -> bool:
        """点准备完成（只点一次，避免再点成“取消”）。"""
        self.tap(self.cfg.coord("room_ready"), gap=1.2)
        return True

    def game_foreground(self) -> bool:
        try:
            out = self.dev._run(["shell", "dumpsys", "window"])
        except Exception:
            return True
        return self.cfg.package in out

    def ensure_density(self) -> bool:
        """DPI 不是基准值时改回基准并重启游戏（UI 像素比例以 220dpi 为基准）。

        改完用 force-stop + 重新启动游戏，让游戏按新的 density 重新布局。
        """
        if not getattr(self.cfg, "fix_density", True):
            return True
        base = int(getattr(self.cfg, "dpi", 220))
        try:
            out = str(self.dev._run(["shell", "wm", "density"]))
        except Exception as exc:
            self.log(f"读取 DPI 失败: {exc}")
            return False
        vals: list[int] = []
        for line in out.splitlines():
            if ":" not in line:
                continue
            part = line.split(":", 1)[1].strip().split()
            if part and part[0].isdigit():
                vals.append(int(part[0]))
        if not vals:
            return True
        cur = vals[-1]  # 有 Override 时以 Override 为准
        if cur == base:
            return True
        self.log(f"DPI 为 {cur}（基准 {base}），自动改回并重启游戏")
        try:
            self.dev._run(["shell", "wm", "density", str(base)])
        except Exception as exc:
            self.log(f"设置 DPI 失败: {exc}")
            return False
        time.sleep(1.5)
        try:
            self.dev._run(["shell", "am", "force-stop", self.cfg.package])
            time.sleep(1.0)
            self.dev.launch_app(self.cfg.package)
        except Exception as exc:
            self.log(f"改 DPI 后重启游戏失败: {exc}")
            return False
        time.sleep(5.0)
        return True

    def ensure_game(self, timeout: float = 240) -> bool:
        """仅当游戏不在前台时调用：启动并处理选线路/加速器/更新/公告，直到主界面或大厅。"""
        self.log("游戏不在前台，启动并进入")
        try:
            self.dev.launch_app(self.cfg.package)
        except Exception as exc:
            self.log(f"启动游戏失败: {exc}")
        deadline = time.time() + timeout
        while time.time() < deadline:
            try:
                img = self.dev.screenshot()
            except Exception:
                time.sleep(2)
                continue
            if self.is_state("title_start", img) or self.is_state("title_start2", img):
                self.log("标题页：点 Tap to Start")
                self.tap(self.cfg.coord("title_tap"), gap=6.0)
                continue
            if self.is_state("updating", img):
                self.log("游戏更新中，等待")
                time.sleep(5)
                continue
            if self._handle_dialog(img):
                continue
            if self.is_state("line_select", img):
                if self.is_state("line_back", img):
                    # 已选过线路的布局：自动选线在上方，返回游戏在中间
                    self.log("选线路（已有线路布局）：自动选线 -> 返回游戏")
                    self.tap(self.cfg.coord("line_auto2"), gap=1.2)
                    self.tap(self.cfg.coord("line_back"), gap=4.0)
                else:
                    self.log("选线路：自动选线 -> 进入游戏")
                    self.tap(self.cfg.coord("line_auto"), gap=1.2)
                    self.tap(self.cfg.coord("line_enter"), gap=4.0)
                continue
            if self.is_state("launcher_panel", img):
                self.log("加速器面板：重新启动并进入游戏")
                self.tap(self.cfg.coord("launcher_restart"), gap=5.0)
                continue
            if self.is_state("announcement", img):
                self.log("关闭游戏说明公告")
                self.tap(self.cfg.coord("announce_close"), gap=1.5)
                continue
            if self.is_state("coop_lobby", img) or self.is_state("home_coop", img):
                return True
            time.sleep(2)
        self.save_shot("ensure_game_timeout")
        return False

    def _launcher_screen(self, img: np.ndarray) -> bool:
        return any(
            self.is_state(n, img)
            for n in ("line_select", "launcher_panel", "updating", "announcement",
                      "title_start", "title_start2")
        )

    def _handle_dialog(self, img: np.ndarray) -> bool:
        """处理游戏内常见确认弹窗；处理了返回 True。"""
        if self.is_state("death_dialog", img):
            self.log("弹窗：点【否（退出）】")
            self.tap(self.cfg.coord("death_exit"), gap=1.2)
            return True
        if self.is_state("abandon_dialog", img):
            self.log("弹窗：确认放弃点【是】")
            self.tap(self.cfg.coord("abandon_yes"), gap=1.2)
            return True
        if self.is_state("disconnect", img):
            self.log("弹窗：网络断开，点 OK")
            self.tap(self.cfg.coord("dialog_ok"), gap=1.8)
            return True
        if self.is_state("comm_fail", img):
            self.log("弹窗：通信失败，点【是】重试")
            self.tap(self.cfg.coord("retry_yes"), gap=2.5)
            return True
        if self.is_state("busy_dialog", img):
            self.log("弹窗：通信繁忙/数据更新失败，点 OK")
            self.tap(self.cfg.coord("dialog_ok"), gap=2.0)
            return True
        if self._try_refuel(img):
            return True
        return False

    def force_restart_game(self, timeout: float = 300) -> bool:
        """通信失败无法恢复时：强制结束游戏进程再重新进入。"""
        self.log("通信持续失败，强制重启游戏")
        try:
            self.dev._run(["shell", "am", "force-stop", self.cfg.package])
        except Exception as exc:
            self.log(f"force-stop 失败: {exc}")
        time.sleep(3)
        return self.ensure_game(timeout=timeout)

    def restart_instance(self, timeout: float = 360) -> bool:
        """最后兜底：重启 MuMu 实例并重新进游戏。"""
        if not self.cfg.manager or self.vm_index is None:
            return False
        self.log(f"实例疑似卡死，重启 MuMu 实例 {self.vm_index}")
        try:
            subprocess.run(
                [self.cfg.manager, "control", "-v", str(self.vm_index), "restart"],
                capture_output=True,
                timeout=180,
            )
        except Exception as exc:
            self.log(f"重启实例失败: {exc}")
            return False
        time.sleep(45)
        try:
            self.dev.reconnect()
            self.dev.launch_app(self.cfg.package)
        except Exception as exc:
            self.log(f"重启后启动游戏失败: {exc}")
        time.sleep(12)
        return self.ensure_game(timeout=timeout)

    def goto_lobby(self, timeout: float = 180) -> bool:
        """确保停在联机大厅：大厅直接用；主界面点协力；其它界面走恢复。"""
        for _ in range(6):
            try:
                img = self.dev.screenshot()
            except Exception:
                return False
            if self.is_state("coop_lobby", img):
                return True
            if self._launcher_screen(img):
                if self.ensure_game():
                    continue
                return False
            if self._handle_dialog(img):
                continue
            if self.is_state("home_coop", img):
                self.log("在主界面，点【协力】进联机大厅")
                self.tap(self.cfg.coord("home_coop"), gap=2.0)
                if self.wait_state("coop_lobby", 12):
                    return True
                continue
            if self.is_state("result_stats") or self.is_state("result_reward") or self.is_state("result_close"):
                if self.skip_results(timeout=60):
                    return True
            break
        return self.recover_to_lobby(timeout=timeout)

    def recover_to_lobby(self, timeout: float = 240) -> bool:
        """弹窗/菜单/主界面/结算 各种状态下的统一恢复，最后兜底强杀游戏重进。"""
        deadline = time.time() + timeout
        backs = 0
        comm_fail_count = 0
        restarted = False
        while time.time() < deadline:
            try:
                img = self.dev.screenshot()
            except Exception as exc:
                self.log(f"恢复时截图异常: {exc}")
                time.sleep(1.0)
                continue
            if self.is_state("coop_lobby", img):
                self.log("已回到联机大厅")
                return True
            if self.is_state("comm_fail", img):
                comm_fail_count += 1
                if comm_fail_count >= 3 and not restarted:
                    if self.force_restart_game():
                        restarted = True
                        comm_fail_count = 0
                        backs = 0
                        continue
                    return False
                self._handle_dialog(img)
                continue
            if self._launcher_screen(img):
                if self.ensure_game():
                    backs = 0
                    continue
                return False
            if self._handle_dialog(img):
                backs = 0
                continue
            if self.is_state("home_coop", img):
                self.log("恢复：在主界面，点【协力】进联机大厅")
                self.tap(self.cfg.coord("home_coop"), gap=2.5)
                backs = 0
                continue
            if self.is_state("result_stats") or self.is_state("result_reward") or self.is_state("result_close"):
                if self.skip_results(timeout=60):
                    return True
                continue
            if backs < 2:
                self.dev.keyevent(4)  # BACK
                backs += 1
                time.sleep(2.5)
                continue
            if not restarted:
                if self.force_restart_game():
                    restarted = True
                    backs = 0
                    continue
                if self.restart_instance():
                    restarted = True
                    backs = 0
                    continue
            break
        self.save_shot("recover_failed")
        return False

    # ---------- 结算 ----------

    def skip_results(self, timeout: float = 90) -> bool:
        """经验/战利品点任意处，助战面板点关闭，最后回到大厅。"""
        deadline = time.time() + timeout
        while time.time() < deadline:
            try:
                img = self.dev.screenshot()
            except Exception as exc:
                self.log(f"结算截图异常，重试: {exc}")
                time.sleep(1.0)
                continue
            if self.is_state("coop_lobby", img):
                self.log("已回到多人大厅")
                return True
            if self.is_state("death_dialog", img) or self.is_state("abandon_dialog", img) \
                    or self.is_state("disconnect", img) or self.is_state("comm_fail", img):
                self._handle_dialog(img)
                continue
            if self.is_state("result_close", img):
                self.log("关闭助战面板")
                self.tap(self.cfg.coord("result_close"), gap=1.0)
                continue
            self.tap(self.cfg.coord("skip_center"), gap=1.2)
        self.save_shot("skip_results_timeout")
        return False
