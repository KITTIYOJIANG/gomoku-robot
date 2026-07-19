# 阶段 5：经典四状态棋子识别

本阶段在 `600×600` 标准正视棋盘上增加结构化的 `MODE_CLASSIC` 分类器。每个交叉点独立输出 `EMPTY / BLACK / WHITE / UNKNOWN`、`0~1` 置信度、可解释特征和诊断码；存在不可靠光照或局部异常时，系统宁可输出 `UNKNOWN`，不会把不确定画面伪装成正式棋局。

## 处理链

```text
标准正视棋盘
  -> 固定 15×15 交叉点与圆形 ROI
  -> GRAY / HSV / Lab 特征
  -> 空棋盘背景差分与全局亮度补偿
  -> 经典局部规则 + Hough 圆形候选
  -> 几何和背景一致性复核
  -> CellObservation + BoardSnapshot
```

每个 ROI 至少保留以下特征：平均灰度、中心灰度、暗/亮像素比例、边缘强度、背景均值差、背景中位数差、HSV 饱和度、Lab L、差分轮廓圆度、差分面积、最大连通域面积以及 Hough/旧规则的判定证据。

## 安全策略

- 空棋盘背景缺失时显示 `EMPTY_BACKGROUND_MISSING`，仍可用经典绝对特征运行，但降低空位置信度。
- 空间光照残差超过阈值时显示 `FRAME_LIGHTING_UNSTABLE`，整盘 225 点统一降级为 `UNKNOWN`。
- Hough 圆只接受靠近标准交叉点且中心灰度满足黑/白阈值的候选。
- 旧识别器的结果需要通过背景方向复核，避免棋盘线误判为黑棋、阴影或反光误判为棋子。
- 四角使用裁剪 ROI 和专用白棋补偿，画面边界不会越界崩溃。
- 所有阈值集中在 `config/classic_cell_classifier.json`，没有散落到 UI 或业务逻辑中。

## 运行单图回放

```powershell
.\.venv\Scripts\python.exe tools\classic_classifier_demo.py `
  --image calibration_tools\board_010_random_game.jpg `
  --empty-image calibration_tools\board_001_empty.jpg `
  --corners "72,18;513,28;508,461;74,468" `
  --output docs\assets\vision\classic_classifier_stage5.jpg
```

输出图中，黑棋为蓝边黑圆、白棋为红边白圆、空位为绿色点、未知位置为黄色叉。随机棋局回放结果为黑棋 5、白棋 5、未知 0。

![MODE_CLASSIC structured recognition](assets/vision/classic_classifier_stage5.jpg)

## 验证边界

标准化 10 图回放使用 `board_001_empty.jpg` 建立背景基准：

- 假黑棋：0
- 假白棋：0
- 黑棋命中：19/22
- 白棋命中：11/15
- `board_007_low_light.jpg`：225/225 输出 `UNKNOWN`

上述召回率包含刻意拒绝的低光照样本，因此本阶段强调的是“错误场景不输出虚假棋局”。原始图像空间的既有经典 benchmark 继续保持黑棋 22/22、白棋 15/15、假黑 0、假白 0。时间连续性与落子确认将在后续阶段处理，不在单帧分类器中偷做业务决策。
