"""机械臂 Calibration Lite 公共入口（Interface Contract V1 — FROZEN）。

调用方（UI）只允许调用本模块的 open_quick_calibration()；标定工具内部
自己负责：连接 STM32 → 连接 Camera → 快速标定 → ABOVE 标定 →
DROP / MoveL 标定 → 保存标定文件 → 验证。

调用方禁止：
- 直接调用 CalibrationLiteWindow
- 直接调用 start_quick_calibration()
- 操作 PWM / 串口 / Pump / MoveL
- 读取 calibration JSON
- 依赖 wizard.py 内部状态

Public API:
    open_quick_calibration() -> None
"""

from __future__ import annotations


def open_quick_calibration() -> None:
    """打开机械臂 Calibration Lite。

    标定实现（控制侧负责）就绪后，在本包内提供 wizard.py 并暴露
    start_quick_calibration()，此入口会自动接入，调用方无需任何改动。
    未就绪时给出友好提示，不抛异常、不影响 UI。
    """
    try:
        from .wizard import start_quick_calibration  # 控制侧实现就绪后启用
    except Exception as exc:
        _hint_not_ready(exc)
        return
    start_quick_calibration()


def _hint_not_ready(exc: Exception) -> None:
    """标定实现缺失时的友好提示（控制台 + 弹窗，弹窗失败不阻塞）。"""
    msg = (
        "机械臂快速标定工具尚未就绪。\n\n"
        "接入点：app/calibration_lite/wizard.py 提供 start_quick_calibration() 后自动生效。\n"
        f"详情：{exc}"
    )
    print("[calibration_lite] open_quick_calibration:", msg)
    try:
        from PyQt5.QtWidgets import QMessageBox
        QMessageBox.information(None, "快速标定", msg)
    except Exception:
        pass
