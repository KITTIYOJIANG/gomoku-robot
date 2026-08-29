"""AprilTag 自动标定工具：检测棋盘四角的 AprilTag，自动写入 gomoku/config.py。

用法：python calibration_tools/apriltag_calibrate.py
- 自动尝试常见 AprilTag 家族（36h11 / 25h9 / 16h5 / 36h10 / 41h12 / tiny36h11）
- 检测到 4 个 tag 后，取每个 tag 中心作为棋盘角点，自动按 左上/右上/右下/左下 排序
- 按【空格】或【回车】确认并写入 config.py 的 MY_REAL_CORNERS
- 按【q】退出
"""

import re
import sys
import time
from pathlib import Path

import cv2
import numpy as np

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from gomoku import config  # noqa: E402

# 常见 AprilTag 家族（按流行度排序，自动逐个尝试）
FAMILIES = [
    ("36h11", cv2.aruco.DICT_APRILTAG_36h11),
    ("25h9", cv2.aruco.DICT_APRILTAG_25h9),
    ("16h5", cv2.aruco.DICT_APRILTAG_16h5),
    ("36h10", cv2.aruco.DICT_APRILTAG_36h10),
]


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


# 预构建所有家族的检测器（避免每帧重建，提速）
def _make_detector(fid):
    """放宽参数，提高小 tag / 边缘 tag 的检测率。"""
    params = cv2.aruco.DetectorParameters()
    params.minMarkerPerimeterRate = 0.01   # 允许检测更小的 tag（默认 0.03）
    params.maxMarkerPerimeterRate = 4.0
    params.minMarkerDistanceRate = 0.02    # 允许 tag 彼此更近（默认 0.05）
    params.adaptiveThreshWinSizeMin = 3
    params.adaptiveThreshWinSizeMax = 23
    params.adaptiveThreshWinSizeStep = 5   # 更细的阈值步长，提升小 tag 命中率
    return cv2.aruco.ArucoDetector(cv2.aruco.getPredefinedDictionary(fid), params)


DETECTORS = [
    (name, _make_detector(fid))
    for name, fid in FAMILIES
]


def detect_best(gray, prefer=None):
    """返回 (family_name, ids, corners_list, enough)。
    优先用 prefer 家族（上次命中）检测，失败再遍历全部。
    enough = 是否检测到 >=4 个 tag。
    """
    order = [d for d in DETECTORS if d[0] == prefer] + \
            [d for d in DETECTORS if d[0] != prefer]
    for name, detector in order:
        corners, ids, _ = detector.detectMarkers(gray)
        if ids is not None and len(ids) > 0:
            ids = ids.flatten().tolist()
            return name, ids, corners, len(ids) >= 4
    return None


def write_config(src):
    """把 4 个角点写入 gomoku/config.py 的 MY_REAL_CORNERS。"""
    cfg_path = PROJECT_ROOT / "gomoku" / "config.py"
    text = cfg_path.read_text(encoding="utf-8")

    block = "MY_REAL_CORNERS = np.array([\n"
    for pt in src:
        block += f"    [{int(pt[0])}, {int(pt[1])}],\n"
    block += "], dtype=\"float32\")"

    pattern = re.compile(
        r"MY_REAL_CORNERS\s*=\s*np\.array\(\[.*?\]\s*,\s*dtype=[\"']float32[\"']\)",
        re.S,
    )
    if pattern.search(text):
        cfg_path.write_text(pattern.sub(block, text), encoding="utf-8")
        return True
    return False


def main():
    WIN_NAME = "AprilTag Calibrate - Q to quit / click X"
    # 打开摄像头 + 预热重试（驱动偶发 grab 失败）
    cap = None
    for attempt in range(5):
        cap = cv2.VideoCapture(config.CAMERA_ID)
        if cap.isOpened():
            for _ in range(15):  # 丢弃前 15 帧，等驱动稳定
                ok, _ = cap.read()
                if ok:
                    break
            else:
                ok = False
            if ok:
                break
        if cap is not None:
            cap.release()
        cap = None
        print(f"[提示] 摄像头预热失败，重试 {attempt + 1}/5 ...")
        time.sleep(1.5)

    if cap is None:
        print("[错误] 摄像头打开失败，请检查是否被其他程序占用（上位机/相机 App）")
        return

    print("=" * 56)
    print(f"[提示] 摄像头 {config.CAMERA_ID} 已打开")
    print("  将棋盘（四角带 AprilTag）完整放入画面")
    print("  检测到 4 个 tag 后：按【空格】写入配置，按【q】退出")
    print("=" * 56)

    last_src = None
    last_family = ""

    while True:
        ret, frame = cap.read()
        if not ret:
            continue
        gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
        display = frame.copy()

        res = detect_best(gray, prefer=last_family)
        status = "No tag detected - adjust camera"
        if res:
            family, ids, corners, enough = res
            last_family = family
            # 画出所有检测到的 tag 边框和 ID
            cv2.aruco.drawDetectedMarkers(display, corners, np.array(ids))
            if enough:
                # 取前 4 个 tag 的中心作为角点
                centers = np.array([c[0].mean(axis=0) for c in corners[:4]], dtype="float32")
                src = order_points(centers)
                last_src = src
                # 画角点编号和连线
                pts = src.astype(np.int32).reshape((-1, 1, 2))
                cv2.polylines(display, [pts], True, (0, 255, 0), 2)
                for i, (cx, cy) in enumerate(src):
                    cv2.circle(display, (int(cx), int(cy)), 6, (0, 0, 255), -1)
                    cv2.putText(display, str(i + 1), (int(cx) + 10, int(cy) - 10),
                                cv2.FONT_HERSHEY_SIMPLEX, 0.8, (0, 255, 255), 2)
                status = f"{len(ids)} tags ({family}) - press SPACE to save"
            else:
                status = f"{len(ids)} tags seen ({family}) - need 4, move closer"

        cv2.putText(display, status, (10, 30), cv2.FONT_HERSHEY_SIMPLEX, 0.7, (0, 255, 255), 2)
        cv2.imshow(WIN_NAME, display)

        # 用户直接点窗口右上角 X 关闭 → 退出并释放摄像头
        if cv2.getWindowProperty(WIN_NAME, cv2.WND_PROP_VISIBLE) < 1:
            break

        key = cv2.waitKey(30) & 0xFF
        if key == ord('q'):
            break
        if key in (13, 32) and last_src is not None:  # 回车 / 空格
            if write_config(last_src):
                print("\n[成功] 已写入 gomoku/config.py 的 MY_REAL_CORNERS：")
                for pt in last_src:
                    print(f"    [{int(pt[0])}, {int(pt[1])}]")
                print("重启上位机即可使用新标定。")
            else:
                print("\n[警告] 自动写入失败（config.py 格式不符），请手动粘贴：")
                print("MY_REAL_CORNERS = np.array([")
                for pt in last_src:
                    print(f"    [{int(pt[0])}, {int(pt[1])}],")
                print('], dtype="float32")')
            cap.release()
            cv2.destroyAllWindows()
            return

    cap.release()
    cv2.destroyAllWindows()
    print("已退出（未写入）。")


if __name__ == "__main__":
    main()
