# 阶段 6：多帧融合与 UNKNOWN 机制

本阶段禁止单帧分类结果直接修改正式棋盘。`TemporalBoardFusion` 为 225 个交叉点分别维护有限时间窗口，并将原始状态、正式稳定状态和证据强度明确分开。

## 每点状态

每个交叉点公开：

- `raw_state`：当前帧原始分类；
- `stable_state`：可供后续流程读取的正式状态；
- `confidence`：正式状态的平均证据置信度；
- `stable_count`：当前候选的连续有效帧数；
- `last_change_time`：正式状态最近提交时间；
- `vote_ratio`、`average_confidence`；
- 有效样本数和 `UNKNOWN` 样本数。

## 提交规则

默认窗口为最近 7 帧。普通状态变化至少需要 3 个连续有效样本、置信度加权票比不低于 `0.65`，且平均置信度不低于 `0.60`。`UNKNOWN` 会进入诊断历史，但不参与多数投票，也不会打断相同有效状态的连续证据。

棋子变回空位需要 5 个连续有效样本，防止一帧漏检删除已经存在的棋子。正式更新前还可以注入 `transition_guard(before, proposed)`；阶段 8 的合法落子验证将通过这个接口接入，而不是耦合进视觉滤波器。

所有阈值集中在 `config/temporal_board_fusion.json`。

## 冻结与恢复

以下情况只更新 UI 可见的 `raw_state`，不写入投票历史，也不改变正式棋盘：

- `board_valid=false`；
- `occluded=true`；
- `set_arm_busy(true)`。

`set_arm_busy(false)` 后会清空受污染的短期历史，进入 `ARM_RECOVERY_WARMUP`。只有 225 个点都重新满足稳定条件后才退出恢复状态。

![Temporal cell fusion timeline](assets/vision/temporal_fusion_stage6.jpg)

图中 F1 只有一帧黑棋证据，正式状态保持空位；F2 的 `UNKNOWN` 被过滤；F4 在第三个有效黑棋样本后提交。F5 的单帧空位和 F6 的 `UNKNOWN` 都不会删除棋子。F8～F9 为机械臂忙碌冻结期，F10～F12 重新积累三帧，随后恢复 READY。

## 运行演示

```powershell
.\.venv\Scripts\python.exe tools\temporal_fusion_demo.py `
  --output docs\assets\vision\temporal_fusion_stage6.jpg
```

## 测试覆盖

- 单帧不提交；
- 连续三帧后提交；
- `UNKNOWN` 过滤；
- 黑白棋不会因一帧 `EMPTY` 消失；
- 删除迟滞为五帧；
- 低置信度拒绝；
- `board_valid`、遮挡和 `arm_busy` 冻结；
- 机械臂结束后的重新稳定；
- 非法状态转换守卫；
- 必须提供 225 个唯一交叉点观测。
