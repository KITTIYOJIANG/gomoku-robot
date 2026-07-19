# Gomoku Robot / 棋眼 Pro

Gomoku Robot 是一个面向真实棋盘人机对弈场景的智能五子棋机器人系统。项目结合五子棋规则引擎、启发式 AI、PyQt 上位机、OpenCV 视觉识别与独立机械臂控制仓库，目标是实现从真实棋盘识别到机器人自主落子的完整闭环。

> 当前仓库负责上位机、视觉识别、棋局建模、AI 决策与棋谱工具。机械臂底层控制已拆分到独立仓库：[gomoku-arm-controller](https://github.com/KITTIYOJIANG/gomoku-arm-controller)，本地路径为 `D:\Projects\gomoku_arm_controller`。

## AprilTag 自动棋盘定位

当前已完成独立的 AprilTag 棋盘定位基线：USB 2.0 Camera 在 `1920×1080` 下识别固定于棋盘四角的 `tag16h5` 标签（`15=左上、16=右上、17=右下、18=左下`），完成几何校验、双向 Homography 和固定 `600×600` 正视棋盘生成。

| Tag ID、四角与棋盘外框 | 标准正视棋盘 |
|---|---|
| ![AprilTag board localization](docs/assets/apriltag_localization/annotated_tags.jpg) | ![Rectified Gomoku board](docs/assets/apriltag_localization/warped_board.jpg) |

真实相机帧验证结果：4/4 标签有效、全部 `hamming=0`、重投影误差 `0.64 px`、定位置信度 `0.84`；完整测试为 `53 passed`，原有黑白棋静态 benchmark 保持零误检。当前仍明确标记 `CAMERA_INTRINSICS_MISSING` 和 `PHYSICAL_LAYOUT_UNCALIBRATED`，尚未宣称毫米级位姿能力。

时序正式定位已经支持连续稳定帧提交、`arm_busy` 冻结、遮挡后重新稳定，以及 camera / image / video / 帧序列四种输入。12 帧 USB 实测从 Tag 不足自动恢复到 `TAG_FULL`，正式定位提交后才启用棋子识别。

| 时序定位状态与正式棋盘外框 | 提交后的 600×600 标准棋盘 |
|---|---|
| ![AprilTag temporal localization](docs/assets/apriltag_localization/temporal_annotated.jpg) | ![Stable rectified board](docs/assets/apriltag_localization/temporal_standard_board.jpg) |

标准棋盘上已建立固定 15×15 交叉点和逐点圆形 ROI，支持边距、XY 偏移、XY 缩放、边缘半径和单点补偿；全部 225 个点都使用统一 `(row, col)` 坐标。

![225 grid intersections and circular ROIs](docs/assets/apriltag_localization/grid_roi_225.jpg)

空棋盘背景模型已支持多帧中位数、225 格独立稳健特征、保存/自动加载、网格变化检查和棋盘移动后重新采集提示。当前实拍棋盘仍有棋子，因此没有提交伪造的空棋盘模型；模型缺失时系统明确显示 `EMPTY_BACKGROUND_MISSING`，清空棋盘后可用采集工具生成真实基准。

经典棋子识别现已在标准正视棋盘中输出 `EMPTY / BLACK / WHITE / UNKNOWN`、逐点置信度和可解释特征。标准化随机棋局回放识别黑棋 5、白棋 5、未知 0；低光照画面整盘降级为 `UNKNOWN`，不会向后续棋局逻辑输出虚假状态。

![MODE_CLASSIC structured four-state recognition](docs/assets/vision/classic_classifier_stage5.jpg)

正式棋盘现在经过逐点多帧融合：普通变化连续 3 个有效帧才提交，棋子消失需要 5 帧；`UNKNOWN`、遮挡、无效棋盘和 `arm_busy` 不会污染正式状态，机械臂结束后必须重新稳定才恢复。

![Per-cell temporal fusion and arm-busy recovery](docs/assets/vision/temporal_fusion_stage6.jpg)

棋盘整体遮挡检测会综合 ROI/背景变化、相邻帧运动、边缘运动、已有棋子消失、清晰度、AprilTag 定位和 `arm_busy`。进入 `OCCLUDED` 后正式棋盘冻结；遮挡移开后连续 3 个清晰帧才恢复。

![Whole-board occlusion detection and recovery](docs/assets/vision/occlusion_stage7.jpg)

棋盘差异验证只允许一个 `EMPTY → HUMAN_COLOR` 变化进入 `verified_board`。多个新棋、棋子消失、颜色变化、轮次/数量异常、`UNKNOWN`、遮挡和 `arm_busy` 都返回明确事件并保留上一份正式棋盘。

![Legal move events and verified-board commit policy](docs/assets/vision/move_validation_stage8.jpg)

五子棋算法现在通过独立安全服务接收 15×15 `BoardSnapshot + ai_color + human_color`，返回带合法性、坐标、评分、原因和耗时的 `MoveResult`。决策优先直接获胜和阻止对手获胜，并具备固定种子、时间预算、输入/输出复核与安全降级。

![Validated and timed Gomoku algorithm decisions](docs/assets/algorithm_stage9.jpg)

上位机已使用显式状态机编排标定、观察、人类落子验证、AI 计算、机械臂 ACK/BUSY 和 AI 落子视觉复核。乱序事件会被拒绝；进入/离开 `ARM_BUSY` 时统一冻结或恢复定位、时序和遮挡模块。

![Explicit upper-host orchestration state machine](docs/assets/host_state_machine_stage10.jpg)

模拟下位机与未来真实接口共用 `ArmCommand / ArmResponse / ArmTransport` 高层边界，支持 `PICK_PLACE,row,col` 的 `ACCEPTED → RUNNING → SUCCEEDED` 生命周期、确定性延迟/故障、STOP 和 STATUS；上位机不会发送六关节 PWM。

![Mock lower-controller high-level lifecycle](docs/assets/mock_arm_stage11.jpg)

机械臂返回 `DONE` 后不会直接提交 AI 落子：目标点必须连续 3 个稳定视觉帧呈现 `EMPTY → AI_COLOR`，且其他 224 点不变，才更新 `verified_board`。目标仍空、错误颜色、意外变化、遮挡和超时都有明确非提交结果。

![AI placement visual verification after arm DONE](docs/assets/ai_move_verification_stage12.jpg)

10 张标注回放的标准正视四状态链路已量化：黑棋召回 86.36%、白棋召回 73.33%、空位准确率 88.34%、整盘完全正确率 30.00%，假黑/假白为 0/0。低光帧整盘 `UNKNOWN` 按错误计数，未用“安全拒绝”掩盖准确率缺口；遮挡误更新和 AI 非法输出均为 0。

![Quantitative recorded replay baseline](docs/assets/replay_metrics_stage13.jpg)

Stage 14 adds bounded per-stage timing, non-blocking camera reconnect handling, and measured frame-processing optimization. Shared full-frame color/edge conversions plus cached read-only ROI masks reduced paired ROI feature extraction average time from 32.95 ms to 28.59 ms (13.24%) and P95 from 45.98 ms to 32.16 ms (30.07%), with bit-identical 225x6 feature output. A bounded run processed 30 replay frames and 5,000 control iterations with two injected disconnect/reconnect cycles and zero frame errors; this is recorded-replay evidence, not a 24-hour live-camera claim.

![Measured optimization and bounded endurance](docs/assets/performance_endurance_stage14.jpg)

实现、运行命令和阶段边界见 [`docs/apriltag_localization_stage1.md`](docs/apriltag_localization_stage1.md)、[`docs/apriltag_temporal_localization_stage2.md`](docs/apriltag_temporal_localization_stage2.md)、[`docs/standard_grid_roi_stage3.md`](docs/standard_grid_roi_stage3.md)、[`docs/empty_board_background_stage4.md`](docs/empty_board_background_stage4.md)、[`docs/classic_cell_recognition_stage5.md`](docs/classic_cell_recognition_stage5.md)、[`docs/temporal_board_fusion_stage6.md`](docs/temporal_board_fusion_stage6.md)、[`docs/board_occlusion_stage7.md`](docs/board_occlusion_stage7.md)、[`docs/legal_move_validation_stage8.md`](docs/legal_move_validation_stage8.md)、[`docs/algorithm_contract_stage9.md`](docs/algorithm_contract_stage9.md)、[`docs/host_state_machine_stage10.md`](docs/host_state_machine_stage10.md)、[`docs/mock_arm_interface_stage11.md`](docs/mock_arm_interface_stage11.md)、[`docs/ai_move_verification_stage12.md`](docs/ai_move_verification_stage12.md)、[`docs/replay_evaluation_stage13.md`](docs/replay_evaluation_stage13.md) 与 [`docs/performance_endurance_stage14.md`](docs/performance_endurance_stage14.md)。

## Overview

长期目标链路：

```text
真实棋盘 / 摄像头图像
  -> OpenCV 棋盘识别
  -> 黑白棋子识别
  -> 15x15 棋盘状态矩阵
  -> 五子棋 AI 决策
  -> 棋盘坐标 row/col
  -> 调用 gomoku-arm-controller
  -> STM32 / 机械臂完成落子
```

English:

Gomoku Robot is a physical-board Gomoku robot host system. The long-term goal is to connect camera-based board recognition, host-side AI decision-making, and STM32-based robotic arm actuation into a complete perception-decision-action loop.

## Repository Boundary

本仓库 `gomoku-robot` 负责：

- 摄像头读取与棋盘图像处理
- 透视变换与 15x15 棋盘状态矩阵生成
- 五子棋规则引擎、AI 决策和 PyQt 上位机 GUI
- 命令行对弈、棋谱记录、棋谱回放和 AI 自对弈实验
- 将 AI 落子结果以 `(row, col)` 形式交给机械臂控制层

独立下位机仓库 [gomoku-arm-controller](https://github.com/KITTIYOJIANG/gomoku-arm-controller) 负责：

- 棋盘坐标合法性检查
- 棋盘坐标到机械臂坐标映射
- STM32 串口协议和 PWM 指令生成
- mock 模式、机械臂示教、硬件标定和动作执行

这种拆分让上位机和机械臂控制可以分别开发、测试和展示。

## Current Status

已完成 / 已具备雏形：

- 五子棋规则引擎：落子、合法性判断、胜负判定、棋盘表示
- 启发式 AI：冲四、堵四、防守活三、浅层搜索
- CLI 人机对弈与本地双人对弈
- AI 自对弈与实验统计
- JSON 棋谱记录与回放
- PyQt 上位机界面
- 摄像头实时读取
- 基于 OpenCV 的透视变换
- 局部亮度差分的黑白棋检测
- 15x15 棋盘状态矩阵更新
- 与独立机械臂控制仓库的适配层
- 机械臂 mock 调用验证

仍在推进：

- 棋盘识别鲁棒性提升
- 真实 STM32 机械臂联调
- 落子误差、识别准确率和完整对局成功率统计
- 视觉模块进一步拆分为 `vision/board_detector.py`、`vision/grid_mapper.py`、`vision/stone_detector.py`

## Key Features

### Game and UI

- CLI human-vs-AI mode
- CLI human-vs-human mode
- PyQt host GUI
- Board rendering and AI decision request
- Game record saving and replay support
- Device integration area for camera and robotic arm status

### AI and Engine

- `GomokuBoard`
  - 15x15 board
  - legal move validation
  - player switching
  - win detection in horizontal, vertical and diagonal directions
- `HeuristicAI`
  - one-move win detection
  - opponent immediate-win blocking
  - open-three defense
  - window-based heuristic scoring
  - shallow minimax-style search
- `RandomAI`
  - random legal move baseline

### Recording and Experiments

- JSON kifu-style game record
- CLI replay
- AI self-play experiments:
  - Heuristic vs Heuristic
  - Heuristic vs Random
  - Random vs Heuristic

## Tech Stack

- Python
- OpenCV
- NumPy
- PyQt5
- pyserial
- pytest
- STM32 / servo controller

## Project Structure

```text
gomoku-robot/
├─ README.md
├─ requirements.txt
├─ main.py
├─ gomoku/
│  ├─ __init__.py
│  ├─ core.py
│  ├─ ai.py
│  ├─ ai_logic.py
│  ├─ cli.py
│  ├─ gui_qt.py
│  ├─ camera_interface.py
│  ├─ config.py
│  ├─ record.py
│  ├─ replay.py
│  ├─ selfplay.py
│  ├─ ai_debug.py
│  └─ stm32_controller.py
├─ calibration_tools/
├─ arm/
├─ docs/
├─ tests/
└─ records/
```

## Setup

Recommended Python version: Python 3.9+

Install dependencies:

```bash
pip install -r requirements.txt
```

Recommended local layout:

```text
D:/Projects/gomoku_project
D:/Projects/gomoku_arm_controller
```

## Usage

### Run the Host GUI

```bash
python main.py
```

By default, the arm controller adapter uses mock mode to avoid moving real hardware accidentally:

```bash
set GOMOKU_ARM_MOCK=1
python main.py
```

To use real serial control after hardware is ready:

```bash
set GOMOKU_ARM_MOCK=0
python main.py
```

### Run CLI Gomoku

```bash
python -m gomoku.cli
```

Supported input formats:

- `H8`
- `8 8`

### Run AI Self-Play

```bash
python -m gomoku.selfplay
```

### Run Record Replay

```bash
python -m gomoku.replay
```

### Run AI Debug Cases

```bash
python -m gomoku.ai_debug
```

### Run Tests

```bash
python -m pytest tests
```

## Arm Controller Integration Test

Run inside this repository:

```bash
python -c "from gomoku.stm32_controller import STM32Controller; c=STM32Controller(); c.execute_move(7, 7); c.close()"
```

Run directly inside the arm controller repository:

```bash
python -m arm_controller.cli place --row 7 --col 7 --mock
```

## AI Design

The current `HeuristicAI` follows these principles:

1. Forcing moves first
   - If there is a one-move win, play it.
   - If the opponent has a one-move win, block it immediately.

2. Open-three defense
   - Scan length-5 windows for open-three patterns.
   - Prefer to block such patterns at their endpoints.

3. Heuristic evaluation
   - Count player and opponent stones in each 5-cell window.
   - Ignore blocked windows occupied by both sides.
   - Reward longer chains and heavily penalize opponent 3/4-in-a-row threats.

4. Shallow search
   - Simulate my move and the opponent's strongest reply.
   - Choose the move with the best score under this worst-case response.

## Hardware and Vision Plan

### Camera and Vision

The planned vision pipeline is:

- detect board area
- apply perspective transform
- locate 15x15 grid points
- detect black and white stones
- output a board matrix where `0 = empty`, `1 = black`, `2 = white`
- synchronize the recognized state with `GomokuBoard` and the PyQt GUI

### STM32 and Robotic Arm

The planned host-to-arm protocol is:

```text
P x y\n
OK x y\n
ERR code\n
```

The host project sends board coordinates. The standalone arm controller handles coordinate mapping, serial commands, PWM actions, calibration and hardware safety.

## Documentation

- `docs/arm_controller_integration.md`: boundary between this host project and the standalone arm controller.

## Resume Description

中文：

- 开发面向真实棋盘人机对弈场景的智能五子棋机器人上位机系统，集成 PyQt GUI、OpenCV 棋盘识别、15x15 棋盘状态矩阵生成、启发式 AI 决策、棋谱记录/回放与独立机械臂控制适配层。
- 将机械臂底层控制从上位机仓库中解耦，设计为独立下位机控制仓库 `gomoku-arm-controller`，通过抽象棋盘坐标 `(row, col)` 完成上位机与 STM32 机械臂控制层的边界划分。

English:

- Developed the host-side software for a physical Gomoku robot system, integrating a PyQt GUI, OpenCV-based board recognition, 15x15 board-state modeling, heuristic AI decision-making, game recording/replay, and an adapter to a standalone robotic arm controller.
- Decoupled low-level robotic arm control from the host application by defining a clean board-coordinate interface between the vision/AI system and the STM32-based actuation layer.

## Roadmap

- Improve board recognition robustness
- Split vision logic into standalone modules
- Add benchmark images and recognition accuracy statistics
- Add integration examples with `gomoku-arm-controller`
- Complete real STM32 mechanical arm placement validation
- Record placement error, recognition accuracy and full-game success rate
