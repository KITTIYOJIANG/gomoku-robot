# 阶段4：空棋盘背景模型

本阶段为每个标准棋盘交叉点建立独立背景，而不是依赖单一全局阈值。

采集至少 7 帧无棋子的 600×600 标准棋盘后，系统使用逐像素中位数生成 `empty_board_reference`，并为 225 个圆形 ROI 保存灰度均值、标准差、中位数、10/90 分位数、饱和度均值及对应 MAD 稳健波动范围。

模型保存为压缩 NPZ，包含版本、特征定义、网格签名、采集时间和帧数。`EmptyBoardModelService` 启动时自动加载；文件不存在时继续运行并显示 `EMPTY_BACKGROUND_MISSING`，文件损坏时显示 `EMPTY_BACKGROUND_INVALID`。网格配置变化或原图棋盘四角移动超过阈值时提示重新采集。

采集命令：

```bash
python tools/capture_empty_board.py \
  --frames-dir records/empty_board/rectified \
  --output calibration/empty_board_model.npz
```

输入必须是真正无棋子的标准透视帧。当前 README 实拍棋盘上仍有棋子，因此本阶段没有伪造或提交实际空棋盘模型；清空棋盘后应采集真实模型并进行阶段5识别标定。
