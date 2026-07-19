# 阶段 8：棋盘差异与合法落子检测

本阶段新增与 OpenCV、摄像头和 UI 完全解耦的 `FormalBoardVerifier`。它只比较 `BoardSnapshot`，把时序稳定棋盘视为候选，不会把临时识别结果直接写进 `verified_board`。

## 四份棋盘状态

- `previous_board`：上一次成功提交之前的正式棋盘；
- `candidate_board`：最近送入验证器的候选棋盘，包括被拒绝的候选；
- `verified_board`：唯一允许提供给棋局算法和机械臂上层逻辑的正式棋盘；
- 阶段 6 的 `stable_snapshot`：视觉时序层输出，通过验证后才能成为 `verified_board`。

验证器继续提供 `get_board()`、`get_cell(row,col)`、`get_diff()`、黑白计数、重置、JSON 保存和加载。所有模块统一使用左上角 `(0,0)`、`row` 向下、`col` 向右。

## 标准事件

- `NO_CHANGE`
- `ONE_LEGAL_MOVE`
- `MULTIPLE_CHANGES`
- `PIECE_DISAPPEARED`
- `COLOR_CHANGED`
- `TURN_INVALID`
- `BOARD_UNSTABLE`
- `BOARD_OCCLUDED`

只有一个 `EMPTY -> HUMAN_COLOR` 变化、轮次正确、黑白数量关系正确、置信度达标且棋盘未遮挡时，才返回 `ONE_LEGAL_MOVE` 并提交正式棋盘。其他事件全部保留上一份 `verified_board`。

合法事件同时生成：

```python
HumanMove(
    row=7,
    col=7,
    color=CellState.BLACK,
    confidence=0.93,
    timestamp=frame_time,
)
```

阈值位于 `config/move_validation.json`。默认不允许正式候选中包含任何 `UNKNOWN`，落子点置信度不得低于 `0.60`，并执行黑棋先手的数量关系：`black == white` 或 `black == white + 1`。

## 与时序融合结合

验证器提供无副作用的 `transition_guard(...)`。阶段 6 在准备提交新稳定棋盘时可以先调用守卫；一次出现两个新棋子等非法变化会被拒绝，时序正式状态继续保持旧棋盘。之后上位机仍通过 `evaluate(...)` 生成结构化 `HumanMove` 并更新 `verified_board`。

![Legal move validation events](assets/vision/move_validation_stage8.jpg)

图中只有单个合法黑棋和白棋进入正式棋盘；无变化、一次两个新棋、棋子消失和遮挡帧都明确拒绝，且拒绝不会污染后续合法事件。

## 运行演示

```powershell
.\.venv\Scripts\python.exe tools\move_validation_demo.py `
  --output docs\assets\vision\move_validation_stage8.jpg
```

## 测试覆盖

- 无变化；
- 连续合法黑/白落子；
- 多个变化；
- 棋子消失；
- 黑白互换；
- 非人类回合和颜色错误；
- 黑白棋数量/轮次异常；
- `UNKNOWN`、时序不稳定、遮挡和 `arm_busy`；
- 落子点置信度不足；
- 保存、加载、重置；
- 阶段 6 守卫阻止非法多落子提交。
