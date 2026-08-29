# 上位机改动说明

> 本文档面向队友，说明上位机（玩家应用）这一侧近期做了哪些改动。
> 重点请关注第 3、4、5 节——这些是涉及上/下位机对接的部分。

---

## 1. 改动概览

| 类别 | 内容 |
|---|---|
| UI 功能 | 新增 8 项：落子音效、按钮悬停提示、对局计时器、轮到提示动画、复盘回放、棋谱保存/导出、AI 难度等级、棋盘皮肤切换 |
| UI 细节 | 字号统一调大、"棋盘皮肤"移到棋盘下方、"Operating Mode"改为"模式选择"、状态栏加高 |
| 接口层 | 新增 `gomoku/robot_api.py`：上/下位机接口契约层（8 个接口 + 统一状态码 + canonical point_id） |
| 标定入口 | 新增 `app/calibration_lite/launcher.py`：快速标定公共入口（FROZEN V1 契约） |
| 串口调试 | 新增 `SerialDumpRobot` + GUI"串口调试输出"开关：无真机也能验证上位机→串口 的输出 |
| AI | `ai_logic.py` 难度参数化（简单/标准/困难） |
| 视觉 | `camera_interface.py` 白棋改占比判定、黑棋均值法、环形背景采样；`config.py` 调参 |
| 标定工具 | 修复 `live_calibrate.py` / `getpoint.py`（英文窗口名、点 × 可退出、坐标写文件） |

---

## 2. 文件清单

### 新增文件

| 文件 | 说明 |
|---|---|
| `gomoku/robot_api.py` | 机械臂接口契约层（详见第 3 节） |
| `app/calibration_lite/launcher.py` | 快速标定公共入口（详见第 4 节） |
| `app/__init__.py` / `app/calibration_lite/__init__.py` | 包定义 |
| `calibration_tools/live_calibrate.py` | 棋盘四角手动标定工具（点击标定） |
| `calibration_tools/apriltag_calibrate.py` | AprilTag 自动标定（已否决，保留备用） |
| `camera_preview.py` | 摄像头预览工具 |
| `servo_pump_control.py` | 泵嘴舵机（5 号舵机）控制小工具 |

### 修改文件

| 文件 | 改动 |
|---|---|
| `gomoku/gui_qt.py` | 8 项 UI 功能、界面布局/字号调整、机械臂接入、串口调试开关、快速标定按钮 |
| `gomoku/ai_logic.py` | AI 难度参数化 |
| `gomoku/config.py` | 摄像头编号、标定坐标、识别阈值（当前环境调好的值） |
| `gomoku/camera_interface.py` | 棋子识别逻辑（白=占比法、黑=均值法、背景=中位数） |
| `main.py` | stdout 编码兜底（避免重定向时 GBK 崩溃） |
| `calibration_tools/getpoint.py` | 坐标直接写文件、去掉 emoji、英文窗口名 |

---

## 3. 机械臂接口契约层（`gomoku/robot_api.py`）⭐ 对接重点

上位机不再直接碰 PWM / IK / MoveL / 串口协议 / 气泵 / Golden Anchor，
统一走 8 个接口：

```python
connect()             # 连接机械臂
disconnect()          # 断开（退出软件自动调用）
get_status()          # 当前状态（dict：connected/state/busy/calibration_ready/current_point/error）
place_piece(point_id) # 在指定棋位落子
move_above(point_id)  # 移到棋位上方
home()                # 回安全位
stop()                # 紧急停止
calibration_ready()   # 是否可运行
```

统一状态码：`IDLE / BUSY / CALIBRATION_REQUIRED / UNREACHABLE / SERIAL_ERROR / STOPPED / SUCCESS`
错误码：`NOT_CONNECTED / INVALID_POINT / CALIBRATION_MISSING / MOTION_TIMEOUT`

### point_id 格式（已与队友约定为 canonical 格式）

```
P{row:02d}_{col:02d}

(3,3)   -> P03_03
(7,7)   -> P07_07
(11,11) -> P11_11
```

- 坐标 → point_id：`row_col_to_point_id(row, col)`
- point_id → 坐标：`point_id_to_row_col(point_id)`
- 旧格式 `P77` / `P311` 仅保留只读兼容，不再生成

### 三个实现

| 实现 | 用途 | 启用方式 |
|---|---|---|
| `MockRobot` | 默认，只打印不碰串口 | 默认 |
| `SerialDumpRobot` | 无真机时把指令以协议帧写入串口，供串口助手查看 | GUI 勾选"🔌 串口调试输出" |
| `RealRobot` | 真机桥接（依赖 `gomoku_arm_controller` 仓库） | `GOMOKU_ARM_MOCK=0` + 配置仓库路径 |

> **给控制层队友的提醒**：`RealRobot` 内部目前是桥接 `STM32Controller` 的适配层。
> 你们的真实实现就绪后，只需把控制层命令填进 `RealRobot` 对应方法即可，GUI 与接口无需改动。

---

## 4. 快速标定入口（`app/calibration_lite/launcher.py`）⭐ 对接重点

接口契约（FROZEN V1）：

```python
from app.calibration_lite.launcher import open_quick_calibration
open_quick_calibration()   # -> None
```

调用方（UI）只负责：玩家点击"🎯 快速标定"按钮 → `open_quick_calibration()`。

调用方禁止：直接调 `CalibrationLiteWindow` / `start_quick_calibration()` / 操作 PWM / 串口 / Pump / MoveL / 读取 calibration JSON / 依赖 wizard 内部状态。

标定工具内部自己负责：连接 STM32 → 连接 Camera → 快速标定 → ABOVE 标定 → DROP/MoveL 标定 → 保存标定文件 → 验证。

**当前状态**：`launcher.py` 已按契约写好，内部预留接入点
（尝试 `from .wizard import start_quick_calibration`）。
**控制层就绪后**：把标定实现放入 `app/calibration_lite/wizard.py` 并提供
`start_quick_calibration()`，上位机零改动自动生效。未就绪时点击按钮会友好提示，不崩溃。

---

## 5. 串口调试输出（GUI 开关）

GUI 右侧新增 **"🔌 串口调试输出"** 复选框（视觉同步下方）：

- **勾选** → 上位机指令以协议帧写入串口（COM5），串口助手开 COM6（115200/8N1）即可查看
- **取消** → mock 模式，不碰串口

触发时机与对应输出：

| 上位机操作 | 串口助手收到的帧 |
|---|---|
| 开始对局 | `{#000P1500T1000!#001P1500T1000!#002P1500T1000!#003P1500T1000!#004P1500T1000!#005P0500T1000!}`（全舵机归中+气泵关） |
| AI 落子 | `{#005P2500T0500!}`（吸气）+ `{#005P0500T0500!}`（放气） |
| 退出软件 | `{#005P0500T0500!}`（安全关气泵） |

> 说明：落子动作序列目前是**示意性最小帧**，真实完整动作序列由控制层生成。
> 控制层接入 `RealRobot` 后自动替换，UI 零改动。

---

## 6. 8 项 UI 功能速览

| 功能 | 说明 | 验证方式 |
|---|---|---|
| 落子音效 | 落子/轮到/胜利三种蜂鸣（winsound，无需音频文件） | 落子、胜利时听声音 |
| 按钮悬停提示 | 所有控件有 tooltip | 鼠标悬停任意按钮 |
| 对局计时器 | 状态区显示本局用时 + AI 思考耗时 | 开始对局看计时走动 |
| 轮到提示 | 状态栏金框闪烁提示当前该谁落子 | 对局中观察状态栏 |
| 复盘回放 | 对局结束弹窗 → "📼 复盘回放"，逐步/自动播放 | 终局后点复盘按钮 |
| 棋谱保存 | 对局结束弹窗 → "💾 保存棋谱"，导出 txt 到桌面 | 终局后点保存按钮 |
| AI 难度 | 下拉框：简单/标准/困难 | 切难度后观察 AI 走法强弱 |
| 棋盘皮肤 | 棋盘下方下拉：木质/深蓝/大理石 | 切换看配色 |

---

## 7. 已知待办 / 提醒

- `RealRobot` 依赖 `gomoku_arm_controller` 仓库（不在本机），真机联调前需配置
- `app/calibration_lite/wizard.py` 由控制侧实现（快速标定真实流程）
- `config.py` 中 `MY_REAL_CORNERS` 为当前摄像头摆放下的标定坐标，挪动摄像头需重新标定
