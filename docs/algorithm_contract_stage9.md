# 阶段 9：五子棋算法输入输出标准化

本阶段保留已有 `HeuristicAI`，在其外部增加 `GomokuAlgorithmService` 安全边界。算法只接收领域对象，不导入 OpenCV、摄像头或 UI。

## 标准输入

```python
result = service.decide(
    verified_board,
    ai_color=CellState.WHITE,
    human_color=CellState.BLACK,
)
```

输入在计算前检查：

- 必须是固定 15×15 `BoardSnapshot`；
- 不允许 `UNKNOWN`；
- AI 与人类颜色必须是不同的黑/白色；
- 黑白数量必须满足黑棋先手规则；
- 必须轮到 AI；
- 棋局不能已经五连结束；
- 棋盘必须仍有合法空位。

## 标准输出

沿用阶段 1 的 `MoveResult`，并补充兼容属性：

```text
valid / ok
row
col
move
score
reason
elapsed_ms
```

成功结果在返回前再次检查坐标范围和目标空位。算法异常、非法输入或非法输出都返回 `valid=false` 和明确原因，不会输出可被机械臂误用的坐标。

## 决策优先级

1. `DIRECT_WIN`：当前一步直接获胜；
2. `BLOCK_IMMEDIATE_WIN`：阻止对方下一步直接获胜；
3. `BLOCK_OPEN_THREE`：阻断开放三连威胁；
4. 候选点启发式评分与有限浅层搜索；
5. 超时后从已经完成的最佳结果或中心邻近合法点安全降级。

候选点继续限制在已有棋子周围，不在整个 15×15 空棋盘无约束暴力搜索。`config/gomoku_algorithm.json` 集中配置 250 ms 时间预算、固定随机种子、候选半径和最大搜索候选数。同一棋盘和同一配置使用棋盘摘要派生局部随机种子，因此结果可复现且不污染进程全局随机状态。

`last_trace` 保存候选数、决策分支、坐标和评分，方便 UI/日志展示。

![Gomoku algorithm decision contract](assets/algorithm_stage9.jpg)

演示覆盖中心开局、直接获胜、阻止直接获胜、`0.001 ms` 极限超时安全降级，以及含 `UNKNOWN` 输入的明确拒绝。绿色十字为经过输出复核的合法目标。

## 运行演示

```powershell
.\.venv\Scripts\python.exe tools\algorithm_demo.py `
  --output docs\assets\algorithm_stage9.jpg
```

## 测试覆盖

- 空棋盘中心落子；
- 一步获胜优先；
- 阻止对手一步获胜；
- 固定种子确定性；
- `UNKNOWN`、数量异常、轮次错误和已结束棋局；
- 输出一定在棋盘内且目标为空；
- 极短时间预算仍只返回合法坐标；
- 决策原因、评分、耗时和 trace 可用。
