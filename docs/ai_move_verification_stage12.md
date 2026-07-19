# 阶段 12：AI 落子后的视觉验证

本阶段新增 `AiMoveVerifier`。机械臂模拟或真实返回 `DONE` 后，上位机只进入 `VERIFY_AI_MOVE`；只有摄像头连续证明目标落子正确，才更新 `verified_board` 并进入下一回合。

## 会话输入

```python
verifier.start(
    ExpectedAiMove(row=7, col=8, color=CellState.WHITE, issued_at=now),
    before_board=verified_board,
)
```

启动时要求目标在命令前确实为 `EMPTY`，并且命令前正式棋盘不含 `UNKNOWN`。

随后每个已完成遮挡恢复和时序稳定的视觉帧送入：

```python
result = verifier.observe(
    stable_snapshot,
    observations,
    board_stable=True,
    board_occluded=False,
    observed_at=frame_time,
)
```

## 成功条件

- 目标点唯一发生 `EMPTY -> AI_COLOR`；
- 其他 224 个位置保持不变；
- 目标点置信度达到阈值；
- 棋盘没有 `UNKNOWN`；
- 没有遮挡；
- 同一正确结果连续出现 3 帧；
- 未超过 5 秒验证时限。

成功返回 `VERIFIED`，`committed_board` 才指向新棋盘。前两帧仍为 `VERIFYING`，正式棋盘继续保持命令前状态。

![Post-arm visual verification](assets/ai_move_verification_stage12.jpg)

## 明确的非提交结果

- `VERIFY_TIMEOUT`
- `TARGET_EMPTY`
- `WRONG_COLOR`
- `UNEXPECTED_BOARD_CHANGE`
- `BOARD_OCCLUDED`

目标空、颜色错误和其他位置变化也要求连续 3 个稳定帧才成为终止失败，避免一帧视觉噪声误判。遮挡和时序不稳定帧只暂停并清空证据，不立即相信或否定机械臂；若一直无法恢复，最终由 `VERIFY_TIMEOUT` 终止。

配置集中在 `config/ai_move_verification.json`。

## 状态机结合

```text
ARM_DONE
  -> VERIFY_AI_MOVE
  -> VERIFIED: AI_MOVE_VERIFIED -> WAIT_HUMAN
  -> terminal failure: AI_MOVE_VERIFY_FAILED -> ERROR
```

## 运行演示

```powershell
.\.venv\Scripts\python.exe tools\ai_move_verification_demo.py `
  --output docs\assets\ai_move_verification_stage12.jpg
```

## 测试覆盖

- DONE 后 1～2 帧不提交，第 3 帧提交；
- 目标仍空；
- 颜色错误；
- 非目标点变化；
- 遮挡和不稳定帧暂停/清零；
- 验证超时；
- 低置信度拒绝积累；
- 命令前目标非空拒绝启动；
- 成功后状态机回到 `WAIT_HUMAN`。
