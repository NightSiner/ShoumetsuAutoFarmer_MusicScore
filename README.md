# 消灭都市三开自动刷本

MuMu 模拟器三开跑《消灭都市》联机活动关卡的 UI 自动化脚本：ADB 后台点击 + 截图识别，自动建房 / 加入、按技能 READY 状态释放技能、结算后回大厅、连续刷本，并处理掉线、闪退、通信失败等异常。

> 仅供个人学习与研究使用，**禁止商用**，详见 [DISCLAIMER.md](DISCLAIMER.md) 与 [LICENSE](LICENSE)。

## 功能

- 三实例并行：ADB 后台点击，不抢鼠标，窗口可遮挡
- 自动流程：联机大厅 → 创建私密房间 → 队员输房号加入 → 准备 → 开始 → 战斗 → 结算 → 回大厅 → 下一局
- 战斗策略：2/1 号位见 READY 就点（可重复）；3/4/5 号位在指定波次后按 5→3→4 释放，点是后校验是否真正释放
- 异常处理：加入失败重试、掉线/通信失败弹窗、死亡放弃、结算卡住、游戏被踢出后自动重新进入
- 无人值守：内置看门狗 + 守护循环，进程卡死自动重启

## 环境要求

| 项目 | 要求 |
|---|---|
| 系统 | Windows 10 / 11 |
| 模拟器 | MuMu 模拟器 12（Android 12），三开 |
| 游戏 | 《消灭都市》客户端，画面 960x480 横屏 |
| Python | 3.10+（需要 `opencv-python`、`numpy`） |

## 快速开始

```powershell
# 1. 安装依赖
pip install -r requirements.txt

# 1.5 如果模拟器分辨率不是 960x480，一键统一（桌面窗口大小不影响识别）
python tools\set_instance_resolution.py --check
python tools\set_instance_resolution.py --restart

# 2. 修改 config.toml：adb 路径、招募号、实例端口（见 docs/使用手册.md）

# 3. 双击或命令行运行（已内置 PYTHONPATH，不依赖环境变量）
start_farm.bat          :: 无限连刷，退出后 10 秒自动重启
start_farm.bat 20       :: 只刷 20 局

# 3. 先做识别自检（不开局、不点击）
.\run.bat detect

# 4. 只走建房/加入，不点技能（不消耗燃料）
$env:PYTHONPATH='src'; $env:PYTHONIOENCODING='utf-8'
python -m shoumetsu.run --runs 1 --dry-run

# 5. 正式连刷（--runs 0 = 无限）
python -m shoumetsu.run --runs 20
```

## 目录结构

```
config.toml            配置（先从示例入手改）
run.bat                快捷入口（已设置 PYTHONPATH）
src/shoumetsu/         主程序
  config.py            配置加载
  device.py            ADB 封装（截图/点击/输入）
  vision.py            模板匹配
  flow.py              大厅/房间/结算流程
  battle.py            战斗技能控制
  agent.py             单实例执行代理
  run.py               命令行入口与多局循环
assets/templates/      界面识别模板（游戏 UI 截图）
tools/                 录制、截图、模板裁剪、诊断工具
runs/                  运行产物（日志、截图、汇总），已加入 .gitignore
docs/使用手册.md        详细操作手册
```

## 配置要点

- `[adb] executable / manager`：指向你本机 MuMu 的 `adb.exe` 与 `MuMuManager.exe`
- `[room] code`：房主账号固定的招募号（5 位数字）
- `[[instances]] serial / vm_index / role`：三个实例的 ADB 端口与角色（host = 房主）
- `[[probes]] / [coords]`：界面模板与点击坐标，默认按 960x480 标定
- `[battle] slot_x / skill_y`：底部 5 个技能位的坐标
- `[timeouts] battle_max_s`：单场战斗上限（默认 300 秒）
- `[debug] battle_capture`：调试用，每 2 秒存战斗截图（长期挂机建议关闭）

详细步骤、标定方法和排障请看 [docs/使用手册.md](docs/使用手册.md)。

## 免责声明

本项目仅用于个人学习与自动化技术研究，禁止商业使用。使用本脚本可能违反游戏用户协议并导致账号处罚，风险由使用者自行承担。详见 [DISCLAIMER.md](DISCLAIMER.md)。
