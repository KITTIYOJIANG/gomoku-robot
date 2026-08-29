"""双摄像头预览：确认哪个编号是棋盘摄像头。看完按任意键关闭。"""
import cv2

caps = {}
for i in (0, 1):
    cap = cv2.VideoCapture(i)
    ret, frame = cap.read()
    caps[i] = cap
    if ret:
        cv2.imshow(f"Camera {i}", frame)

print("两个窗口已弹出：Camera 0 和 Camera 1")
print("请确认哪个窗口里显示的是【棋盘】，然后按任意键关闭。")
cv2.waitKey(0)
for cap in caps.values():
    cap.release()
cv2.destroyAllWindows()
print("已关闭。")
