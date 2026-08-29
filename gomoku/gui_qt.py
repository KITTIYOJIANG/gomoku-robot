import sys
import copy
import time
import os
import threading
import datetime
import winsound
from queue import Queue
from PyQt5.QtGui import QPainter, QColor, QPen, QBrush
from PyQt5.QtCore import Qt, QTimer, QRectF, pyqtSignal  # 🌟 引入核心的跨线程信号
from PyQt5.QtWidgets import QApplication, QMainWindow, QWidget, QHBoxLayout, QVBoxLayout, QPushButton, QLabel, QComboBox, \
    QCheckBox, QMessageBox, QDialog

from . import config
from .core import GomokuBoard, Stone
from .camera_interface import CameraThread, consume_latest_board_state, update_board_from_camera

# 快速标定公共入口（FROZEN V1 契约：UI 只负责点击 → open_quick_calibration()）
try:
    from app.calibration_lite.launcher import open_quick_calibration
except ImportError:
    open_quick_calibration = None

try:
    from .ai_logic import get_best_move
except ImportError:
    get_best_move = None

try:
    from .robot_api import get_robot, row_col_to_point_id, SUCCESS
except ImportError:
    get_robot = None

from PyQt5.QtGui import QPainter, QColor, QPen, QBrush, QRadialGradient, QFont
from PyQt5.QtCore import Qt, QTimer, QRectF, pyqtSignal
from PyQt5.QtWidgets import QApplication, QMainWindow, QWidget, QHBoxLayout, QVBoxLayout, QPushButton, QLabel, \
    QComboBox, QFrame, QGraphicsDropShadowEffect


# ==========================================
# 音效（winsound 蜂鸣，纯 Windows、无外部音频文件）
# ==========================================
def _play_sound(freq, ms):
    threading.Thread(target=winsound.Beep, args=(freq, ms), daemon=True).start()


def snd_place():
    """落子短音。"""
    _play_sound(880, 50)


def snd_turn():
    """轮到玩家提示音。"""
    _play_sound(520, 80)


def snd_win():
    """胜利旋律（三连音）。"""
    def _melody():
        winsound.Beep(660, 120)
        winsound.Beep(880, 120)
        winsound.Beep(1100, 220)
    threading.Thread(target=_melody, daemon=True).start()


# ==========================================
# 棋盘皮肤主题
# ==========================================
THEMES = {
    "木质": {
        "outside": QColor(30, 30, 30),
        "board_bg": QColor(218, 170, 110),
        "board_border": QColor(139, 90, 43),
        "grid": QColor(50, 50, 50, 180),
        "star": QColor(50, 50, 50),
    },
    "深蓝": {
        "outside": QColor(18, 18, 22),
        "board_bg": QColor(30, 62, 96),
        "board_border": QColor(16, 38, 62),
        "grid": QColor(210, 230, 245, 170),
        "star": QColor(235, 240, 248),
    },
    "大理石": {
        "outside": QColor(38, 38, 38),
        "board_bg": QColor(238, 234, 226),
        "board_border": QColor(158, 152, 140),
        "grid": QColor(95, 95, 95, 175),
        "star": QColor(95, 95, 95),
    },
}


class GameOverDialog(QDialog):
    """美观的对局结束弹窗：深色卡片 + 强调色主题 + 再来一局/复盘/保存/关闭按钮。"""
    replay_clicked = pyqtSignal()
    save_clicked = pyqtSignal()

    def __init__(self, title_text, message_text, accent_color="#FFD700", icon="🏆", parent=None):
        super().__init__(parent)
        self.setWindowTitle("对局结束")
        self.setFixedSize(460, 380)
        self.setModal(True)
        self.setStyleSheet(f"""
            QDialog {{
                background-color: #232326;
                border: 2px solid {accent_color};
                border-radius: 18px;
            }}
            QLabel#dlgIcon {{ font-size: 68px; }}
            QLabel#dlgTitle {{
                color: {accent_color};
                font-size: 28px;
                font-weight: bold;
                font-family: 'Segoe UI', 'Microsoft YaHei';
            }}
            QLabel#dlgMsg {{
                color: #E0E0E0;
                font-size: 16px;
                font-family: 'Segoe UI', 'Microsoft YaHei';
            }}
            QPushButton {{
                background-color: {accent_color};
                color: #1E1E1E;
                border: none;
                border-radius: 10px;
                font-size: 15px;
                font-weight: bold;
                padding: 10px 22px;
                min-width: 120px;
            }}
            QPushButton:hover {{ background-color: #FFFFFF; }}
            QPushButton#closeBtn {{
                background-color: #3E3E42;
                color: #E0E0E0;
            }}
            QPushButton#closeBtn:hover {{ background-color: #555555; }}
            QPushButton#replayBtn, QPushButton#saveBtn {{
                background-color: #2D2D30;
                color: #00E5FF;
                border: 1px solid #00E5FF;
                min-width: 95px;
                font-size: 14px;
                padding: 8px 14px;
            }}
            QPushButton#replayBtn:hover, QPushButton#saveBtn:hover {{
                background-color: #1D4B5C;
            }}
        """)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(30, 25, 30, 25)
        layout.setSpacing(10)

        icon_label = QLabel(icon)
        icon_label.setObjectName("dlgIcon")
        icon_label.setAlignment(Qt.AlignCenter)
        layout.addWidget(icon_label)

        title_label = QLabel(title_text)
        title_label.setObjectName("dlgTitle")
        title_label.setAlignment(Qt.AlignCenter)
        layout.addWidget(title_label)

        msg_label = QLabel(message_text)
        msg_label.setObjectName("dlgMsg")
        msg_label.setAlignment(Qt.AlignCenter)
        msg_label.setWordWrap(True)
        layout.addWidget(msg_label)

        btn_restart = QPushButton("🔄 再来一局")
        btn_restart.clicked.connect(self.accept)
        btn_close = QPushButton("关闭")
        btn_close.setObjectName("closeBtn")
        btn_close.clicked.connect(self.reject)

        btn_replay = QPushButton("📼 复盘回放")
        btn_replay.setObjectName("replayBtn")
        btn_replay.clicked.connect(self._emit_replay)
        btn_save = QPushButton("💾 保存棋谱")
        btn_save.setObjectName("saveBtn")
        btn_save.clicked.connect(self._emit_save)

        btn_row = QHBoxLayout()
        btn_row.addStretch()
        btn_row.addWidget(btn_restart)
        btn_row.addWidget(btn_close)
        btn_row.addStretch()

        sub_row = QHBoxLayout()
        sub_row.addStretch()
        sub_row.addWidget(btn_replay)
        sub_row.addWidget(btn_save)
        sub_row.addStretch()

        layout.addStretch()
        layout.addLayout(btn_row)
        layout.addLayout(sub_row)

    def _emit_replay(self):
        self.replay_clicked.emit()
        self.close()  # 不触发 accepted，避免自动开始新对局

    def _emit_save(self):
        self.save_clicked.emit()
        self.close()  # 不触发 accepted，避免自动开始新对局


class BoardWidget(QWidget):
    cell_clicked = pyqtSignal(int, int)

    def __init__(self, board: GomokuBoard, main_window=None, parent=None):
        super().__init__(parent)
        self.board = board
        self.main_window = main_window
        self.setMinimumSize(650, 650)
        self.margin = 50
        self.grid_size = 0
        self.theme = THEMES["木质"]

    def set_theme(self, name):
        """切换棋盘皮肤主题。"""
        self.theme = THEMES.get(name, THEMES["木质"])
        self.update()

    def mousePressEvent(self, event):
        """鼠标点击棋盘：把点击位置换算成最近的 (row, col) 并上报主窗口。"""
        if event.button() != Qt.LeftButton or self.main_window is None:
            return
        side = min(self.width(), self.height())
        if self.grid_size <= 0:
            self.grid_size = (side - 2 * self.margin) / (self.board.size - 1)
        pos = event.pos()
        if not (self.margin <= pos.x() <= side - self.margin and self.margin <= pos.y() <= side - self.margin):
            return
        col = round((pos.x() - self.margin) / self.grid_size)
        row = round((pos.y() - self.margin) / self.grid_size)
        if 0 <= row < self.board.size and 0 <= col < self.board.size:
            self.cell_clicked.emit(row, col)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)

        width, height = self.width(), self.height()
        side = min(width, height)
        self.grid_size = (side - 2 * self.margin) / (self.board.size - 1)

        # 0. 棋盘外背景（主题色填充）
        painter.fillRect(0, 0, width, height, self.theme["outside"])

        # 1. Render 棋盘背景（主题色）
        board_rect = QRectF(20, 20, side - 40, side - 40)
        painter.setBrush(self.theme["board_bg"])
        painter.setPen(QPen(self.theme["board_border"], 4))
        painter.drawRoundedRect(board_rect, 15, 15)

        # 2. Render 极细的棋盘网格
        pen = QPen(self.theme["grid"], 1.5)
        painter.setPen(pen)
        for i in range(self.board.size):
            pos = self.margin + i * self.grid_size
            painter.drawLine(int(self.margin), int(pos), int(side - self.margin), int(pos))
            painter.drawLine(int(pos), int(self.margin), int(pos), int(side - self.margin))

        # 3. Render 天元和星位
        painter.setBrush(QBrush(self.theme["star"]))
        painter.setPen(Qt.NoPen)
        # Assuming 15x15 standard, if 13x13 adjust accordingly
        star_points = [(3, 3), (3, 11), (7, 7), (11, 3), (11, 11)] if self.board.size == 15 else [(3, 3), (3, 9),
                                                                                                  (6, 6), (9, 3),
                                                                                                  (9, 9)]
        for r, c in star_points:
            cx, cy = self.margin + c * self.grid_size, self.margin + r * self.grid_size
            painter.drawEllipse(QRectF(cx - 5, cy - 5, 10, 10))

        radius = self.grid_size * 0.42

        # 4. Render 3D 拟真棋子 (带有立体高光渐变)
        for r in range(self.board.size):
            for c in range(self.board.size):
                stone = self.board.grid[r][c]
                if stone != Stone.EMPTY:
                    cx, cy = self.margin + c * self.grid_size, self.margin + r * self.grid_size

                    # Apply radial gradient to simulate 3D volume
                    gradient = QRadialGradient(cx - radius * 0.3, cy - radius * 0.3, radius)
                    if stone == Stone.BLACK:
                        gradient.setColorAt(0, QColor(80, 80, 80))
                        gradient.setColorAt(1, QColor(10, 10, 10))
                    else:
                        gradient.setColorAt(0, QColor(255, 255, 255))
                        gradient.setColorAt(0.8, QColor(220, 220, 220))
                        gradient.setColorAt(1, QColor(150, 150, 150))

                    painter.setBrush(QBrush(gradient))
                    painter.drawEllipse(QRectF(cx - radius, cy - radius, radius * 2, radius * 2))

                    # Highlight the last move
                    if self.board.last_move == (r, c):
                        painter.setPen(QPen(QColor(255, 50, 50, 200), 3))
                        painter.setBrush(Qt.NoBrush)
                        painter.drawEllipse(QRectF(cx - radius * 0.5, cy - radius * 0.5, radius, radius))

        # 5. Render 赛博朋克风的“AI 预测虚影”
        if self.main_window and self.main_window.pending_ai_move:
            if self.main_window.blink_state:
                pm = self.main_window.pending_ai_move
                pr, pc, pcolor = pm['row'], pm['col'], pm['color']
                cx, cy = self.margin + pc * self.grid_size, self.margin + pr * self.grid_size

                # Generate high-tech halo effect
                halo_color = QColor(0, 255, 255, 100) if pcolor == Stone.BLACK else QColor(255, 165, 0, 120)
                painter.setBrush(QBrush(halo_color))
                painter.setPen(
                    QPen(QColor(0, 255, 255) if pcolor == Stone.BLACK else QColor(255, 165, 0), 2, Qt.DashLine))
                painter.drawEllipse(QRectF(cx - radius, cy - radius, radius * 2, radius * 2))

                # Center target lock
                painter.setBrush(QBrush(QColor(255, 0, 0)))
                painter.setPen(Qt.NoPen)
                painter.drawEllipse(QRectF(cx - 3, cy - 3, 6, 6))


class MainWindow(QMainWindow):
    ai_move_ready_signal = pyqtSignal(int, int, object)
    ai_move_failed_signal = pyqtSignal()

    def __init__(self, cap=None):
        super().__init__()
        self.setWindowTitle("🤖 天机手：智能五子棋对弈中枢")
        self.resize(1050, 700)

        # 🌟 Global QSS Injection (Dark Theme)
        self.setStyleSheet("""
            QMainWindow { background-color: #1E1E1E; }
            QLabel { color: #E0E0E0; font-family: 'Segoe UI', 'Microsoft YaHei'; }
            QFrame#controlPanel { 
                background-color: #2D2D30; 
                border-radius: 15px; 
            }
            QPushButton {
                background-color: #007ACC;
                color: white;
                border: none;
                border-radius: 8px;
                font-weight: bold;
            }
            QPushButton:hover { background-color: #0098FF; }
            QPushButton:pressed { background-color: #005C99; }
            QPushButton:disabled { background-color: #555555; color: #888888; }
            QPushButton#clearBtn { background-color: #D24545; }
            QPushButton#clearBtn:hover { background-color: #E65A5A; }

            QComboBox {
                background-color: #3E3E42;
                color: white;
                border: 1px solid #555555;
                border-radius: 6px;
                padding: 5px 15px;
            }
            QComboBox::drop-down { border: none; }
            QComboBox QAbstractItemView {
                background-color: #2D2D30;
                color: white;
                selection-background-color: #007ACC;
            }
        """)

        self.board = GomokuBoard(size=config.BOARD_SIZE)
        self.robot = get_robot() if get_robot else None

        self.pending_ai_move = None
        self.blink_state = True
        self.blink_timer = QTimer(self)
        self.blink_timer.timeout.connect(self.toggle_blink)

        self.ai_move_ready_signal.connect(self.set_pending_move)
        self.ai_move_failed_signal.connect(self.handle_ai_failed)

        self.init_ui()

        self.camera_queue = Queue()
        self.camera_thread = CameraThread(self.camera_queue, cap=cap)
        self.camera_thread.start()

        self.update_timer = QTimer(self)
        self.update_timer.timeout.connect(self.poll_camera_queue)
        self.update_timer.start(100)

        self.ai_is_thinking = False
        self.game_over = False
        self.game_state = "idle"  # idle=未开始 playing=进行中 over=已结束
        self.visual_sync_enabled = True
        self.board_widget.cell_clicked.connect(self.on_board_clicked)

        # AI 思考动态提示（点点动画）
        self.ai_thinking_dots = 0
        self.ai_thinking_timer = QTimer(self)
        self.ai_thinking_timer.timeout.connect(self._tick_ai_thinking)
        self.ai_thinking_timer.start(400)

        # 状态文案校正计数器（每 10 帧 = 1 秒，用黑白子数推导轮到谁）
        self._status_ticks = 0

        # ---- 新增：对局计时 / AI 耗时 / 棋谱 / 复盘 / 轮到闪烁 ----
        self.move_history = []          # 本局棋谱 [(row, col, stone), ...]
        self.last_ai_time = 0.0         # 最近一次 AI 思考耗时（秒）
        self.game_start_time = None     # 本局开始时刻
        self.difficulty = "standard"    # AI 难度：easy / standard / hard

        self.replay_active = False
        self.replay_moves = []
        self.replay_idx = 0
        self._replay_snapshot = None
        self._replay_last_move = None

        # 对局计时器：每秒刷新 time_label
        self.clock_timer = QTimer(self)
        self.clock_timer.timeout.connect(self._tick_clock)
        self.clock_timer.start(1000)

        # 轮到玩家提示闪烁：交替切换状态栏边框颜色
        self.flash_state = False
        self.flash_enabled = False
        self.flash_timer = QTimer(self)
        self.flash_timer.timeout.connect(self._tick_status_flash)
        self.flash_timer.start(500)

        # 复盘自动播放定时器
        self.replay_timer = QTimer(self)
        self.replay_timer.timeout.connect(self._replay_auto_next)

    def toggle_blink(self):
        self.blink_state = not self.blink_state
        self.board_widget.update()

    def init_ui(self):
        central_widget = QWidget()
        self.setCentralWidget(central_widget)
        main_layout = QHBoxLayout(central_widget)
        main_layout.setContentsMargins(20, 20, 20, 20)
        main_layout.setSpacing(25)

        self.board_widget = BoardWidget(self.board, main_window=self)

        # Build the Control Panel container
        right_panel = QFrame()
        right_panel.setObjectName("controlPanel")

        # Apply drop shadow effect
        shadow = QGraphicsDropShadowEffect()
        shadow.setBlurRadius(20)
        shadow.setColor(QColor(0, 0, 0, 150))
        shadow.setOffset(0, 0)
        right_panel.setGraphicsEffect(shadow)

        right_layout = QVBoxLayout(right_panel)
        right_layout.setContentsMargins(25, 30, 25, 30)
        right_layout.setSpacing(20)

        # Panel Title
        title_label = QLabel("🚀 天眼智控中枢")
        title_label.setAlignment(Qt.AlignCenter)
        title_label.setStyleSheet("font-size: 24px; font-weight: bold; color: #00E5FF; margin-bottom: 10px;")

        # Status Display
        self.status_label = QLabel("🟢 状态：系统就绪，等待开局")
        self.status_label.setWordWrap(True)
        self.status_label.setMinimumHeight(72)
        self.status_label.setStyleSheet(
            "font-size: 16px; font-weight: bold; padding: 15px; background-color: #1E1E1E; border-radius: 8px; border-left: 4px solid #00E5FF;")

        # 对局计时 / AI 思考耗时
        self.time_label = QLabel("⏱ 本局用时 00:00  |  AI 思考 --")
        self.time_label.setStyleSheet("color: #BBBBBB; font-size: 15px; padding: 2px;")

        # Mode Selection
        self.mode_combo = QComboBox()
        self.mode_combo.addItems(["👤🤖 人机对战 (AI执白)", "👤👤 人人对战 (充当裁判)", "🤖🤖 双机对战 (AI左右互搏)"])
        self.mode_combo.setStyleSheet("font-size: 16px; min-height: 40px;")
        self.mode_combo.currentIndexChanged.connect(self.on_mode_changed)
        self.mode_combo.setToolTip("选择对战模式：人机对战 AI 执白；人人对战只做裁判；双机对战 AI 左右互搏")

        # AI 难度选择
        self.difficulty_combo = QComboBox()
        self.difficulty_combo.addItems(["😌 简单", "😐 标准", "🔥 困难"])
        self.difficulty_combo.setCurrentIndex(1)
        self.difficulty_combo.setStyleSheet("font-size: 16px; min-height: 40px;")
        self.difficulty_combo.currentIndexChanged.connect(self.on_difficulty_changed)
        self.difficulty_combo.setToolTip("AI 强度：简单=浅层搜索快；标准=默认；困难=深层搜索慢但更强")

        # 棋盘皮肤
        self.theme_combo = QComboBox()
        self.theme_combo.addItems(list(THEMES.keys()))
        self.theme_combo.setStyleSheet("font-size: 16px; min-height: 40px;")
        self.theme_combo.setFixedWidth(180)
        self.theme_combo.currentTextChanged.connect(self.board_widget.set_theme)
        self.theme_combo.setToolTip("切换棋盘皮肤主题")

        # 视觉同步开关：勾选=摄像头识别物理棋盘；取消=手动点击棋盘落子（演示用）
        self.visual_sync = QCheckBox("📷 视觉同步（物理棋盘）")
        self.visual_sync.setChecked(True)
        self.visual_sync.setStyleSheet("color: #E0E0E0; font-size: 15px; padding: 4px;")
        self.visual_sync.toggled.connect(self.on_visual_sync_toggled)
        self.visual_sync.setToolTip("勾选：摄像头识别物理棋盘落子；取消：点击棋盘手动落子（演示模式）")

        # 串口调试开关：勾选=把上位机指令以协议帧写入串口（串口助手可查看）；取消=mock
        self.serial_dump = QCheckBox("🔌 串口调试输出")
        _dump_env = os.getenv("GOMOKU_ARM_SERIAL_DUMP", "0").strip().lower() in ("1", "true", "yes", "on")
        self.serial_dump.setChecked(_dump_env)
        self.serial_dump.setStyleSheet("color: #E0E0E0; font-size: 15px; padding: 4px;")
        self.serial_dump.toggled.connect(self.on_serial_dump_toggled)
        self.serial_dump.setToolTip("勾选：上位机指令以协议帧写入串口(COM5)，串口助手开 COM6 可查看；取消：mock 模式")

        # Action Buttons
        self.btn_start = QPushButton("🚀 开始对局")
        self.btn_start.setStyleSheet("font-size: 16px; min-height: 50px; background-color: #2E8B57;")
        self.btn_start.clicked.connect(self.start_game)
        self.btn_start.setToolTip("开始新对局；对局中点击 = 重新开始")

        self.btn_calibrate = QPushButton("🎯 快速标定")
        self.btn_calibrate.setStyleSheet("font-size: 16px; min-height: 44px;")
        self.btn_calibrate.clicked.connect(self._on_quick_calibration)
        self.btn_calibrate.setToolTip("打开机械臂 Calibration Lite 快速标定")

        self.btn_ai_move = QPushButton("🤖 请求 AI 决策")
        self.btn_ai_move.setStyleSheet("font-size: 16px; min-height: 50px;")
        self.btn_ai_move.setEnabled(False)
        self.btn_ai_move.clicked.connect(self.trigger_ai_move)
        self.btn_ai_move.setToolTip("让 AI 计算并落子（或提示你在物理棋盘放置棋子）")

        # 复盘控制组（默认隐藏）
        self.btn_replay_prev = QPushButton("◀ 上一步")
        self.btn_replay_prev.setStyleSheet("font-size: 14px; min-height: 34px;")
        self.btn_replay_prev.clicked.connect(lambda: self._replay_step(-1))
        self.btn_replay_next = QPushButton("下一步 ▶")
        self.btn_replay_next.setStyleSheet("font-size: 14px; min-height: 34px;")
        self.btn_replay_next.clicked.connect(lambda: self._replay_step(1))
        self.btn_replay_auto = QPushButton("▶ 自动播放")
        self.btn_replay_auto.setStyleSheet("font-size: 14px; min-height: 34px;")
        self.btn_replay_auto.clicked.connect(self._replay_toggle_auto)
        self.btn_replay_exit = QPushButton("✖ 退出复盘")
        self.btn_replay_exit.setStyleSheet("font-size: 14px; min-height: 34px; background-color: #D24545;")
        self.btn_replay_exit.clicked.connect(self._replay_exit)
        self.replay_row = QHBoxLayout()
        self.replay_row.addWidget(self.btn_replay_prev)
        self.replay_row.addWidget(self.btn_replay_next)
        self.replay_row.addWidget(self.btn_replay_auto)
        self.replay_row.addWidget(self.btn_replay_exit)
        self._replay_controls_shown = False

        self.btn_clear = QPushButton("🔄 格式化物理棋盘")
        self.btn_clear.setObjectName("clearBtn")
        self.btn_clear.setStyleSheet("font-size: 16px; min-height: 50px;")
        self.btn_clear.clicked.connect(self.reset_game)
        self.btn_clear.setToolTip("清空棋盘并回到未开始状态")

        # Assemble layout
        right_layout.addWidget(title_label)
        right_layout.addWidget(self.status_label)
        right_layout.addWidget(self.time_label)
        right_layout.addWidget(QLabel("模式选择:", styleSheet="color: #AAAAAA; font-size: 16px;"))
        right_layout.addWidget(self.mode_combo)
        right_layout.addWidget(QLabel("AI 难度:", styleSheet="color: #AAAAAA; font-size: 16px;"))
        right_layout.addWidget(self.difficulty_combo)
        right_layout.addWidget(self.visual_sync)
        right_layout.addWidget(self.serial_dump)
        right_layout.addSpacing(20)
        right_layout.addWidget(self.btn_start)
        right_layout.addWidget(self.btn_calibrate)
        right_layout.addWidget(self.btn_ai_move)
        right_layout.addLayout(self.replay_row)
        right_layout.addStretch()
        right_layout.addWidget(self.btn_clear)
        # 复盘控制组默认隐藏
        for _w in (self.btn_replay_prev, self.btn_replay_next, self.btn_replay_auto, self.btn_replay_exit):
            _w.setVisible(False)

        # 左侧：棋盘 + 棋盘下方皮肤选择
        left_layout = QVBoxLayout()
        left_layout.setSpacing(12)
        left_layout.addWidget(self.board_widget, stretch=5)
        theme_row = QHBoxLayout()
        theme_row.addStretch()
        theme_row.addWidget(QLabel("棋盘皮肤:", styleSheet="color: #AAAAAA; font-size: 16px;"))
        theme_row.addWidget(self.theme_combo)
        theme_row.addStretch()
        left_layout.addLayout(theme_row)

        main_layout.addLayout(left_layout, stretch=5)
        main_layout.addWidget(right_panel, stretch=3)

    def on_mode_changed(self, index):
        if index == 1:
            self.btn_ai_move.setEnabled(False)
            self.btn_ai_move.setText("🚫 AI 已禁用")
            self.status_label.setText("👤👤 人人对战：黑棋先手，轮流点击棋盘落子")
        elif index == 2:
            self.btn_ai_move.setEnabled(self.game_state == "playing")
            self.btn_ai_move.setText("🤖 让 AI 下一步")
            self.status_label.setText("🤖🤖 双机对战：AI 自动对弈")
        else:
            self.btn_ai_move.setEnabled(self.game_state == "playing")
            self.btn_ai_move.setText("🤖 让 AI 下一步")
            self.status_label.setText("👤🤖 人机对战：你执黑先手")

    def on_difficulty_changed(self, index):
        """AI 难度切换：easy / standard / hard → 对应 ai_logic 搜索参数。"""
        names = ["easy", "standard", "hard"]
        self.difficulty = names[index] if 0 <= index < len(names) else "standard"
        self.status_label.setText(f"🎚 AI 难度：{self.difficulty_combo.currentText()}（已生效）")

    def on_visual_sync_toggled(self, checked):
        """切换视觉同步：勾选=摄像头识别物理棋盘；取消=手动点击棋盘落子。"""
        self.visual_sync_enabled = checked
        if checked:
            self.status_label.setText("📷 状态：视觉同步开启，请在物理棋盘上落子")
        else:
            self.status_label.setText("🖱️ 状态：视觉同步关闭，请点击棋盘落子")
            self.pending_ai_move = None
            self.blink_timer.stop()
            self.board_widget.update()

    def _on_quick_calibration(self):
        """UI 只负责把点击转发给契约入口；标定流程全部在 launcher 内部。"""
        if open_quick_calibration:
            open_quick_calibration()
        else:
            QMessageBox.information(self, "快速标定",
                                    "标定入口不可用（未找到 app.calibration_lite.launcher）")

    def on_serial_dump_toggled(self, checked):
        """切换串口调试输出：重建机械臂实现（勾选=SerialDumpRobot，取消=mock）。"""
        if getattr(self, "robot", None):
            try:
                self.robot.disconnect()
            except Exception:
                pass
        self.robot = get_robot(serial_dump=checked) if get_robot else None
        if checked:
            self.status_label.setText("🔌 状态：串口调试输出开启，指令将写入串口（COM5，串口助手开 COM6 查看）")
        else:
            self.status_label.setText("🖱️ 状态：串口调试输出关闭（mock 模式）")

    def on_board_clicked(self, row, col):
        """鼠标点击棋盘落子（仅视觉同步关闭时可用）。"""
        if self.replay_active:
            self.status_label.setText("提示：复盘模式下不能落子，请先退出复盘")
            return
        if self.game_state != "playing":
            self.status_label.setText("提示：请先点击「🚀 开始对局」")
            return
        if self.visual_sync_enabled:
            self.status_label.setText("提示：请先取消勾选「📷 视觉同步」再手动落子")
            return
        if self.ai_is_thinking:
            self.status_label.setText("提示：AI 正在思考，请稍候")
            return
        if self.mode_combo.currentIndex() == 2:
            self.status_label.setText("提示：双机对战模式不允许手动落子")
            return
        if not self.board.is_valid_move(row, col):
            self.status_label.setText("提示：该位置已有棋子，请换一个位置")
            return

        self._sync_current_player_from_grid()
        if self.mode_combo.currentIndex() == 0 and self.board.current_player != Stone.BLACK:
            self.status_label.setText("提示：轮到 AI 落子，请稍候")
            return

        self.board.place_stone(row, col)
        self.move_history.append((row, col, self.board.grid[row][col]))
        snd_place()
        self.board_widget.update()

        if self._check_game_over():
            return

        if self.mode_combo.currentIndex() == 0:
            self.status_label.setText(f"⚫ 黑棋已落子（{row + 1}行 {col + 1}列），AI 思考中...")
            self.trigger_ai_move()
        else:
            last = self.board.last_move
            color = self.board.grid[last[0]][last[1]]
            if color == Stone.BLACK:
                self.status_label.setText(f"⚫ 黑棋已落子（{last[0] + 1}行 {last[1] + 1}列），轮到白棋")
            else:
                self.status_label.setText(f"⚪ 白棋已落子（{last[0] + 1}行 {last[1] + 1}列），轮到黑棋")

    def _sync_current_player_from_grid(self):
        """根据棋盘实际黑白数量，修正 current_player（视觉同步会绕过 place_stone 直接改 grid）。"""
        black_count = 0
        white_count = 0
        for r in range(self.board.size):
            for c in range(self.board.size):
                if self.board.grid[r][c] == Stone.BLACK:
                    black_count += 1
                elif self.board.grid[r][c] == Stone.WHITE:
                    white_count += 1
        self.board.current_player = Stone.BLACK if black_count == white_count else Stone.WHITE

    def _check_game_over(self):
        """胜负/和棋判定，弹出美观提示框。返回 True 表示本局已结束。"""
        winner = self.board.check_winner(self.board.last_move)
        if winner is not None:
            self.game_over = True
            self.game_state = "over"
            self._set_status_flash(False)
            self._stop_clock()
            name = "黑棋" if winner == Stone.BLACK else "白棋"
            self.status_label.setText(f"🏆 {name} 获胜！")
            self.btn_ai_move.setEnabled(False)
            self.btn_start.setText("🚀 再来一局")
            snd_win()
            dlg = GameOverDialog(
                title_text="对局结束",
                message_text=f"🏆 {name} 五子连珠，获胜！",
                accent_color="#FFD700",
                icon="🏆",
                parent=self,
            )
            dlg.replay_clicked.connect(self._open_replay)
            dlg.save_clicked.connect(self._save_game_record)
            dlg.accepted.connect(self.start_game)
            dlg.exec_()
            return True
        if self.board.is_full():
            self.game_over = True
            self.game_state = "over"
            self._set_status_flash(False)
            self._stop_clock()
            self.status_label.setText("🤝 和棋，棋盘已满")
            self.btn_ai_move.setEnabled(False)
            self.btn_start.setText("🚀 再来一局")
            dlg = GameOverDialog(
                title_text="和棋",
                message_text="棋盘已满，本局不分胜负。",
                accent_color="#8A8A8A",
                icon="🤝",
                parent=self,
            )
            dlg.replay_clicked.connect(self._open_replay)
            dlg.save_clicked.connect(self._save_game_record)
            dlg.accepted.connect(self.start_game)
            dlg.exec_()
            return True
        return False

    def _find_changed_cell(self, before):
        """对比同步前后的棋盘，找出最新落下的那颗棋 (row, col, stone)。"""
        for r in range(self.board.size):
            for c in range(self.board.size):
                if before[r][c] != self.board.grid[r][c] and self.board.grid[r][c] != Stone.EMPTY:
                    return r, c, self.board.grid[r][c]
        return None

    def _update_status_by_count(self):
        """每 1 秒用黑白棋子数量推导当前状态（黑先手轮流：黑数==白数 → 轮到黑；黑数==白数+1 → 轮到白）。

        相比"检测落子位置变化"，数量法不受棋子闪帧影响，避免把"白棋落子"误报成"黑棋已落子"。
        """
        if self.game_state != "playing" or self.ai_is_thinking or self.pending_ai_move:
            return  # 对局外 / AI 思考中 / 虚影等待确认，不覆盖对应文案

        black_count = 0
        white_count = 0
        for r in range(self.board.size):
            for c in range(self.board.size):
                if self.board.grid[r][c] == Stone.BLACK:
                    black_count += 1
                elif self.board.grid[r][c] == Stone.WHITE:
                    white_count += 1

        if black_count == 0 and white_count == 0:
            self.status_label.setText("🚀 对局开始，黑棋先手，请落黑棋")
            self._set_status_flash(True)
            return
        if black_count == white_count:
            turn_stone = Stone.BLACK
        elif black_count == white_count + 1:
            turn_stone = Stone.WHITE
        else:
            self.status_label.setText("⚠️ 棋子数量异常，请检查物理棋盘")
            self._set_status_flash(False)
            return

        mode = self.mode_combo.currentIndex()
        if mode == 1:  # 人人对战
            self._set_status_flash(False)
            if turn_stone == Stone.BLACK:
                self.status_label.setText("⚪ 白棋已落子，轮到黑棋")
            else:
                self.status_label.setText("⚫ 黑棋已落子，轮到白棋")
        elif mode == 2:  # 双机对战
            self._set_status_flash(False)
            if turn_stone == Stone.BLACK:
                self.status_label.setText("⚪ 白棋已落子，轮到黑棋（点击「🤖 让 AI 下一步」）")
            else:
                self.status_label.setText("⚫ 黑棋已落子，轮到白棋（点击「🤖 让 AI 下一步」）")
        else:  # 人机对战：玩家执黑，AI 执白
            if turn_stone == Stone.BLACK:
                self.status_label.setText("⚪ 白棋已落子，轮到你了（请落黑棋）")
                self._set_status_flash(True)   # 轮到玩家 → 金色闪烁提醒
            else:
                self.status_label.setText("⚫ 黑棋已落子，轮到 AI（点击「🤖 让 AI 下一步」）")
                self._set_status_flash(False)

    def poll_camera_queue(self):
        latest_state = consume_latest_board_state(self.camera_queue)
        if latest_state is not None:
            if self.replay_active:
                return  # 复盘模式下不响应摄像头，防止覆盖复盘画面
            if not self.visual_sync_enabled:
                return  # 手动落子模式：摄像头画面继续，但不再覆盖棋盘

            before = [row[:] for row in self.board.grid]
            update_board_from_camera(self.board, latest_state)
            self._sync_current_player_from_grid()

            # 识别视觉同步带来的最新落子：记录棋谱、音效，并更新 last_move 和胜负判定
            changed = self._find_changed_cell(before)
            if changed is not None:
                r, c, stone = changed
                self.board.last_move = (r, c)
                self.move_history.append((r, c, stone))
                snd_place()
                if self.game_state == "playing" and self._check_game_over():
                    self.board_widget.update()
                    return

            # 🌟 视觉校验：摄像头确认玩家摆对了实体棋子！
            if self.pending_ai_move:
                r = self.pending_ai_move['row']
                c = self.pending_ai_move['col']
                expected_color = self.pending_ai_move['color']

                if self.board.grid[r][c] == expected_color:
                    print(f"✅ 视觉确认：成功放置 {('黑棋' if expected_color == Stone.BLACK else '白棋')} ！")
                    self.pending_ai_move = None
                    self.blink_timer.stop()
                    self.btn_ai_move.setEnabled(True)
                    self.btn_ai_move.setText("🤖 让 AI 下一步")
                    self.status_label.setText(f"⚪ 白棋已落子（{r + 1}行 {c + 1}列），轮到你了（请落黑棋）")

                    # 🌟 彩蛋：双机对战(模式2) 的全自动连发逻辑！
                    if self.mode_combo.currentIndex() == 2:
                        self.status_label.setText("🔥 自动触发下一手...")
                        # 等你手缩回去 1.5 秒后，自动命令 AI 继续下！
                        QTimer.singleShot(1500, self.trigger_ai_move)

            # 每 1 秒用黑白子数校正状态文案（闪烁不影响总数，避免误报"黑棋已落子"）
            self._status_ticks += 1
            if self._status_ticks >= 10:
                self._status_ticks = 0
                self._update_status_by_count()

            self.board_widget.update()

    def trigger_ai_move(self):
        if self.ai_is_thinking or get_best_move is None:
            return
        if self.game_state != "playing":
            self.status_label.setText("提示：请先点击「🚀 开始对局」")
            return

        self.status_label.setText("🧠 AI 思考中")
        self.ai_is_thinking = True
        self.btn_ai_move.setEnabled(False)

        # 启动纯后台计算线程
        threading.Thread(target=self._ai_worker_thread, daemon=True).start()

    def _ai_worker_thread(self):
        try:
            board_copy = copy.deepcopy(self.board)

            black_count = 0
            white_count = 0
            for r in range(board_copy.size):
                for c in range(board_copy.size):
                    if board_copy.grid[r][c] == Stone.BLACK:
                        black_count += 1
                    elif board_copy.grid[r][c] == Stone.WHITE:
                        white_count += 1

            ai_color = Stone.BLACK if black_count == white_count else Stone.WHITE
            color_name = "黑棋" if ai_color == Stone.BLACK else "白棋"
            print(f"🤖 [AI 引擎] 当前判定 AI 执 {color_name}...")

            _t0 = time.time()
            best_r, best_c = get_best_move(board_copy, ai_color, self.difficulty)
            self.last_ai_time = time.time() - _t0
            print(f"⏱ [AI 引擎] 思考耗时 {self.last_ai_time:.2f}s（难度 {self.difficulty}）")

            if best_r is not None and best_c is not None:
                # 强制转换为原生 int，防止 numpy 类型引发绘图错误
                best_r, best_c = int(best_r), int(best_c)

                if self.visual_sync_enabled:
                    if self.robot:
                        # 上位机接口契约：把棋盘坐标转成 point_id 后下发
                        result = self.robot.place_piece(row_col_to_point_id(best_r, best_c))
                        if result != SUCCESS:
                            print(f"⚠️ [指令下发] 机械臂指令失败: {result}（目标：行 {best_r}, 列 {best_c}）")
                    else:
                        print(f"🎯 [指令下发] 请把 {color_name} 放在：行 {best_r}, 列 {best_c}")
                else:
                    print(f"🎯 [AI] {color_name} 落子：行 {best_r}, 列 {best_c}")

                # 🌟 发射安全信号给主线程
                self.ai_move_ready_signal.emit(best_r, best_c, ai_color)
            else:
                self.ai_move_failed_signal.emit()

        except Exception as e:
            print(f"❌ 后台执行线程发生严重错误: {e}")
            self.ai_move_failed_signal.emit()

    # 🌟 信号接收者 1：成功算出落子
    def set_pending_move(self, r, c, color):
        self.ai_is_thinking = False
        if not self.visual_sync_enabled:
            # 手动落子模式：AI 直接落到棋盘上，无需摄像头确认
            self._sync_current_player_from_grid()
            if self.board.is_valid_move(r, c):
                self.board.place_stone(r, c)
                self.move_history.append((r, c, color))
                snd_place()
                self.board_widget.update()
                if self._check_game_over():
                    self.btn_ai_move.setEnabled(False)
                    return
                color_name = "黑棋" if color == Stone.BLACK else "白棋"
                self.status_label.setText(f"{color_name}已落子（{r + 1}行 {c + 1}列），轮到你了（请落黑棋）")
            else:
                self.status_label.setText("状态：等待落子...")
            self.btn_ai_move.setEnabled(True)
            self.btn_ai_move.setText("🤖 让 AI 下一步")
            return

        self.pending_ai_move = {'row': r, 'col': c, 'color': color}
        color_name = "黑子" if color == Stone.BLACK else "白子"
        self.status_label.setText(f"👉 请在红圈处放置实体 {color_name}")
        self.btn_ai_move.setText(f"⏳ 等待放置...")
        self.blink_timer.start(500)
        self.board_widget.update()  # 强制立刻刷新 UI 画出虚影

    # 🌟 信号接收者 2：计算失败（比如棋盘满了）
    def handle_ai_failed(self):
        self.ai_is_thinking = False
        self.status_label.setText("状态：等待落子...")
        self.btn_ai_move.setEnabled(self.game_state == "playing")

    def start_game(self):
        """开始新对局；对局中点击 = 重新开始。"""
        self.board.reset()
        self.pending_ai_move = None
        self.blink_timer.stop()
        self.ai_is_thinking = False
        self.game_over = False
        self.game_state = "playing"
        self.btn_start.setText("🔄 重新开始")
        self.btn_ai_move.setEnabled(self.mode_combo.currentIndex() != 1)
        self.btn_ai_move.setText("🤖 让 AI 下一步")
        self.board_widget.update()

        # ---- 新对局：重置计时 / 棋谱 / 闪烁 / 复盘 ----
        self.move_history = []
        self.last_ai_time = 0.0
        self.game_start_time = time.time()
        self._set_status_flash(False)
        self.time_label.setText("⏱ 本局用时 00:00  |  AI 思考 --")
        self._exit_replay_controls()

        # ---- 连接机械臂：开始对局即建立串口链路（发出 init 帧） ----
        if self.robot:
            try:
                if not self.robot.get_status().get("connected"):
                    self.robot.connect()
            except Exception:
                pass

        if self.mode_combo.currentIndex() == 1:
            self.status_label.setText("🚀 对局开始！黑棋先手，请轮流点击棋盘落子")
        else:
            self.status_label.setText("🚀 对局开始！黑棋先手")

    def reset_game(self):
        """格式化物理棋盘：清空棋盘并回到未开始状态。"""
        self.board.reset()
        self.pending_ai_move = None
        self.blink_timer.stop()
        self.ai_is_thinking = False
        self.game_over = False
        self.game_state = "idle"
        self.btn_start.setText("🚀 开始对局")
        self.btn_ai_move.setEnabled(False)
        self.btn_ai_move.setText("🤖 让 AI 下一步")
        self.board_widget.update()

        # ---- 重置计时 / 棋谱 / 闪烁 / 复盘 ----
        self.move_history = []
        self.last_ai_time = 0.0
        self.game_start_time = None
        self._set_status_flash(False)
        self.time_label.setText("⏱ 本局用时 00:00  |  AI 思考 --")
        self._exit_replay_controls()

        self.status_label.setText("棋盘已清空，点击「🚀 开始对局」开始")

    def _exit_replay_controls(self):
        """隐藏复盘控制按钮并清空复盘状态（供开始/重置新对局时调用）。"""
        self.replay_timer.stop()
        self.btn_replay_auto.setText("▶ 自动播放")
        self.replay_active = False
        self.replay_moves = []
        self.replay_idx = 0
        self._replay_snapshot = None
        self._replay_last_move = None
        for _w in (self.btn_replay_prev, self.btn_replay_next, self.btn_replay_auto, self.btn_replay_exit):
            _w.setVisible(False)
        self._replay_controls_shown = False
        self.btn_start.setEnabled(True)
        self.btn_ai_move.setEnabled(self.game_state == "playing" and self.mode_combo.currentIndex() != 1)
        self.btn_clear.setEnabled(True)

    def _tick_ai_thinking(self):
        """AI 思考时状态栏显示滚动小点动画。"""
        if self.ai_is_thinking:
            self.ai_thinking_dots = (self.ai_thinking_dots + 1) % 4
            self.status_label.setText("🧠 AI 思考中" + "." * self.ai_thinking_dots)

    # ==========================================
    # 对局计时 / AI 耗时显示
    # ==========================================
    def _tick_clock(self):
        """每秒刷新本局用时与 AI 思考耗时。"""
        ai_str = f"{self.last_ai_time:.2f}s" if self.last_ai_time > 0 else "--"
        if self.game_state == "playing" and self.game_start_time is not None:
            elapsed = int(time.time() - self.game_start_time)
            mm, ss = divmod(elapsed, 60)
            self.time_label.setText(f"⏱ 本局用时 {mm:02d}:{ss:02d}  |  AI 思考 {ai_str}")
        else:
            self.time_label.setText(f"⏱ 本局用时 00:00  |  AI 思考 {ai_str}")

    def _stop_clock(self):
        """对局结束：冻结并显示本局总用时与 AI 思考耗时。"""
        ai_str = f"{self.last_ai_time:.2f}s" if self.last_ai_time > 0 else "--"
        if self.game_start_time is not None:
            elapsed = int(time.time() - self.game_start_time)
            mm, ss = divmod(elapsed, 60)
            self.time_label.setText(f"⏱ 本局用时 {mm:02d}:{ss:02d}  |  AI 思考 {ai_str}")
        else:
            self.time_label.setText(f"⏱ 本局用时 00:00  |  AI 思考 {ai_str}")

    # ==========================================
    # "轮到玩家" 醒目提示闪烁
    # ==========================================
    _STATUS_STYLE_DEFAULT = ("font-size: 16px; font-weight: bold; padding: 15px;"
                             " background-color: #1E1E1E; border-radius: 8px; border-left: 4px solid #00E5FF;")
    _STATUS_STYLE_FLASH = ("font-size: 16px; font-weight: bold; padding: 15px; color: #FFD700;"
                           " background-color: #3A2E12; border-radius: 8px; border-left: 4px solid #FFD700;")

    def _set_status_flash(self, on):
        """开启/关闭状态栏金色闪烁（轮到玩家时醒目提醒）。"""
        if on == self.flash_enabled:
            return
        self.flash_enabled = on
        if on:
            self.flash_state = True
            self.status_label.setStyleSheet(self._STATUS_STYLE_FLASH)
        else:
            self.flash_state = False
            self.status_label.setStyleSheet(self._STATUS_STYLE_DEFAULT)

    def _tick_status_flash(self):
        """闪烁定时器回调：交替切换金/默认边框。"""
        if not self.flash_enabled:
            return
        self.flash_state = not self.flash_state
        self.status_label.setStyleSheet(self._STATUS_STYLE_FLASH if self.flash_state else self._STATUS_STYLE_DEFAULT)

    # ==========================================
    # 复盘回放 / 棋谱保存
    # ==========================================
    def _open_replay(self):
        """进入复盘模式：基于本局 move_history 逐步重放。"""
        if not self.move_history:
            QMessageBox.information(self, "复盘回放", "本局没有可回放的棋谱。")
            return
        self.replay_active = True
        self.replay_moves = [m for m in self.move_history]
        self.replay_idx = 0
        # 保存当前棋盘快照，退出复盘时恢复现场
        self._replay_snapshot = [row[:] for row in self.board.grid]
        self._replay_last_move = self.board.last_move
        self.board.reset()

        for _w in (self.btn_replay_prev, self.btn_replay_next, self.btn_replay_auto, self.btn_replay_exit):
            _w.setVisible(True)
        self._replay_controls_shown = True
        self.btn_start.setEnabled(False)
        self.btn_ai_move.setEnabled(False)
        self.btn_clear.setEnabled(False)
        self._set_status_flash(False)
        self._render_replay_at(0)

    def _render_replay_at(self, idx):
        """把棋盘渲染到第 idx 手（idx 为已落子数，0 = 空棋盘）。"""
        self.board.reset()
        for i in range(idx):
            r, c, stone = self.replay_moves[i]
            self.board.grid[r][c] = stone
        if idx > 0:
            self.board.last_move = (self.replay_moves[idx - 1][0], self.replay_moves[idx - 1][1])
        self.replay_idx = idx
        if idx == 0:
            self.status_label.setText(f"📼 复盘模式：第 0 手（空棋盘），共 {len(self.replay_moves)} 手")
        else:
            r, c, stone = self.replay_moves[idx - 1]
            name = "黑棋" if stone == Stone.BLACK else "白棋"
            self.status_label.setText(
                f"📼 复盘：第 {idx}/{len(self.replay_moves)} 手，{name} 第{r + 1}行 第{c + 1}列")
        self.board_widget.update()

    def _replay_step(self, delta):
        """复盘手动步进：delta=1 下一步，delta=-1 上一步。"""
        if not self.replay_active:
            return
        new_idx = self.replay_idx + delta
        if new_idx < 0:
            self.status_label.setText("📼 已回放到第一步（空棋盘）")
            return
        if new_idx > len(self.replay_moves):
            new_idx = len(self.replay_moves)
            self.status_label.setText("📼 已回放到最后一手")
        self._render_replay_at(new_idx)

    def _replay_toggle_auto(self):
        """自动播放开关。"""
        if not self.replay_active:
            return
        if self.replay_timer.isActive():
            self.replay_timer.stop()
            self.btn_replay_auto.setText("▶ 自动播放")
        else:
            if self.replay_idx >= len(self.replay_moves):
                self._render_replay_at(0)
            self.btn_replay_auto.setText("⏸ 暂停")
            self.replay_timer.start(800)

    def _replay_auto_next(self):
        """自动播放定时器回调：每秒进一手。"""
        if not self.replay_active:
            return
        if self.replay_idx >= len(self.replay_moves):
            self.replay_timer.stop()
            self.btn_replay_auto.setText("▶ 自动播放")
            self.status_label.setText("📼 回放结束")
            return
        self._render_replay_at(self.replay_idx + 1)

    def _replay_exit(self):
        """退出复盘：恢复对局结束时的棋盘现场。"""
        self.replay_timer.stop()
        self.btn_replay_auto.setText("▶ 自动播放")
        if self._replay_snapshot is not None:
            for r in range(self.board.size):
                for c in range(self.board.size):
                    self.board.grid[r][c] = self._replay_snapshot[r][c]
            self.board.last_move = self._replay_last_move
        self._exit_replay_controls()
        self.board_widget.update()
        self.status_label.setText("已退出复盘，回到对局")

    def _save_game_record(self):
        """把本局棋谱保存为 txt 文件（默认存到桌面）。"""
        if not self.move_history:
            QMessageBox.information(self, "保存棋谱", "本局没有可保存的棋谱。")
            return
        ts = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
        desktop = os.path.join(os.path.expanduser("~"), "Desktop")
        if not os.path.isdir(desktop):
            desktop = os.path.expanduser("~")  # 桌面被重定向等情况下退回用户主目录
        path = os.path.join(desktop, f"五子棋棋谱_{ts}.txt")
        lines = [
            f"五子棋对局记录  {ts}",
            f"AI 难度：{self.difficulty}",
            f"总手数：{len(self.move_history)}",
            "",
        ]
        for i, (r, c, stone) in enumerate(self.move_history, 1):
            name = "黑" if stone == Stone.BLACK else "白"
            lines.append(f"{i:02d}. {name} 第{r + 1}行 第{c + 1}列")
        try:
            with open(path, "w", encoding="utf-8") as f:
                f.write("\n".join(lines))
            QMessageBox.information(self, "保存棋谱", f"棋谱已保存：\n{path}")
        except Exception as e:
            QMessageBox.warning(self, "保存棋谱", f"保存失败：{e}")

    def closeEvent(self, event):
        self.update_timer.stop()
        if getattr(self, "camera_thread", None): self.camera_thread.stop()
        if getattr(self, "robot", None): self.robot.disconnect()
        super().closeEvent(event)