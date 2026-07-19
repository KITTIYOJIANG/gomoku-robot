# 阶段 11：模拟下位机接口

本阶段在上位机仓库内增加 `MockArmTransport`。它不打开串口、不导入下位机控制实现，也不产生关节角度、舵机或 PWM 命令；只模拟未来真实下位机必须实现的高层命令/响应协议。

## 同一抽象

`ArmCommand` 支持：

- `HOME`
- `OBSERVE`
- `PICK_PLACE` / 兼容旧名 `PLACE_STONE`
- `STOP`
- `STATUS`

放置命令必须携带 `(row, col)`，其他命令可以没有棋盘目标。`command_id` 同时作为协议 `sequence`，并提供只读 `row`、`col` 属性。

`ArmResponse` 支持：

- `ACCEPTED`
- `RUNNING`
- `SUCCEEDED`
- `FAILED`
- `TIMEOUT`

响应包含同一个 `sequence`、消息和可选 `error_code`。`ArmTransport` Protocol 只要求 `send(command)` 与 `poll(sequence)`，未来真实串口适配器必须沿用这个边界。

## 模拟流程

```text
AI_MOVE_READY
  -> send PICK_PLACE,row,col
  -> ACCEPTED
  -> RUNNING
  -> SUCCEEDED / DONE
  -> VERIFY_AI_MOVE
```

![Mock lower-controller lifecycle](assets/mock_arm_stage11.jpg)

`DONE` 只说明模拟执行结束，不会直接修改正式棋盘或进入下一回合；阶段 12 必须使用视觉验证目标点。

## 配置与故障注入

`config/mock_arm.json` 集中配置：

- `simulation_mode=true`
- ACK 延迟；
- 执行延迟；
- 确定性失败率和随机种子；
- 是否调用可选的测试棋盘更新回调。

模拟器使用注入时钟，因此测试不需要真实 `sleep`。相同 sequence 的故障结果可复现。重复 sequence、未知 sequence、STOP 取消和模拟棋盘更新失败都有明确错误码。

## 运行演示

```powershell
.\.venv\Scripts\python.exe tools\mock_arm_demo.py `
  --output docs\assets\mock_arm_stage11.jpg
```

## 测试覆盖

- 高层命令目标/sequence 合法性；
- `ACCEPTED -> RUNNING -> SUCCEEDED`；
- 可选测试棋盘只更新一次；
- 确定性模拟失败；
- 未知/重复 sequence；
- STOP 和 STATUS；
- 与阶段 10 状态机联动到 `VERIFY_AI_MOVE`。

本阶段没有修改独立的 `gomoku-arm-controller` 仓库，也没有扩大上位机对底层 PWM 的权限。
