# 阶段 10：上位机状态机

本阶段新增显式 `HostStateMachine`，把视觉观察、人类落子、AI 计算、机械臂任务和视觉复核的顺序从主循环条件分支中抽离。

## 状态

```text
INIT
CALIBRATION_REQUIRED
OBSERVE
BOARD_UNSTABLE
WAIT_HUMAN
VALIDATE_HUMAN_MOVE
AI_THINKING
AI_MOVE_READY
WAIT_ARM_ACK
ARM_BUSY
VERIFY_AI_MOVE
GAME_OVER
ERROR
```

主流程只有在事件顺序正确时才迁移：

```text
INIT -> OBSERVE -> WAIT_HUMAN -> VALIDATE_HUMAN_MOVE
     -> AI_THINKING -> AI_MOVE_READY -> WAIT_ARM_ACK
     -> ARM_BUSY -> VERIFY_AI_MOVE -> WAIT_HUMAN
```

不存在的状态/事件组合返回 `accepted=false` 和 `INVALID_EVENT_FOR_STATE`，状态保持不变。`RESET`、`FATAL_ERROR`、`GAME_FINISHED` 和 `CALIBRATION_LOST` 是明确的全局事件。

![Upper-host state machine](assets/host_state_machine_stage10.jpg)

## `arm_busy` 原子传播

状态机可以注入阶段 2 定位器、阶段 6 时序融合器和阶段 7 遮挡检测器的 `set_arm_busy(bool)`：

```python
machine = HostStateMachine(
    config,
    arm_busy_setters=(
        localizer.set_arm_busy,
        temporal_fusion.set_arm_busy,
        occlusion_detector.set_arm_busy,
    ),
)
```

进入 `ARM_BUSY` 时统一发送 `true`，离开时统一发送 `false`。如果任一传播失败，已经成功调用的 setter 会回滚，状态机进入 `ERROR`，不会在部分模块冻结、部分模块继续工作的危险状态下运行。

## 可审计历史

每次有效或无效 dispatch 都记录：序号、源状态、目标状态、事件、是否接受、原因、时间戳和只读 payload。历史长度由 `config/host_state_machine.json` 限制，避免长期运行无限增长。

## 运行演示

```powershell
.\.venv\Scripts\python.exe tools\host_state_demo.py `
  --output docs\assets\host_state_machine_stage10.jpg
```

## 测试覆盖

- 完整人类落子 → AI → 机械臂 → 视觉复核路径；
- 缺少标定；
- 棋盘不稳定与恢复；
- 乱序事件拒绝；
- 游戏结束、错误、标定丢失和重置；
- 机械臂失败时解除冻结；
- `arm_busy` 传播失败回滚；
- 有界历史。

本阶段只定义编排顺序，不实现下位机延迟和 DONE 响应；模拟下位机属于阶段 11。
