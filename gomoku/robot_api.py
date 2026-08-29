"""上位机 ↔ 下位机机械臂控制接口契约（Interface Contract）。

依据仓库根目录 UPPER_LOWER_INTERFACE_HANDOFF.md 及下位机队友约定的 8 个控制接口：

    connect() / disconnect() / get_status()
    place_piece(point_id) / move_above(point_id)
    home() / stop() / calibration_ready()

约定：
- UI 层只允许依赖本模块（RobotInterface），不接触串口 / PWM / Servo ID / IK /
  MoveL / 真空泵 / 标定 JSON 等底层细节 —— 这些全部封装在实现类内部。
- 动作指令（place_piece / move_above / home / stop）返回统一状态码：
  IDLE / BUSY / CALIBRATION_REQUIRED / UNREACHABLE / SERIAL_ERROR / STOPPED / SUCCESS
  （另附 NOT_CONNECTED / INVALID_POINT / CALIBRATION_MISSING / MOTION_TIMEOUT 错误码）
- get_status() 返回统一结构 dict，UI 只依据 state 字段刷新页面。

开发/演示阶段使用 MockRobot；真机联调时把 get_robot(mock=False) 换回真机实现。

棋盘点位（canonical point_id）统一格式：P{row:02d}_{col:02d}
    (3,3)  -> P03_03
    (7,7)  -> P07_07
    (11,11) -> P11_11
上层只输出 canonical point_id；旧格式（P77 / P311 等）仅做解析兼容。
"""

from __future__ import annotations

import os
import time

from . import config

# ==========================================
# 统一返回状态（接口契约，与下位机约定）
# ==========================================
IDLE = "IDLE"
BUSY = "BUSY"
CALIBRATION_REQUIRED = "CALIBRATION_REQUIRED"
UNREACHABLE = "UNREACHABLE"
SERIAL_ERROR = "SERIAL_ERROR"
STOPPED = "STOPPED"
SUCCESS = "SUCCESS"

# 补充错误码（UPPER_LOWER_INTERFACE_HANDOFF.md 第 13 节）
NOT_CONNECTED = "NOT_CONNECTED"
INVALID_POINT = "INVALID_POINT"
CALIBRATION_MISSING = "CALIBRATION_MISSING"
MOTION_TIMEOUT = "MOTION_TIMEOUT"

# get_status() 的 state 字段（机械臂状态机）
DISCONNECTED = "DISCONNECTED"
CONNECTING = "CONNECTING"
MOVING = "MOVING"
PICKING = "PICKING"
PLACING = "PLACING"
CALIBRATING = "CALIBRATING"
ERROR = "ERROR"


# ==========================================
# point_id 工具：棋盘坐标 ↔ 唯一棋位编号
# ==========================================
def row_col_to_point_id(row: int, col: int) -> str:
    """棋盘 (row, col) → canonical point_id（与下位机约定的新接口格式）。

    格式固定为 P{row:02d}_{col:02d}，如 (7,7) → "P07_07"、 (11,11) → "P11_11"。
    固定两位 + 下划线分隔，无歧义；上层/控制层只认这一种格式。
    """
    return f"P{row:02d}_{col:02d}"


def point_id_to_row_col(point_id: str):
    """point_id → (row, col)；非法格式返回 None。

    优先解析新格式 "P07_07"；对旧格式 "P77" / "P311" 做只读兼容
    （从右往左取 col，范围 0..14，剩余为 row）。
    """
    if not isinstance(point_id, str) or len(point_id) < 2 or point_id[0].upper() != "P":
        return None
    body = point_id[1:].strip()

    # 新格式：P{row:02d}_{col:02d}
    if "_" in body:
        parts = body.split("_")
        if len(parts) != 2 or not parts[0].isdigit() or not parts[1].isdigit():
            return None
        row, col = int(parts[0]), int(parts[1])
        if 0 <= row < config.BOARD_SIZE and 0 <= col < config.BOARD_SIZE:
            return row, col
        return None

    # 旧格式兼容：P{row}{col}（变长）
    if not body.isdigit():
        return None
    for col_len in (2, 1):
        if len(body) <= col_len:
            continue
        col = int(body[-col_len:])
        row = int(body[:-col_len])
        if 0 <= row < config.BOARD_SIZE and 0 <= col < config.BOARD_SIZE:
            return row, col
    # 只剩一位数字的情况（如 P7 = row0 col7）
    if len(body) == 1:
        return 0, int(body)
    return None


# ==========================================
# 接口契约（UI 唯一允许依赖的入口）
# ==========================================
class RobotInterface:
    """机械臂控制接口契约。UI 只调用这 8 个方法。"""

    # -- 连接管理 -----------------------------------------------------
    def connect(self) -> bool:
        """连接机械臂。成功返回 True，失败返回 False。"""
        raise NotImplementedError

    def disconnect(self) -> bool:
        """安全断开机械臂（软件退出前也应调用一次）。"""
        raise NotImplementedError

    # -- 状态查询 -----------------------------------------------------
    def get_status(self) -> dict:
        """获取当前状态，返回统一结构：
        {
            "connected": bool,
            "state": str,          # IDLE/MOVING/PLACING/STOPPED/ERROR/...
            "busy": bool,
            "calibration_ready": bool,
            "current_point": str|None,
            "error": str|None,
        }
        """
        raise NotImplementedError

    def calibration_ready(self) -> bool:
        """标定是否满足运行条件（True/False）。UI 不做任何标定检查。"""
        raise NotImplementedError

    # -- 动作指令（返回统一状态码）------------------------------------
    def place_piece(self, point_id: str) -> str:
        """把当前吸住的棋子放到 point_id 指定棋位（原子动作）。"""
        raise NotImplementedError

    def move_above(self, point_id: str) -> str:
        """移动到 point_id 棋位的 ABOVE 悬停点（不下压、不松棋）。"""
        raise NotImplementedError

    def home(self) -> str:
        """回到安全位 / Home 位。"""
        raise NotImplementedError

    def stop(self) -> str:
        """紧急停止（优先级最高）。停止后状态为 STOPPED。"""
        raise NotImplementedError


# ==========================================
# MockRobot：开发/演示阶段的假机械臂
# ==========================================
class MockRobot(RobotInterface):
    """假机械臂：不依赖串口与硬件，校验 point_id、模拟动作耗时并打印指令。

    用于 UI 开发阶段，等控制层真机实现就绪后整体替换。
    """

    def __init__(self, action_delay: float = 0.3, calibration_ready: bool = True):
        self._connected = False
        self._state = DISCONNECTED
        self._busy = False
        self._current_point = None
        self._error = None
        self._calibration_ready = calibration_ready
        self._action_delay = action_delay
        self._log: list[dict] = []  # 记录所有指令，便于 UI 侧核对

    # -- 连接管理 -----------------------------------------------------
    def connect(self) -> bool:
        self._record("connect")
        self._connected = True
        self._state = IDLE
        return True

    def disconnect(self) -> bool:
        self._record("disconnect")
        self._connected = False
        self._state = DISCONNECTED
        return True

    # -- 状态查询 -----------------------------------------------------
    def get_status(self) -> dict:
        return {
            "connected": self._connected,
            "state": self._state,
            "busy": self._busy,
            "calibration_ready": self._calibration_ready,
            "current_point": self._current_point,
            "error": self._error,
        }

    def calibration_ready(self) -> bool:
        return self._calibration_ready

    # -- 动作指令 -----------------------------------------------------
    def place_piece(self, point_id: str) -> str:
        return self._execute("place_piece", point_id)

    def move_above(self, point_id: str) -> str:
        return self._execute("move_above", point_id)

    def home(self) -> str:
        return self._execute("home")

    def stop(self) -> str:
        self._record("stop")
        self._busy = False
        self._state = STOPPED
        return SUCCESS

    # -- 内部 ---------------------------------------------------------
    def _record(self, cmd: str, point_id: str | None = None) -> None:
        self._log.append({"cmd": cmd, "point_id": point_id, "ts": time.time()})
        print(f"[MockRobot] {cmd} {point_id or ''}".strip())

    def _execute(self, cmd: str, point_id: str | None = None) -> str:
        if not self._connected:
            return NOT_CONNECTED
        if self._busy:
            return BUSY
        if point_id is not None and point_id_to_row_col(point_id) is None:
            return INVALID_POINT
        self._record(cmd, point_id)
        self._busy = True
        self._state = MOVING
        self._current_point = point_id
        if self._action_delay > 0:
            time.sleep(self._action_delay)
        self._busy = False
        self._state = IDLE
        return SUCCESS


# ==========================================
# RealRobot：真机桥接（包装现有 STM32Controller 适配层）
# ==========================================
class RealRobot(RobotInterface):
    """真机实现：包装现有 stm32_controller 适配层。

    控制层完成下位机契约实现后，本类内部替换为直接调用下位机接口即可，
    UI 侧无需任何改动。
    """

    def __init__(self, port: str | None = None, baudrate: int | None = None):
        from .stm32_controller import STM32Controller

        self._port = port or config.SERIAL_PORT
        self._baudrate = baudrate or config.SERIAL_BAUDRATE
        self._connected = False
        self._state = DISCONNECTED
        self._current_point = None
        self._error = None
        self._arm = STM32Controller(self._port, self._baudrate)

    # -- 连接管理 -----------------------------------------------------
    def connect(self) -> bool:
        if self._arm._controller is None:
            # 未找到 / 无法访问真实控制层 → 不可达
            self._state = UNREACHABLE
            self._error = "下位机控制层不可用"
            return False
        self._connected = True
        self._state = IDLE
        self._error = None
        return True

    def disconnect(self) -> bool:
        try:
            self._arm.close()
        except Exception as exc:  # 断开失败不应让 UI 崩溃
            self._error = f"disconnect 失败: {exc}"
        self._connected = False
        self._state = DISCONNECTED
        return True

    # -- 状态查询 -----------------------------------------------------
    def get_status(self) -> dict:
        return {
            "connected": self._connected,
            "state": self._state,
            "busy": self._state in (MOVING, PICKING, PLACING),
            "calibration_ready": self.calibration_ready(),
            "current_point": self._current_point,
            "error": self._error,
        }

    def calibration_ready(self) -> bool:
        # 机械臂标定由下位机控制层维护；当前桥接层尚不持有标定数据
        return True

    # -- 动作指令 -----------------------------------------------------
    def place_piece(self, point_id: str) -> str:
        rc = self._to_row_col(point_id)
        if rc is None:
            return INVALID_POINT
        return self._run(lambda: self._arm.execute_move(*rc), point_id)

    def move_above(self, point_id: str) -> str:
        # 控制层当前仅暴露 execute_move；move_above 待下位机实现
        rc = self._to_row_col(point_id)
        if rc is None:
            return INVALID_POINT
        return self._run(lambda: self._arm.execute_move(*rc), point_id)

    def home(self) -> str:
        return self._run(lambda: True, None)

    def stop(self) -> str:
        self._state = STOPPED
        return SUCCESS

    # -- 内部 ---------------------------------------------------------
    @staticmethod
    def _to_row_col(point_id: str):
        return point_id_to_row_col(point_id)

    def _run(self, action, point_id: str | None) -> str:
        if not self._connected:
            return NOT_CONNECTED
        self._current_point = point_id
        self._state = MOVING
        try:
            ok = action()
        except Exception as exc:
            self._state = ERROR
            self._error = str(exc)
            return SERIAL_ERROR
        if ok:
            self._state = IDLE
            self._error = None
            return SUCCESS
        self._state = ERROR
        self._error = "动作执行失败"
        return SERIAL_ERROR


# ==========================================
# SerialDumpRobot：无真机的串口输出调试实现
# ==========================================
class SerialDumpRobot(RobotInterface):
    """串口输出调试实现：不依赖机械臂硬件 / 控制层仓库。

    把上位机的接口调用翻译成协议帧写入串口，供「串口助手」在虚拟串口对
    （如 VSPD 的 COM5↔COM6）另一端查看上位机实际下发的输出字符串。
    用于：不接真机时验证「上位机操作 → 串口输出」链路与帧格式。
    注意：落子动作序列为示意性最小帧（真实序列由控制层生成）。
    """

    # 协议帧常量（与 arm/command_arm.py 一致）
    F_INIT = "{#000P1500T1000!#001P1500T1000!#002P1500T1000!#003P1500T1000!#004P1500T1000!#005P0500T1000!}\r\n"
    F_PUMP_ON = "{#005P2500T0500!}\r\n"
    F_PUMP_OFF = "{#005P0500T0500!}\r\n"
    F_HOME = "{#001P1500T1000!}\r\n"

    def __init__(self, port: str | None = None, baudrate: int | None = None):
        self._port = port or config.SERIAL_PORT
        self._baudrate = baudrate or config.SERIAL_BAUDRATE
        self._ser = None
        self._state = DISCONNECTED
        self._error = None
        self._current_point = None

    # -- 串口收发 -----------------------------------------------------
    def _open(self) -> bool:
        if self._ser is not None and getattr(self._ser, "is_open", False):
            return True
        try:
            import serial
            self._ser = serial.Serial(self._port, self._baudrate, timeout=1)
        except Exception as exc:
            self._ser = None
            self._error = f"串口 {self._port} 打开失败: {exc}"
            print(f"[SerialDumpRobot] {self._error}")
            print("[SerialDumpRobot] 请先用 VSPD 创建虚拟串口对并确认串口号/波特率")
            return False
        print(f"[SerialDumpRobot] 串口已打开: {self._port} @ {self._baudrate}")
        return True

    def _send(self, frame: str) -> None:
        if not self._open():
            return
        self._ser.write(frame.encode("utf-8"))
        self._ser.flush()
        print(f"[SerialDumpRobot] -> {frame!r}")

    # -- 接口实现 -----------------------------------------------------
    def connect(self) -> bool:
        self._send(self.F_INIT)
        self._state = IDLE
        return self._ser is not None

    def disconnect(self) -> bool:
        self._send(self.F_PUMP_OFF)  # 退出前安全关闭气泵
        if self._ser is not None and getattr(self._ser, "is_open", False):
            self._ser.close()
        self._state = DISCONNECTED
        return True

    def get_status(self) -> dict:
        return {
            "connected": self._ser is not None and getattr(self._ser, "is_open", False),
            "state": self._state,
            "busy": self._state in (MOVING, PICKING, PLACING),
            "calibration_ready": True,
            "current_point": self._current_point,
            "error": self._error,
        }

    def calibration_ready(self) -> bool:
        return True

    def place_piece(self, point_id: str) -> str:
        if point_id_to_row_col(point_id) is None:
            return INVALID_POINT
        self._current_point = point_id
        # 示意性动作序列：吸气 → 放气（真实序列由控制层生成）
        self._send(self.F_PUMP_ON)
        self._send(self.F_PUMP_OFF)
        self._state = IDLE
        return SUCCESS

    def move_above(self, point_id: str) -> str:
        if point_id_to_row_col(point_id) is None:
            return INVALID_POINT
        self._current_point = point_id
        self._send(self.F_HOME)
        self._state = IDLE
        return SUCCESS

    def home(self) -> str:
        self._send(self.F_HOME)
        self._state = IDLE
        return SUCCESS

    def stop(self) -> str:
        self._state = STOPPED
        return SUCCESS


# ==========================================
# 工厂：按环境变量返回 Mock / 串口调试 / 真机实现
# ==========================================
def get_robot(mock: bool | None = None,
              port: str | None = None,
              baudrate: int | None = None,
              serial_dump: bool | None = None) -> RobotInterface:
    """返回机械臂接口实例。

    serial_dump（GOMOKU_ARM_SERIAL_DUMP=1）：
        无真机、无控制层仓库时，把上位机指令以协议帧写入串口，供串口助手查看。
    mock:
        None  → 读取环境变量 GOMOKU_ARM_MOCK（默认开启 mock，与现有适配层一致）；
        True  → MockRobot；
        False → RealRobot（真机联调时使用）。
    """
    if serial_dump is None:
        sd_env = os.getenv("GOMOKU_ARM_SERIAL_DUMP", "0").strip().lower()
        serial_dump = sd_env in ("1", "true", "yes", "on")
    if serial_dump:
        return SerialDumpRobot(port, baudrate)

    if mock is None:
        env = os.getenv("GOMOKU_ARM_MOCK", "1").strip().lower()
        mock = env not in ("0", "false", "no")
    return MockRobot() if mock else RealRobot(port, baudrate)
