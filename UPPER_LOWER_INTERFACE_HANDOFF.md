# 五子棋机械臂上位机 UI × 下位机控制层交接说明

> 目标：让负责上位机 UI 的同学**不需要理解舵机 PWM、逆运动学、串口协议细节、标定算法**，也可以独立完成 UI 开发和联调。
>
> 当前分工原则：
> - **上位机 UI 同学**：负责界面、用户操作流程、状态展示、调用统一控制接口。
> - **控制/下位机侧**：负责机械臂连接、串口通信、PWM、标定数据、MoveJ / MoveL、吸取/落子动作、安全限制。
> - 两边通过本文件定义的 **Interface Contract（接口契约）** 连接，**不要互相直接改对方内部代码**。

---

## 1. 为什么一定要有 Interface Contract

现在项目里最容易出问题的情况是：

- UI 直接操作串口；
- UI 直接拼舵机 PWM；
- UI 直接读写标定 JSON；
- 控制层因为 UI 改页面而被迫改代码；
- 控制层内部重构后，UI 全部报错。

因此，UI 只需要知道：

> “我要让机械臂做什么”，而不是“机械臂内部怎么做到”。

例如：

```python
robot.place_piece("P77")
```

UI 只表示：**在 P77 落子**。

至于内部到底是：

```text
读取 P77 ABOVE 标定
→ 移动到 ABOVE
→ MoveL 垂直下降
→ 关闭真空 / 释放棋子
→ 垂直抬升回 ABOVE
→ 返回安全位置
```

这是控制层的职责，UI 不应该参与。

---

# 2. UI 唯一需要依赖的控制接口

当前 Lite 版本建议固定以下 8 个接口。

| 接口 | UI 看到的意义 | UI 典型用途 |
|---|---|---|
| `connect()` | 连接机械臂 | 点击“连接” |
| `disconnect()` | 断开机械臂 | 点击“断开” / 软件退出 |
| `get_status()` | 获取当前状态 | 刷新状态灯、按钮使能 |
| `place_piece(point_id)` | 在指定棋位落子 | 游戏模式下棋 |
| `move_above(point_id)` | 移到棋位正上方 | 标定 / 测试点位 |
| `home()` | 回到安全位 | 一键回安全位 |
| `stop()` | 紧急停止 | 红色急停按钮 |
| `calibration_ready()` | 标定是否满足运行条件 | 判断能否进入游戏 |

UI **只调用这些函数**。

---

# 3. 每个接口到底是什么意思

## 3.1 `connect()`

### UI 的理解

建立与机械臂控制系统的连接。

```python
ok = robot.connect()
```

### 成功后 UI 做什么

- “连接”按钮禁用；
- “断开”按钮启用；
- 状态显示 `CONNECTED / IDLE`；
- 允许执行 `home()`、`move_above()` 等动作。

### 控制层内部可能做什么

UI 不需要知道，但通常包括：

```text
打开串口
→ 验证设备
→ 读取控制板状态
→ 读取标定文件
→ 初始化控制状态机
```

### UI 不允许做的事

不要自己调用：

```python
serial.Serial(...)
```

也不要自己寻找 COM 口并直接向机械臂发送命令。

---

## 3.2 `disconnect()`

### UI 的理解

安全断开机械臂。

```python
robot.disconnect()
```

建议软件退出前也执行一次。

---

## 3.3 `get_status()`

这是 UI 最重要的状态来源。

建议返回统一结构：

```python
{
    "connected": True,
    "state": "IDLE",
    "busy": False,
    "calibration_ready": True,
    "current_point": "P77",
    "error": None
}
```

### 推荐的 `state`

```text
DISCONNECTED
CONNECTING
IDLE
MOVING
PICKING
PLACING
CALIBRATING
STOPPED
ERROR
```

UI 不需要猜机械臂在干嘛，只根据 `state` 更新页面。

例如：

```python
status = robot.get_status()

if status["state"] == "MOVING":
    disable_motion_buttons()
```

---

# 4. `point_id` 是什么

棋盘所有点位都使用统一的 `point_id`。

例如：

```text
P00
P01
...
P77
...
P1414
```

> 最终格式以控制层实际实现为准，但 UI 必须把棋盘坐标转换成唯一 `point_id` 后再调用接口。

UI 不保存某个点的 PWM。

错误示例：

```python
# UI 内禁止这样写
pwm = [1510, 1760, 1320, 1880, 1500]
robot.send_pwm(pwm)
```

正确方式：

```python
robot.move_above("P77")
```

控制层自己根据 P77 找到对应标定结果。

---

# 5. `move_above(point_id)`

## 作用

将机械臂末端移动到指定棋位的 **ABOVE 悬停点**。

```python
robot.move_above("P77")
```

这个接口主要用于：

- 标定；
- 测试某个棋位；
- 验证自动生成的点位是否准确；
- 游戏调试。

### 特别注意

`move_above()` **不是落子**。

它只移动到棋盘上方的安全高度，不执行：

- 下压；
- 松棋；
- 真空泵关闭；
- MoveL 下落。

---

# 6. `place_piece(point_id)`

这是游戏模式最重要的接口。

```python
robot.place_piece("P77")
```

## UI 看到的逻辑

> “把当前已经吸住的棋子放到 P77。”

UI 不需要控制落子过程中的每一步。

## 控制层必须保证的动作顺序

当前项目要求落子尽量采用垂直路径：

```text
当前安全位置
      ↓
移动到目标 ABOVE
      ↓
MoveL 垂直下降
      ↓
到 PLACE / RELEASE 高度
      ↓
释放棋子
      ↓
MoveL 垂直抬升
      ↓
回到 ABOVE
```

### 为什么不能让 UI 自己拆成 5 个动作

如果 UI 自己写：

```python
move_above()
move_down()
pump_off()
move_up()
```

中间任何一步失败，机械臂都可能停在危险位置。

所以必须封装为一个原子级业务接口：

```python
place_piece(point_id)
```

---

# 7. `home()`

```python
robot.home()
```

意义：机械臂回到预先定义的安全位 / Home 位。

适用：

- 开机后；
- 标定结束；
- 一轮棋局结束；
- 用户手动点击“回安全位”。

`home()` 的具体 PWM / 关节角度由控制层维护。

---

# 8. `stop()`

```python
robot.stop()
```

这个接口优先级最高。

UI 建议始终保留一个明显的：

```text
[ 紧急停止 ]
```

按钮。

无论当前是在：

- 移动；
- 取棋；
- 落子；
- 标定；

都应该能够调用 `stop()`。

### STOP 后状态

建议：

```text
STOPPED
```

而不是直接恢复 `IDLE`。

这样用户知道机械臂是“被停止了”，后续可以要求：

```text
重新确认
→ Home
→ 再继续
```

---

# 9. `calibration_ready()`

```python
ready = robot.calibration_ready()
```

只回答一个问题：

> 当前标定数据是否满足正常运行要求？

### UI 使用示例

```python
if not robot.calibration_ready():
    show_calibration_page()
else:
    show_game_page()
```

### UI 不应该检查

不要在 UI 里面：

```python
open("calibration.json")
```

然后自己判断有没有点位。

原因：标定规则以后还会改变。

UI 只认：

```python
True / False
```

---

# 10. UI 推荐工作流程

## 10.1 软件启动

```text
打开软件
   ↓
connect()
   ↓
读取 get_status()
   ↓
calibration_ready() ?
   ├─ No → 进入快速标定
   └─ Yes → 进入正常游戏界面
```

---

## 10.2 游戏落子

```text
AI / 用户得到目标棋位
        ↓
转换成 point_id
        ↓
检查 get_status()
        ↓
确认 connected + IDLE
        ↓
place_piece(point_id)
        ↓
等待动作结束
        ↓
get_status()
        ↓
IDLE → 更新棋盘
ERROR → 提示用户
```

---

## 10.3 标定 / 点位测试

```text
用户选择 P77
      ↓
move_above("P77")
      ↓
观察实际机械臂位置
      ↓
如果不准
进入标定工具修改
      ↓
保存
      ↓
再次 move_above("P77")
```

---

# 11. 非阻塞问题：UI 不能因为机械臂运动卡死

机械臂动作可能持续 1~数秒。

因此 UI 不要把长动作直接阻塞在主线程。

错误：

```python
def on_place_clicked():
    robot.place_piece("P77")
    # 如果这里需要等待 5 秒，UI 会直接卡住
```

推荐：

```text
UI thread
   │
   ├── 调用 robot command
   │
Worker / Controller
   │
   └── 执行机械臂动作

UI 定时 get_status()
```

如果当前实现的 API 是同步函数，则 UI 层使用：

- `QThread`
- `ThreadPoolExecutor`
- worker thread

包装即可。

**不要为了异步 UI 去修改控制算法内部。**

---

# 12. UI 按钮应该什么时候可用

建议 UI 根据状态控制按钮。

| 状态 | 连接 | Home | Move Above | Place | Stop |
|---|---:|---:|---:|---:|---:|
| DISCONNECTED | ✅ | ❌ | ❌ | ❌ | ❌ |
| IDLE | — | ✅ | ✅ | ✅ | ✅ |
| MOVING | — | ❌ | ❌ | ❌ | ✅ |
| PLACING | — | ❌ | ❌ | ❌ | ✅ |
| STOPPED | — | ✅ | ❌ | ❌ | — |
| ERROR | — | 视情况 | ❌ | ❌ | ✅ |

这样可以避免用户连续点击导致机械臂收到多个冲突命令。

---

# 13. 错误处理约定

建议控制层最终统一返回或抛出可识别的错误。

例如：

```text
NOT_CONNECTED
BUSY
INVALID_POINT
CALIBRATION_MISSING
UNREACHABLE
SERIAL_ERROR
MOTION_TIMEOUT
STOPPED
```

UI 只负责翻译成人能看懂的提示。

例如：

```python
INVALID_POINT
```

UI 显示：

```text
目标棋位不存在，请重新选择。
```

而不是把 Python traceback 直接显示给用户。

---

# 14. UI 不需要碰的内容

下面这些全部属于控制层内部实现。

UI 同学原则上 **不要修改，也不要依赖其文件结构**：

```text
串口协议
COM 口底层通信
PWM 数值
Servo ID
MoveJ
MoveL 插值
逆运动学
舵机限位
ABOVE PWM 数据
PLACE PWM 数据
标定 JSON
标定平均 / 插值
真空泵 GPIO / 指令
动作组
故障恢复
运动超时
```

也就是说：

```text
UI = What
Controller = How
```

---

# 15. 建议的代码目录边界

推荐项目结构类似：

```text
project/
│
├── ui/
│   ├── main_window.py
│   ├── game_page.py
│   ├── calibration_page.py
│   └── widgets/
│
├── robot_api/
│   ├── interface.py        ← UI 唯一允许 import 的入口
│   └── models.py
│
├── controller/
│   ├── serial_driver.py
│   ├── motion.py
│   ├── calibration.py
│   ├── vacuum.py
│   └── safety.py
│
└── calibration/
    └── *.json
```

UI：

```python
from robot_api.interface import RobotInterface
```

不要：

```python
from controller.serial_driver import ...
from controller.motion import ...
```

---

# 16. UI 开发阶段可以使用 Mock Robot

UI 同学不需要一直连接真机械臂。

可以先实现一个：

```python
class MockRobot:
    def connect(self):
        return True

    def disconnect(self):
        return True

    def get_status(self):
        return {
            "connected": True,
            "state": "IDLE",
            "busy": False,
            "calibration_ready": True,
            "current_point": None,
            "error": None,
        }

    def move_above(self, point_id):
        print("MOCK move above:", point_id)

    def place_piece(self, point_id):
        print("MOCK place:", point_id)

    def home(self):
        print("MOCK home")

    def stop(self):
        print("MOCK STOP")

    def calibration_ready(self):
        return True
```

UI 开发完成后，只需要把：

```python
MockRobot()
```

换成：

```python
RobotInterface()
```

即可开始真机联调。

---

# 17. 一个完整的 UI 调用示例

```python
robot = RobotInterface()

# 1. 连接
if not robot.connect():
    show_error("机械臂连接失败")
    return

# 2. 检查标定
if not robot.calibration_ready():
    open_calibration_page()
    return

# 3. 回安全位
robot.home()

# 4. 测试某个点
robot.move_above("P77")

# 5. 落子
robot.place_piece("P77")

# 6. 查询状态
status = robot.get_status()
print(status)

# 7. 紧急情况
robot.stop()

# 8. 退出软件
robot.disconnect()
```

---

# 18. 当前 Lite 版本 UI 的核心目标

目前不要把 UI 做成一个“大而全的机械臂控制软件”。

Lite 版本只优先覆盖：

```text
① 连接机械臂
② 快速标定
③ 点位测试
④ 一键回安全位
⑤ 一键取料 / 下棋
⑥ 状态显示
⑦ 紧急停止
```

高级 PWM 编辑、复杂动作组编辑、底层串口调试等功能以后再进入高级模式。

---

# 19. 当前双方最重要的约定

## UI 同学负责

```text
界面
按钮
棋盘交互
状态显示
页面流程
异步调用包装
错误提示
```

## 控制侧负责

```text
RobotInterface 实现
串口
PWM
标定
MoveJ / MoveL
取棋 / 落子动作
真空泵
安全控制
超时 / 停止 / 恢复
```

## 双方共同维护

只有这一层：

```text
Interface Contract
```

如果以后要增加功能，例如：

```python
pick_piece()
reset_error()
run_self_test()
```

先双方确认接口定义，再各自在自己模块里实现。

**不要先改内部代码再通知对方。**

---

# 20. 联调时最小验收清单

UI 与控制层第一次合并时，只测试以下内容：

- [ ] `connect()` 能正常连接；
- [ ] `get_status()` 能正常返回；
- [ ] `home()` 能安全执行；
- [ ] `move_above("P77")` 能到 P77 ABOVE；
- [ ] `place_piece("P77")` 能完整完成一次落子；
- [ ] 动作执行时 UI 不会卡死；
- [ ] 连续点击不会发送冲突命令；
- [ ] `stop()` 在运动过程中有效；
- [ ] `disconnect()` 正常释放资源；
- [ ] 标定未完成时 UI 不允许直接进入下棋。

只要这 10 项通过，UI 和控制层的第一阶段集成就算完成。

---

# 21. 一句话理解整个架构

```text
UI：我要 P77 落一颗棋。

↓

RobotInterface：place_piece("P77")

↓

控制层：自己完成 PWM / MoveJ / MoveL / 真空 / 安全控制。

↓

UI：只看成功、失败和当前状态。
```

这就是目前项目里 **上位机 UI 与机械臂控制代码之间的边界**。
