"""泵嘴舵机控制工具（5号舵机 = 气泵）。

通过串口向众灵主板发送舵机指令，用滑动开关控制气泵的吸气/放气。

指令格式（与 arm/test_arm.py、arm/command_arm.py 一致）：
  {#005P2500T0500!}   5号气泵 吸气（启动真空）
  {#005P0500T0500!}   5号气泵 放气（释放棋子）

串口默认值：COM5 / 115200（可在界面修改）。
"""

import sys
import serial
from serial.tools import list_ports

from PyQt5.QtCore import Qt
from PyQt5.QtWidgets import (
    QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout,
    QLabel, QPushButton, QComboBox, QSpinBox, QSlider, QFrame, QGroupBox,
)


class ServoPumpControl(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("🤖 气泵控制（5号舵机）")
        self.setFixedSize(520, 460)

        self.serial = None
        self._build_ui()

    def _build_ui(self):
        central = QWidget()
        self.setCentralWidget(central)
        self.setStyleSheet("""
            QMainWindow { background-color: #1E1E1E; }
            QLabel { color: #E0E0E0; font-family: 'Segoe UI', 'Microsoft YaHei'; font-size: 14px; }
            QGroupBox {
                color: #E0E0E0;
                border: 1px solid #3E3E42;
                border-radius: 10px;
                margin-top: 12px;
                font-size: 14px;
                font-weight: bold;
            }
            QGroupBox::title { subcontrol-origin: margin; left: 12px; padding: 0 4px; }
            QComboBox, QSpinBox {
                background-color: #3E3E42;
                color: white;
                border: 1px solid #555555;
                border-radius: 6px;
                padding: 4px 10px;
                font-size: 14px;
            }
            QPushButton {
                background-color: #007ACC;
                color: white;
                border: none;
                border-radius: 8px;
                font-size: 14px;
                font-weight: bold;
                padding: 8px 16px;
            }
            QPushButton:hover { background-color: #0098FF; }
            QPushButton:disabled { background-color: #555555; color: #888888; }
            QPushButton#connBtn { background-color: #2E8B57; }
            QPushButton#connBtn:hover { background-color: #3AA967; }
            QPushButton#discBtn { background-color: #D24545; }
            QPushButton#discBtn:hover { background-color: #E65A5A; }
            /* 滑动开关：关闭红色，打开绿色 */
            QSlider::groove:horizontal {
                height: 32px;
                border-radius: 16px;
                background: #D24545;
            }
            QSlider::groove:horizontal:on { background: #2E8B57; }
            QSlider::handle:horizontal {
                width: 44px;
                height: 44px;
                margin: -8px 0;
                border-radius: 22px;
                background: #FFFFFF;
                border: 2px solid #666;
            }
        """)

        root = QVBoxLayout(central)
        root.setSpacing(12)

        # ===== 串口连接区 =====
        conn_box = QGroupBox("串口连接")
        conn_layout = QHBoxLayout(conn_box)
        self.port_combo = QComboBox()
        self.port_combo.setMinimumWidth(180)
        conn_layout.addWidget(QLabel("串口:"))
        conn_layout.addWidget(self.port_combo)

        conn_layout.addWidget(QLabel("波特率:"))
        self.baud_combo = QComboBox()
        self.baud_combo.addItems(["115200", "9600", "57600"])
        conn_layout.addWidget(self.baud_combo)

        self.conn_btn = QPushButton("🔌 连接")
        self.conn_btn.setObjectName("connBtn")
        self.conn_btn.clicked.connect(self.toggle_connect)
        conn_layout.addWidget(self.conn_btn)
        root.addWidget(conn_box)

        # ===== 参数配置区 =====
        param_box = QGroupBox("参数配置（改完即生效）")
        param_layout = QHBoxLayout(param_box)

        param_layout.addWidget(QLabel("舵机ID:"))
        self.id_spin = QSpinBox()
        self.id_spin.setRange(0, 31)
        self.id_spin.setValue(5)  # 5号口 = 气泵（见 arm/command_arm.py）
        param_layout.addWidget(self.id_spin)

        param_layout.addWidget(QLabel("吸气PWM:"))
        self.pwm_on_spin = QSpinBox()
        self.pwm_on_spin.setRange(500, 2500)
        self.pwm_on_spin.setValue(2500)  # 高电平 = 开启气泵（吸气）
        param_layout.addWidget(self.pwm_on_spin)

        param_layout.addWidget(QLabel("放气PWM:"))
        self.pwm_off_spin = QSpinBox()
        self.pwm_off_spin.setRange(500, 2500)
        self.pwm_off_spin.setValue(500)  # 低电平 = 关闭气泵（放气）
        param_layout.addWidget(self.pwm_off_spin)

        param_layout.addWidget(QLabel("时间ms:"))
        self.time_spin = QSpinBox()
        self.time_spin.setRange(100, 3000)
        self.time_spin.setValue(500)  # 与文档 T0500 一致
        param_layout.addWidget(self.time_spin)
        root.addWidget(param_box)

        # ===== 滑动开关区 =====
        switch_box = QGroupBox("气泵控制")
        switch_layout = QVBoxLayout(switch_box)

        self.state_label = QLabel("🟢 气泵：放气（OFF）")
        self.state_label.setAlignment(Qt.AlignCenter)
        self.state_label.setStyleSheet("font-size: 20px; font-weight: bold; padding: 6px;")
        switch_layout.addWidget(self.state_label)

        self.slider = QSlider(Qt.Horizontal)
        self.slider.setRange(0, 1)
        self.slider.setValue(0)
        self.slider.setTickPosition(QSlider.NoTicks)
        self.slider.valueChanged.connect(self.on_slider_changed)
        switch_layout.addWidget(self.slider)

        hint_row = QHBoxLayout()
        hint_row.addStretch()
        hint_row.addWidget(QLabel("◀ 放气"))
        hint_row.addStretch()
        hint_row.addWidget(QLabel("吸气 ▶"))
        hint_row.addStretch()
        switch_layout.addLayout(hint_row)
        root.addWidget(switch_box, stretch=1)

        # ===== 状态/指令日志 =====
        self.cmd_label = QLabel("未发送指令")
        self.cmd_label.setAlignment(Qt.AlignCenter)
        self.cmd_label.setStyleSheet("color: #AAAAAA; font-size: 13px;")
        root.addWidget(self.cmd_label)

        self._refresh_ports()

    # ---------- 串口 ----------
    def _refresh_ports(self):
        self.port_combo.clear()
        ports = list_ports.comports()
        for p in ports:
            self.port_combo.addItem(f"{p.device}  ({p.description})", p.device)
        if not ports:
            self.port_combo.addItem("未检测到串口")

    def toggle_connect(self):
        if self.serial is not None and self.serial.is_open:
            self._disconnect()
        else:
            self._connect()

    def _connect(self):
        port = self.port_combo.currentData()
        if not port:
            self.cmd_label.setText("❌ 未检测到串口，请检查USB连接")
            return
        try:
            self.serial = serial.Serial(port, int(self.baud_combo.currentText()), timeout=1)
        except Exception as e:
            self.cmd_label.setText(f"❌ 连接失败: {e}")
            return
        self.conn_btn.setText("🔌 断开")
        self.conn_btn.setObjectName("discBtn")
        self.conn_btn.setStyle(self.conn_btn.style())
        self.cmd_label.setText(f"✅ 已连接 {port} @ {self.baud_combo.currentText()}")

    def _disconnect(self):
        if self.serial:
            try:
                self.serial.close()
            except Exception:
                pass
            self.serial = None
        self.conn_btn.setText("🔌 连接")
        self.conn_btn.setObjectName("connBtn")
        self.conn_btn.setStyle(self.conn_btn.style())
        self.cmd_label.setText("🔌 串口已断开")

    # ---------- 滑动开关 ----------
    def on_slider_changed(self, value):
        if value == 1:
            self.state_label.setText("🔴 气泵：吸气（真空启动）")
            self._send(self.pwm_on_spin.value())
        else:
            self.state_label.setText("🟢 气泵：放气（OFF）")
            self._send(self.pwm_off_spin.value())

    def _send(self, pwm: int):
        if self.serial is None or not self.serial.is_open:
            self.cmd_label.setText("⚠️ 未连接串口，指令未发送")
            return
        # 与文档格式一致：{ #005P2500T0500! }，P/T 补零到 4 位
        cmd = f"{{#{self.id_spin.value():03d}P{pwm:04d}T{self.time_spin.value():04d}!}}"
        try:
            self.serial.write((cmd + "\r\n").encode("utf-8"))
            self.cmd_label.setText(f"➡️ 已发送: {cmd}")
        except Exception as e:
            self.cmd_label.setText(f"❌ 发送失败: {e}")

    def closeEvent(self, event):
        if self.serial is not None and self.serial.is_open:
            try:
                self.serial.close()
            except Exception:
                pass
        super().closeEvent(event)


if __name__ == "__main__":
    app = QApplication(sys.argv)
    win = ServoPumpControl()
    win.show()
    sys.exit(app.exec_())
