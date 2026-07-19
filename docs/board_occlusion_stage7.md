# 阶段 7：棋盘整体遮挡检测

本阶段增加 `BoardOcclusionDetector`，将人手、机械臂、吸盘、袖子、强阴影、摄像头晃动和临时失焦统一转换为可供时序融合与上位机状态机消费的遮挡信号。

## 状态

- `CLEAR`：允许时序融合继续积累并提交正式棋盘；
- `OCCLUDED`：冻结正式棋盘、落子判断、AI 和机械臂目标输出；
- `RECOVERING`：遮挡已经消失，但仍需连续 3 个清晰稳定帧；此时继续冻结。

`set_arm_busy(true)` 会立即进入 `OCCLUDED`。恢复为 `false` 后不会立刻解冻，而是走相同的连续清晰帧恢复路径。

## 检测信号

每帧计算并公开：

- 相对空棋盘背景的大幅变化 ROI 比例；
- 经过全局亮度补偿后的背景差异像素比例；
- 相邻帧运动像素比例；
- 棋盘边缘运动比例；
- 已存在黑白棋突然变为 `EMPTY / UNKNOWN` 的比例；
- Laplacian 清晰度、参考清晰度和清晰度比值；
- AprilTag/棋盘定位是否仍有效；
- `arm_busy` 状态。

普通图像变化至少需要两个信号同时超过阈值。定位丢失、机械臂忙碌、大量已有棋子消失和清晰度骤降属于严重信号，可以单独触发遮挡。全局统一亮度变化在差分前会减去中位亮度偏移，避免正常曝光变化误触发。

所有阈值集中在 `config/board_occlusion.json`。

## 与阶段 6 的接口

```python
occlusion = detector.update(
    standard_board,
    grid,
    raw_snapshot=classification.snapshot,
    stable_snapshot=fusion.stable_snapshot,
    background=empty_board_model,
    localization_valid=localization_ok,
)

temporal = fusion.update(
    classification.snapshot,
    classification.observations,
    board_valid=localization_ok,
    occluded=occlusion.occluded,
)
```

遮挡期间，时序融合只暴露当前 `raw_state` 给调试 UI，不把遮挡帧写入历史，因此不会因手臂经过而删除棋子或产生假落子。

![Whole-board occlusion and recovery](assets/vision/occlusion_stage7.jpg)

实拍回放可视化展示：正常帧为 `CLEAR`；模拟手臂覆盖后为 `OCCLUDED`；移开后经过 `CLEAR 1/3`、`CLEAR 2/3`，直到第三个清晰帧才重新启用正式棋盘。

## 运行演示

```powershell
.\.venv\Scripts\python.exe tools\occlusion_demo.py `
  --output docs\assets\vision\occlusion_stage7.jpg
```

## 测试覆盖

- 正常棋盘不误报；
- 全局亮度变化不误报；
- 大面积动态和静态遮挡；
- 遮挡移开后的三帧恢复迟滞；
- 大量已有棋子消失；
- 棋盘定位丢失；
- 画面突然模糊；
- `arm_busy` 强制冻结；
- 遮挡信号确实阻止时序正式棋盘更新。
