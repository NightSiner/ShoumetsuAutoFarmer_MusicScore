"""战斗控制：识别技能位 READY 并按固定顺序释放；死亡/超时立即收手。

READY 的显示会闪烁、且不同号位位置有偏移，单靠模板匹配会漏，
因此用「青色像素数量」为主、模板匹配为辅两条判据。
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field

import cv2
import numpy as np

from .config import Config
from .device import Device
from .imgio import imread, imwrite
from .vision import Matcher

# 底栏 READY/WAIT 文字所在高度
BAR_Y0, BAR_Y1 = 392, 422
ENEMY_PORTRAIT_ROI = (530, 5, 70, 68)    # 敌人头像（完整圆框，固定位置）
ENEMY_NAME_ROI = (585, 24, 215, 26)      # 敌人名字（头像的兜底判据）
PORTRAIT_THRESHOLD = 0.80
NAME_THRESHOLD = 0.75
DEATH_THRESHOLD = 0.70


@dataclass
class BattleLog:
    taps: list[tuple[float, int]] = field(default_factory=list)
    events: list[str] = field(default_factory=list)

    def add(self, slot: int) -> None:
        self.taps.append((time.time(), slot))


class Battle:
    def __init__(self, cfg: Config, dev: Device, matcher: Matcher, log, name: str,
                 capture_dir=None) -> None:
        self.cfg = cfg
        self.dev = dev
        self.matcher = matcher
        self.log = log
        self.name = name
        self.capture_dir = capture_dir
        self._last_capture = 0.0
        self._cap_index = 0
        self.ready_tpl = imread(cfg.templates_dir / "battle" / "ready.png", cv2.IMREAD_GRAYSCALE)
        self.death_tpl = imread(cfg.templates_dir / "battle" / "death.png", cv2.IMREAD_GRAYSCALE)
        self.abandon_tpl = imread(cfg.templates_dir / "battle" / "abandon.png", cv2.IMREAD_GRAYSCALE)
        self.disconnect_tpl = imread(cfg.templates_dir / "room" / "disconnect.png", cv2.IMREAD_GRAYSCALE)
        self.busy_tpl = imread(cfg.templates_dir / "room" / "busy_dialog.png", cv2.IMREAD_GRAYSCALE)
        self.enemy_portrait = {
            i: imread(cfg.templates_dir / "battle" / f"enemy{i}.png", cv2.IMREAD_GRAYSCALE) for i in (1, 2, 3)
        }
        self.enemy_name = {
            i: imread(cfg.templates_dir / "battle" / f"enemy{i}_name.png", cv2.IMREAD_GRAYSCALE)
            for i in (1, 2, 3)
        }
        if self.ready_tpl is None or self.death_tpl is None or self.abandon_tpl is None:
            raise RuntimeError("缺少 READY / death / abandon 模板")
        self.record = BattleLog()
        self.dead = False
        self.start_ts = 0.0

    # ---------- 识别 ----------

    def hud_visible(self, screen: np.ndarray) -> bool:
        for probe in self.cfg.probes:
            if probe.name == "battle":
                return self.matcher.probe(screen, probe).ok
        return False

    def is_dead(self, screen: np.ndarray) -> bool:
        gray = cv2.cvtColor(screen, cv2.COLOR_BGR2GRAY) if screen.ndim == 3 else screen
        if gray.shape[0] < self.death_tpl.shape[0] or gray.shape[1] < self.death_tpl.shape[1]:
            return False
        score = float(cv2.matchTemplate(gray, self.death_tpl, cv2.TM_CCOEFF_NORMED).max())
        return score >= DEATH_THRESHOLD

    def ready_slots(self, screen: np.ndarray) -> list[int]:
        """青色像素数 >= 110 或模板得分 >= 0.75，视为该号位 READY。"""
        found = []
        for idx, cx in enumerate(self.cfg.slot_x, start=1):
            roi = screen[BAR_Y0:BAR_Y1, max(0, cx - 48) : cx + 48]
            if roi.size == 0:
                continue
            b = roi[:, :, 0].astype(int)
            g = roi[:, :, 1].astype(int)
            r = roi[:, :, 2].astype(int)
            cyan = int(((b > 140) & (g > 150) & (r < 140)).sum())
            gray = cv2.cvtColor(roi, cv2.COLOR_BGR2GRAY)
            th, tw = self.ready_tpl.shape[:2]
            score = 0.0
            if gray.shape[0] >= th and gray.shape[1] >= tw:
                score = float(cv2.matchTemplate(gray, self.ready_tpl, cv2.TM_CCOEFF_NORMED).max())
            if cyan >= 110 or score >= 0.75:
                found.append(idx)
        return found

    def tap_slot(self, slot: int, gap: float = 0.7) -> None:
        x = self.cfg.slot_x[slot - 1]
        self.dev.tap(x, self.cfg.skill_y)
        self.record.add(slot)
        self.log(f"[{self.name}] 点击 {slot} 号位技能")
        time.sleep(gap)

    def current_enemy(self, screen: np.ndarray) -> int:
        """用固定头像/名字识别当前是第几个敌人：1=玛丽娜 2=铃奈 3=明人(boss)，0=未识别。"""
        best, best_score = 0, 0.0
        for idx in (1, 2, 3):
            for tpl, rect, thr in (
                (self.enemy_portrait.get(idx), ENEMY_PORTRAIT_ROI, PORTRAIT_THRESHOLD),
                (self.enemy_name.get(idx), ENEMY_NAME_ROI, NAME_THRESHOLD),
            ):
                if tpl is None:
                    continue
                rx, ry, rw, rh = rect
                roi = screen[ry : ry + rh, rx : rx + rw]
                if roi.size == 0 or roi.shape[0] < tpl.shape[0] or roi.shape[1] < tpl.shape[1]:
                    continue
                gray = cv2.cvtColor(roi, cv2.COLOR_BGR2GRAY)
                score = float(cv2.matchTemplate(gray, tpl, cv2.TM_CCOEFF_NORMED).max())
                if score >= thr and score > best_score:
                    best, best_score = idx, score
        return best

    def enemy_bar_present(self, screen: np.ndarray) -> bool:
        """敌方血条是否还在（粉色像素足够多）。血条清零=这一波敌人死亡。"""
        roi = screen[26:50, 575:845]
        if roi.size == 0:
            return False
        b = roi[:, :, 0].astype(int)
        g = roi[:, :, 1].astype(int)
        r = roi[:, :, 2].astype(int)
        pink = int(((r > 190) & (b > 110) & (g < 170) & (r - g > 50)).sum())
        return pink >= 300

    def _maybe_capture(self, img: np.ndarray) -> None:
        if not self.cfg.battle_capture or self.capture_dir is None:
            return
        now = time.time()
        if now - self._last_capture < self.cfg.battle_capture_interval_s:
            return
        self._last_capture = now
        imwrite(self.capture_dir / f"{self.name}_battle_{self._cap_index:03d}.png", img)
        self._cap_index += 1

    # ---------- 状态 ----------

    def is_disconnect(self, screen: np.ndarray) -> bool:
        if self.disconnect_tpl is None:
            return False
        gray = cv2.cvtColor(screen, cv2.COLOR_BGR2GRAY) if screen.ndim == 3 else screen
        if gray.shape[0] < self.disconnect_tpl.shape[0] or gray.shape[1] < self.disconnect_tpl.shape[1]:
            return False
        score = float(cv2.matchTemplate(gray, self.disconnect_tpl, cv2.TM_CCOEFF_NORMED).max())
        return score >= 0.80

    def is_busy(self, screen: np.ndarray) -> bool:
        if self.busy_tpl is None:
            return False
        gray = cv2.cvtColor(screen, cv2.COLOR_BGR2GRAY) if screen.ndim == 3 else screen
        if gray.shape[0] < self.busy_tpl.shape[0] or gray.shape[1] < self.busy_tpl.shape[1]:
            return False
        return float(cv2.matchTemplate(gray, self.busy_tpl, cv2.TM_CCOEFF_NORMED).max()) >= 0.80

    def _check_death(self, screen: np.ndarray) -> bool:
        if self.is_busy(screen):
            self.dead = True
            self.log("战斗中提示“通信繁忙/数据更新失败”，点 OK 后转入恢复")
            self.dev.tap(*self.cfg.coord("dialog_ok"))
            time.sleep(1.5)
            return True
        if self.is_disconnect(screen):
            self.dead = True
            self.log("战斗中网络断开，点 OK 后转入恢复流程")
            self.dev.tap(*self.cfg.coord("dialog_ok"))
            time.sleep(1.5)
            return True
        if self.is_dead(screen):
            self.dead = True
            self.log("检测到“使用福泽继续？”弹窗，点【否（退出）】")
            self.dev.tap(*self.cfg.coord("death_exit"))
            time.sleep(0.9)
            # 退出会再弹一次「真的要放弃吗？」确认
            img = self.dev.screenshot()
            gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
            if self.abandon_tpl.shape[0] <= gray.shape[0] and self.abandon_tpl.shape[1] <= gray.shape[1]:
                score = float(cv2.matchTemplate(gray, self.abandon_tpl, cv2.TM_CCOEFF_NORMED).max())
                if score >= 0.75:
                    self.log("确认放弃任务（点【是】）")
                    self.dev.tap(*self.cfg.coord("abandon_yes"))
                    time.sleep(1.0)
            return True
        return False

    def wait_hud(self, timeout: float) -> bool:
        deadline = time.time() + timeout
        while time.time() < deadline:
            try:
                img = self.dev.screenshot()
            except Exception as exc:
                self.log(f"[{self.name}] 等待战斗界面时截图异常: {exc}")
                time.sleep(0.5)
                continue
            if self._check_death(img):
                return False
            if self.hud_visible(img):
                self.start_ts = time.time()
                return True
            time.sleep(0.3)
        return False

    def wait_ready(self, slots: list[int], timeout: float) -> bool:
        deadline = time.time() + timeout
        while time.time() < deadline:
            img = self.dev.screenshot()
            if self._check_death(img):
                return False
            if not self.hud_visible(img):
                time.sleep(0.2)
                continue
            ready = set(self.ready_slots(img))
            if all(s in ready for s in slots):
                return True
            time.sleep(0.15)
        return False

    def wait_win(self, timeout: float, stable: float = 6.0) -> bool:
        deadline = time.time() + timeout
        gone_since = None
        while time.time() < deadline:
            img = self.dev.screenshot()
            if self._check_death(img):
                return False
            if self.hud_visible(img):
                gone_since = None
            else:
                if gone_since is None:
                    gone_since = time.time()
                elif time.time() - gone_since >= stable:
                    return True
            time.sleep(0.4)
        return False

    # ---------- 主流程 ----------

    def run(self, role: str, host_done=None, member_delay: float = 0.0) -> bool:
        """2/1 号位见 READY 就点（可重复）；3/4/5 等齐后按 5→3→4 点一次。"""
        tn = self.cfg.timeouts
        if not self.wait_hud(float(tn.get("battle_load_s", 60))):
            return False
        self.log(f"[{self.name}] 进入战斗，开始监控 2/1 号位")
        self.start_ts = time.time()
        deadline = self.start_ts + float(tn.get("battle_max_s", 150))

        last_tap: dict[int, float] = {}
        last_batch_ts = 0.0
        last_enemy = 0
        fallback_logged = False
        gone_since: float | None = None
        last_report = 0.0

        while time.time() < deadline:
            try:
                img = self.dev.screenshot()
            except Exception as exc:
                self.log(f"[{self.name}] 截图异常: {exc}")
                time.sleep(0.5)
                continue
            if self._check_death(img):
                return False
            self._maybe_capture(img)

            if not self.hud_visible(img):
                if gone_since is None:
                    gone_since = time.time()
                elif time.time() - gone_since >= 6.0:
                    self.log(f"[{self.name}] 画面持续无底栏，判定战斗结束")
                    return True
                time.sleep(0.2)
                continue
            gone_since = None

            ready = self.ready_slots(img)
            now = time.time()
            if ready and now - last_report > 5:
                self.log(f"[{self.name}] READY 号位: {ready}")
                last_report = now

            # 2 / 1 号位：见 READY 就点，带防连点间隔
            for slot in (2, 1):
                if slot in ready and now - last_tap.get(slot, 0.0) > 2.5:
                    self.tap_slot(slot, gap=0.35)
                    last_tap[slot] = time.time()
                    break

            # 敌人身份：用固定头像/名字判断当前是第几个敌人（不依赖血条消失）
            # 开场/技能动画时头像会被遮住，这里保留最后一次确认到的敌人
            detected = self.current_enemy(img)
            if detected and detected != last_enemy:
                last_enemy = detected
                self.log(f"[{self.name}] 当前敌人: {detected} 号")
            enemy_now = last_enemy

            # 3/4/5 门控：
            #   房主：进入二号（头像变为铃奈）后放
            #   队员：房主放完 + 进入三号 boss（头像变为明人）后放
            if role == "host":
                gate_open = enemy_now >= 2
                fallback = 95.0
            else:
                gate_open = host_done is not None and host_done.is_set() and enemy_now >= 3
                fallback = 160.0
            if not gate_open and now - self.start_ts > fallback:
                if not fallback_logged:
                    self.log(f"[{self.name}] 敌人识别缺失，按时间兜底放行 3/4/5")
                    fallback_logged = True
                gate_open = True
            if gate_open and all(s in ready for s in (3, 4, 5)) and now - last_batch_ts > 20:
                try:
                    again = self.ready_slots(self.dev.screenshot())
                except Exception:
                    again = ready
                if all(s in again for s in (3, 4, 5)):
                    self.log(f"[{self.name}] 3/4/5 齐，按 5→3→4 释放")
                    fired_any = False
                    for slot in (5, 3, 4):
                        fired = False
                        wall_deadline = time.time() + 30
                        visible_wait = 0.0
                        last_t = time.time()
                        warned = False
                        while time.time() < wall_deadline:
                            try:
                                img2 = self.dev.screenshot()
                            except Exception:
                                time.sleep(0.3)
                                continue
                            now2 = time.time()
                            dt = now2 - last_t
                            last_t = now2
                            if not self.hud_visible(img2):
                                # 技能动画/剧情会遮住底栏，这段时间不计入等待预算
                                time.sleep(0.25)
                                continue
                            if slot not in self.ready_slots(img2):
                                visible_wait += dt
                                if not warned and visible_wait > 2:
                                    self.log(f"[{self.name}] {slot} 号位暂未 READY，继续等")
                                    warned = True
                                if visible_wait > 8:
                                    break
                                time.sleep(0.25)
                                continue
                            self.tap_slot(slot, gap=0.5)
                            last_tap[slot] = time.time()
                            fired_any = True
                            time.sleep(0.8)
                            try:
                                img3 = self.dev.screenshot()
                            except Exception:
                                fired = True
                                break
                            if not self.hud_visible(img3) or slot not in self.ready_slots(img3):
                                fired = True
                                break
                            self.log(f"[{self.name}] {slot} 号位点了仍 READY，重试")
                        if not fired:
                            self.log(f"[{self.name}] {slot} 号位跳过（可见状态下 8 秒内没等到 READY）")
                    if fired_any:
                        last_batch_ts = time.time()
                        self.record.events.append("slot543")
                        if role == "host" and host_done is not None:
                            host_done.set()
            time.sleep(0.15)

        if self.dead:
            return False
        self.log(f"[{self.name}] 战斗超时（{int(tn.get('battle_max_s', 150))}s）")
        return False
