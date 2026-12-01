"""ADB 设备封装：连接、截图、点击、输入、按键。"""

from __future__ import annotations

import struct
import subprocess
import time

import cv2
import numpy as np

CREATE_NO_WINDOW = 0x08000000


class AdbError(RuntimeError):
    pass


class Device:
    """单个 MuMu 实例，通过 127.0.0.1:<port> 寻址。"""

    def __init__(self, name: str, serial: str, adb_path: str, timeout: float = 20.0) -> None:
        self.name = name
        self.serial = serial
        self.adb_path = adb_path
        self.timeout = timeout
        self._last_screen: np.ndarray | None = None

    # ---------- 底层 ----------

    def _run(self, args: list[str], binary: bool = False, timeout: float | None = None) -> bytes | str:
        cmd = [self.adb_path, "-s", self.serial, *args]
        try:
            proc = subprocess.run(
                cmd,
                capture_output=True,
                timeout=timeout or self.timeout,
                creationflags=CREATE_NO_WINDOW,
            )
        except FileNotFoundError as exc:
            raise AdbError(
                f"{self.name}: 找不到 adb 可执行文件 {self.adb_path}，"
                "请修改 config.toml 的 [adb] executable（指向 MuMu 安装目录下 shell/adb.exe）"
            ) from exc
        except subprocess.TimeoutExpired as exc:
            raise AdbError(f"{self.name}: adb 超时 {args}") from exc
        if not binary and proc.returncode != 0:
            err = proc.stderr.decode("utf-8", "replace").strip()
            raise AdbError(f"{self.name}: adb 失败 {args}: {err}")
        if binary:
            if proc.returncode != 0 or not proc.stdout:
                err = proc.stderr.decode("utf-8", "replace").strip()
                raise AdbError(f"{self.name}: adb 失败 {args}: {err}")
            return proc.stdout
        return proc.stdout.decode("utf-8", "replace").strip()

    # ---------- 连接 ----------

    def connect(self) -> bool:
        """确保设备在线；失败返回 False。会顺带启动 adb server。"""
        if not self.serial.startswith("127.0.0.1"):
            return True
        subprocess.run(
            [self.adb_path, "start-server"],
            capture_output=True,
            timeout=30,
            creationflags=CREATE_NO_WINDOW,
        )
        subprocess.run(
            [self.adb_path, "connect", self.serial],
            capture_output=True,
            timeout=30,
            creationflags=CREATE_NO_WINDOW,
        )
        return self.is_online()

    def is_online(self) -> bool:
        try:
            out = subprocess.run(
                [self.adb_path, "devices"],
                capture_output=True,
                timeout=15,
                creationflags=CREATE_NO_WINDOW,
            ).stdout.decode("utf-8", "replace")
        except subprocess.TimeoutExpired:
            return False
        for line in out.splitlines():
            parts = line.split()
            if len(parts) >= 2 and parts[0] == self.serial and parts[1] == "device":
                return True
        return False

    def reconnect(self) -> bool:
        subprocess.run(
            [self.adb_path, "disconnect", self.serial],
            capture_output=True,
            timeout=15,
            creationflags=CREATE_NO_WINDOW,
        )
        return self.connect()

    # ---------- 画面 ----------

    def screenshot(self) -> np.ndarray:
        """抓一帧 BGR 图。优先 raw（约 260~310ms），失败退回 PNG。"""
        raw = self._run(["exec-out", "screencap"], binary=True)
        if len(raw) >= 16:
            w, h, fmt = struct.unpack("<III", raw[:12])
            need = w * h * 4
            if fmt == 1 and len(raw) >= need + 16:
                arr = np.frombuffer(raw[16 : 16 + need], dtype=np.uint8).reshape(h, w, 4)
                img = cv2.cvtColor(arr, cv2.COLOR_RGBA2BGR)
                self._last_screen = img
                return img
        png = self._run(["exec-out", "screencap", "-p"], binary=True)
        img = cv2.imdecode(np.frombuffer(png, dtype=np.uint8), cv2.IMREAD_COLOR)
        if img is None:
            raise AdbError(f"{self.name}: 截图解码失败")
        self._last_screen = img
        return img

    def screen_size(self) -> tuple[int, int]:
        out = self._run(["shell", "wm", "size"])
        # 形如 Physical size: 480x960 / Override size: 960x480
        size = None
        for line in out.splitlines():
            if ":" in line and "x" in line:
                text = line.split(":", 1)[1].strip()
                try:
                    w, h = (int(n) for n in text.split("x"))
                    size = (w, h)
                except ValueError:
                    continue
        if size is None:
            raise AdbError(f"{self.name}: 无法解析屏幕尺寸: {out}")
        return size

    # ---------- 操作 ----------

    def tap(self, x: int, y: int) -> None:
        self._run(["shell", "input", "tap", str(int(x)), str(int(y))])

    def swipe(self, x1: int, y1: int, x2: int, y2: int, ms: int = 300) -> None:
        self._run(
            ["shell", "input", "swipe", str(int(x1)), str(int(y1)), str(int(x2)), str(int(y2)), str(int(ms))]
        )

    def text(self, value: str) -> None:
        # input text 不接受空格，空格需写成 %s
        self._run(["shell", "input", "text", value.replace(" ", "%s")])

    def keyevent(self, code: int | str) -> None:
        self._run(["shell", "input", "keyevent", str(code)])

    def launch_app(self, package: str, wait: float = 0.0) -> None:
        self._run(["shell", "monkey", "-p", package, "-c", "android.intent.category.LAUNCHER", "1"])
        if wait:
            time.sleep(wait)
