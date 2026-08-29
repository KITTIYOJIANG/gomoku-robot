"""实时摄像头棋盘四角标定工具。

用法：python calibration_tools/live_calibrate.py
在弹出的画面里用鼠标依次点击棋盘最外圈 4 个交叉点（顺序任意，程序自动排序）。
点满 4 个点后按任意键退出，程序会打印可直接粘贴进 gomoku/config.py 的坐标。
"""

import sys
from pathlib import Path

import cv2
import numpy as np

# 让脚本能 import 到 gomoku 包
PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from gomoku import config  # noqa: E402

clicked = []
img_display = None
WIN_NAME = "Calibrate - click 4 corners (Q or X to quit)"


def order_points(pts):
    """按 左上/右上/右下/左下 排序（与 camera_interface 期望顺序一致）。"""
    rect = np.zeros((4, 2), dtype="float32")
    s = pts.sum(axis=1)
    rect[0] = pts[np.argmin(s)]    # 左上
    rect[2] = pts[np.argmax(s)]    # 右下
    diff = np.diff(pts, axis=1)
    rect[1] = pts[np.argmin(diff)]  # 右上
    rect[3] = pts[np.argmax(diff)]  # 左下
    return rect


def mouse_callback(event, x, y, flags, param):
    global img_display
    if event == cv2.EVENT_LBUTTONDOWN and len(clicked) < 4:
        clicked.append([x, y])
        print(f"点 {len(clicked)}: ({x}, {y})")
        cv2.circle(img_display, (x, y), 6, (0, 0, 255), -1)
        cv2.putText(img_display, str(len(clicked)), (x + 12, y - 12),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.7, (0, 255, 255), 2)
        if len(clicked) == 4:
            pts = np.array(clicked, np.int32).reshape((-1, 1, 2))
            cv2.polylines(img_display, [pts], True, (0, 255, 0), 2)
        cv2.imshow(WIN_NAME, img_display)


def main():
    global img_display

    cap = cv2.VideoCapture(config.CAMERA_ID)
    if not cap.isOpened():
        print(f"[错误] 摄像头 {config.CAMERA_ID} 打开失败，请检查是否被占用/编号是否正确")
        return

    print("=" * 52)
    print(f"[提示] 摄像头 {config.CAMERA_ID} 已打开，请点击棋盘【最外圈 4 个交叉点】")
    print("   顺序任意（自动排序），点满 4 点后按任意键退出")
    print("   中途想重来：按 'q' 取消；也可以直接点窗口右上角 X 关闭")
    print("=" * 52)

    while len(clicked) < 4:
        ret, frame = cap.read()
        if not ret:
            continue
        img_display = frame.copy()
        cv2.imshow(WIN_NAME, img_display)
        # 用户点窗口 X 关闭 → 退出并释放摄像头
        if cv2.getWindowProperty(WIN_NAME, cv2.WND_PROP_VISIBLE) < 1:
            cap.release()
            cv2.destroyAllWindows()
            print("窗口已关闭，退出标定")
            return
        key = cv2.waitKey(30) & 0xFF
        if key == ord('q'):
            cap.release()
            cv2.destroyAllWindows()
            print("已取消标定")
            return

    cv2.imshow(WIN_NAME, img_display)
    cv2.waitKey(0)
    cap.release()
    cv2.destroyAllWindows()

    if len(clicked) < 4:
        print("[提示] 未点满 4 个点")
        return

    src = order_points(np.array(clicked, dtype="float32"))
    print("\n[完成] 标定完成！把下面代码复制进 gomoku/config.py 的 MY_REAL_CORNERS：\n")
    print("MY_REAL_CORNERS = np.array([")
    for pt in src:
        print(f"    [{int(pt[0])}, {int(pt[1])}],")
    print("], dtype='float32')")


if __name__ == "__main__":
    main()
