# 阶段 13：回放测试与量化评估

本阶段新增统一 `ReplayMetricAccumulator` 和可重复执行的回放命令。准确率不再凭调试图肉眼宣布，而是由 `calibration_tools/label.txt` 的 10 张标注图片逐 ROI 计算。

## 一键运行

```powershell
.\.venv\Scripts\python.exe tools\evaluate_replay.py
```

输出：

- `reports/stage13_replay_metrics.json`：机器可读、带 schema version；
- `reports/stage13_replay_metrics.md`：审查报告；
- `docs/assets/replay_metrics_stage13.jpg`：README 展示图。

![Recorded replay metrics](assets/replay_metrics_stage13.jpg)

## 当前实测基线

| 指标 | 结果 |
|---|---:|
| 记录帧读取与参考角点透视成功率 | 100.00% |
| 黑棋 ROI 召回率 | 86.36%（19/22） |
| 白棋 ROI 召回率 | 73.33%（11/15） |
| 空位 ROI 准确率 | 88.34% |
| 整盘完全正确率 | 30.00%（3/10） |
| 假黑棋 / 假白棋 | 0 / 0 |
| 合法新落子场景检测率 | 100.00% |
| 3 帧稳定时间（30 fps 回放） | 66.67 ms |
| 遮挡期间正式棋盘误更新 | 0 |
| AI 非法落子 | 0 |
| 非法棋盘进入 AI 并输出有效落子 | 0 |
| 崩溃 | 0 |

处理平均和 p95 耗时会随机器负载变化，因此以每次生成的 JSON/Markdown 为准，不在说明文档中固化为性能承诺。

## 口径说明

- 本数据集没有 AprilTag 标签。表中的 100% 是“图片成功读取并使用记录的参考四角完成透视”的成功率，不是 AprilTag 检测率。
- `board_007_low_light.jpg` 被安全策略整盘降级为 `UNKNOWN`。评估时 `UNKNOWN` 按识别错误计入，因此当前召回率和整盘准确率真实反映安全拒绝的代价。
- 原始图像空间的既有经典 benchmark 仍由 `tests/test_vision_benchmark_dataset.py` 约束为黑 22/22、白 15/15、假黑 0、假白 0；阶段 13 的数字针对新的标准正视棋盘四状态链路，两者不能混称。
- 新落子、时序稳定、遮挡冻结和 AI 安全计数来自确定性场景回放；工具在 notes 中明确记录，未伪装成真实相机长时数据。

## 聚合器能力

`ReplayMetricAccumulator` 可用于后续图片、视频和帧序列，统一累计：棋盘定位、黑/白/空 ROI、整盘、落子检测、稳定耗时、遮挡误更新、AI 非法输出、非法棋盘 AI 决策、平均/p95 耗时、崩溃和连续运行时间。

## 测试覆盖

- ROI 与整盘正确率；
- 假黑/假白；
- 落子、稳定、遮挡、AI 和崩溃计数；
- 平均与线性插值 p95；
- 版本化 JSON；
- 负耗时拒绝。

当前最明显的量化缺口是标准正视链路在低光和反光场景的召回率；安全计数为零，但准确率尚未达到可宣称完成的水平。阶段 14 优先优化重复计算和长时运行观测，不通过放宽规则制造假阳性。
