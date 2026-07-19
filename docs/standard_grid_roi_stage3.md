# 阶段3：标准棋盘 15×15 交叉点与 ROI

交叉点现在只在 AprilTag 生成的标准正视棋盘中确定性生成，不再依赖原始相机像素或每帧重新找线。坐标统一为左上 `(0,0)`、row 向下、col 向右。

配置文件 `config/vision_grid.json` 提供 `board_margin_x/y`、`grid_offset_x/y`、`grid_scale_x/y`、`roi_radius`、`center_radius`、`edge_radius` 和逐格覆盖。ROI 使用圆形掩膜，边缘 ROI 自动裁剪；初始化时强制 ROI 直径小于最小格距，防止相邻棋子进入同一 ROI。

运行：

```bash
python tools/grid_roi_demo.py --image standard_board.jpg --output grid_rois.jpg --show
```

调试图绘制全部 225 个交叉点、圆形 ROI 和 row/col 编号；点击任意点会输出该 ROI 的灰度均值、标准差、极值和有效像素数。

自动验收覆盖：固定 15×15、坐标方向、边距/偏移/缩放、逐格补偿、边角裁剪、圆形掩膜、ROI 间隔约束、最近点选择和 225 点可视化。
