"""基于视觉反馈的头部注视控制器（纯函数核心 + 状态机，离线可测）。

设计依据（复用课程/厂家成果，不重造）：
- 厂家 `人脸追踪案例.py` 的 IBVS 思想：像素误差 → 比例控制 + 死区(15px) + 限幅(pan±90/tilt±25)。
- 相机内参 `head_camera.yaml`：640×480，fx=581.53/fy=586.66/cx=332.72/cy=243.34，
  用于"像素偏差 → 偏离角"的角度估计（对照实验用）。
- 目标检测前端可插拔：人脸用 `ros_face_node/face_detect`（返回中心+面积），
  卡牌用 B 的 ArUco `detectMarkers` corners 求中心；两者都归一化成统一的目标中心坐标。

与实机解耦：本模块只做"目标中心 → 头部目标角"的纯计算 + 状态切换，
实际发布 HeadPosition / 调用 face_detect 由上层执行器负责（离线可用模拟执行器验证）。
"""
import math

# 图像中心与相机内参（head_camera.yaml，640×480）
IMAGE_CX, IMAGE_CY = 320.0, 240.0
FX, FY = 581.53, 586.66

# 头部限幅（度）：参考厂家 人脸追踪案例 pan ±90、tilt ±25
PAN_LIMIT = 90.0
TILT_LIMIT = 25.0

# 中心容许区（像素死区）：目标中心在该范围内视为"对准"，保持不动
DEADBAND_PX = 15.0

# 比例控制增益与单步限幅（度/帧）：控制幅度上限，防过冲
GAIN = 0.01
MAX_STEP_DEG = 2.0

# 检测坐标平滑系数（指数移动平均）：减少抖动
ALPHA = 0.3

# 目标丢失后保持当前姿态的帧数，超过则进入搜索
LOST_HOLD_FRAMES = 15

# 主动搜索路径（九点，pan, tilt 度）。BodyHub 俯仰正值为低头。
SEARCH_PATH = [
    (0.0, 0.0), (-15.0, 0.0), (15.0, 0.0), (0.0, 10.0), (0.0, -10.0),
    (-15.0, 10.0), (15.0, 10.0), (-15.0, -10.0), (15.0, -10.0),
]


def pixel_error(target, center=(IMAGE_CX, IMAGE_CY)):
    """目标中心相对画面中心的像素偏差，返回 (error_pan, error_tilt)。

    error_pan = center_x - target_x：目标偏右时 error_pan 为负，
    水平右转为负。图像 y 向下增大，ID22 低头为正。
    直接返回关节方向的偏差，等效于厂商发布时对内部 tlt 取负。
    """
    cx, cy = target
    return center[0] - cx, cy - center[1]


def angle_from_pixels(error_px, focal=FX):
    """像素偏差 → 偏离角（度）。小角度近似，IBVS 的角度估计。"""
    return math.degrees(math.atan2(error_px, focal))


def control_step(error_px, gain=GAIN, deadband=DEADBAND_PX, max_step=MAX_STEP_DEG):
    """比例控制单步量：死区内为 0，否则 gain×误差，再按 max_step 限幅。"""
    if abs(error_px) <= deadband:
        return 0.0
    step = gain * error_px
    return max(-max_step, min(max_step, step))


def smooth(value, prev, alpha=ALPHA):
    """指数移动平均平滑，抑制几像素抖动。"""
    return alpha * value + (1.0 - alpha) * prev


def clamp_angle(angle, limit):
    """角度限幅到 [-limit, limit]。"""
    return max(-limit, min(limit, angle))


def pick_target(targets, last_target, center=(IMAGE_CX, IMAGE_CY)):
    """多人时选目标：优先距离上一目标最近（连续性），其次距离中心最近。

    不引入人脸身份识别，只靠位置连续性和距中心远近的简单规则。
    """
    if not targets:
        return None
    if last_target is None:
        return min(targets, key=lambda t: (t[0] - center[0]) ** 2 + (t[1] - center[1]) ** 2)
    return min(targets, key=lambda t: (t[0] - last_target[0]) ** 2 + (t[1] - last_target[1]) ** 2)


class GazeController:
    """头部注视状态机：idle / search / track / hold / lost。

    每帧输入当前目标中心（或 None），输出头部目标角 (pan, tilt)。
    - 有目标：track（比例控制逼近）→ hold（死区内保持）
    - 目标短暂丢失：lost（保持姿态 LOST_HOLD_FRAMES 帧）
    - 丢失超时或初始无目标：search（九点扫描，有范围/失败退出）
    """

    def __init__(self, pan_limit=PAN_LIMIT, tilt_limit=TILT_LIMIT):
        self.pan_limit = pan_limit
        self.tilt_limit = tilt_limit
        self.pan = 0.0
        self.tilt = 0.0
        self.state = 'idle'
        self.smooth_pan = 0.0
        self.smooth_tilt = 0.0
        self.lost_frames = 0
        self.search_index = 0
        self.last_target = None

    def start(self):
        """开始注视：若尚无目标则进入搜索。"""
        self.state = 'search'
        self.search_index = 0
        return self.pan, self.tilt

    def stop(self):
        """停止跟踪，释放头部控制。"""
        self.state = 'idle'
        self.lost_frames = 0
        self.search_index = 0
        return self.pan, self.tilt

    def step(self, target_center):
        """输入目标中心 (cx, cy) 或 None，返回头部目标角 (pan, tilt)。"""
        if target_center is None:
            return self._no_target()

        self.lost_frames = 0
        self.last_target = target_center
        ex, ey = pixel_error(target_center)
        self.smooth_pan = smooth(ex, self.smooth_pan)
        self.smooth_tilt = smooth(ey, self.smooth_tilt)

        # 死区内 → 保持（对准）
        if abs(self.smooth_pan) <= DEADBAND_PX and abs(self.smooth_tilt) <= DEADBAND_PX:
            self.state = 'hold'
            return self.pan, self.tilt

        # 比例控制逼近
        self.state = 'track'
        self.pan = clamp_angle(self.pan + control_step(self.smooth_pan), self.pan_limit)
        self.tilt = clamp_angle(self.tilt + control_step(self.smooth_tilt), self.tilt_limit)
        return self.pan, self.tilt

    def _no_target(self):
        """当前帧无目标：短暂保持，超时搜索。"""
        self.lost_frames += 1
        if self.state in ('track', 'hold', 'lost'):
            if self.lost_frames < LOST_HOLD_FRAMES:
                self.state = 'lost'
                return self.pan, self.tilt  # 保持当前姿态，不立即搜索
            self.state = 'search'
            self.search_index = 0
        if self.state == 'search':
            return self._search_step()
        return self.pan, self.tilt  # idle 保持

    def _search_step(self):
        """九点扫描，每帧移动到一个搜索点；扫完仍无目标则退出（失败退出机制）。"""
        if self.search_index >= len(SEARCH_PATH):
            self.state = 'idle'
            return self.pan, self.tilt
        target_pan, target_tilt = SEARCH_PATH[self.search_index]
        self.search_index += 1
        self.pan = clamp_angle(target_pan, self.pan_limit)
        self.tilt = clamp_angle(target_tilt, self.tilt_limit)
        return self.pan, self.tilt
