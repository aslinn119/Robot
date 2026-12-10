"""视觉注视执行器：读目标位置 → gaze_controller 计算 → 发 HeadPosition → 停稳回正。

把 gaze_controller（纯函数核心，已 16 项单测）接到 ROS 实机：
- look_at_person：读 ros_face_node/face_detect（返回 [cx, cy, area]）→ 注视玩家。
- search_card：读卡牌位置（B 的位置通道，见下 _read_card_center，待接入）→ 搜索/对准卡牌。

返回 (ok, code, message)：
- ok=True → 上层回执 settled=true（已停稳并回正）。
- ok=False → code 为 NO_FACE / NO_TARGET / CAPABILITY_UNAVAILABLE，且已停稳则 settled=true。

待实机确认：
1. FaceDetect 响应字段名（.srv 不在本地备份，按 facedetect_node.py 的 return [result] 推断为
   一维数组 [cx, cy, area]，且检测在 resize 0.5 的 320×240 图上，坐标需 ×2 归一到 640×480）。
2. 关节方向：pan/tilt 正负与左转右转/抬头低头的对应（gaze_controller 的 pixel_error 符号留待标定）。
3. search_card 的卡牌位置源：C 文档 §5 明确"单次 capture 坐标不等于实时位置输入"，需与 B 协调
   只含位置的实时通道，或 D 自己订阅相机做位置感知；首版 _read_card_center 返回 None。
"""
import time

from robot_strategy.gaze_controller import GazeController

PREFIX = '/MediumSize/BodyHub/'
FACE_DETECT = 'ros_face_node/face_detect'
HEAD_HZ = 50
# facedetect_node 在 resize 0.5 的 320×240 图上检测；gaze_controller 用 640×480 中心。
FACE_SCALE = 2.0


def parse_face_response(resp_data):
    """把 FaceDetect 响应解析为 640×480 的 (cx, cy)，未检测到返回 None。

    resp_data 形如 [cx, cy, area]（320×240 坐标，area=0 表示未检测到）。
    纯函数，离线可测。
    """
    if not resp_data or len(resp_data) < 3:
        return None
    cx, cy, area = resp_data[0], resp_data[1], resp_data[2]
    if area is None or float(area) <= 0:
        return None
    return float(cx) * FACE_SCALE, float(cy) * FACE_SCALE


class HeadPublisher:
    """封装头部关节读取与 HeadPosition 发布（与 head_action.py 同通道）。"""

    def __init__(self):
        import rospy
        from bodyhub.msg import JointControlPoint
        from bodyhub.srv import SrvTLSstring, SrvServoAllRead
        self._JCP = JointControlPoint
        rospy.wait_for_service(PREFIX + 'GetMasterID', timeout=3)
        rospy.wait_for_service(PREFIX + 'GetJointAngle', timeout=3)
        self.owner = rospy.ServiceProxy(PREFIX + 'GetMasterID', SrvTLSstring)
        self.angles = rospy.ServiceProxy(PREFIX + 'GetJointAngle', SrvServoAllRead)
        self.pub = rospy.Publisher(PREFIX + 'HeadPosition', JointControlPoint, queue_size=2)

    def publish(self, pan, tilt):
        self.pub.publish(self._JCP(positions=[pan, tilt], mainControlID=2))


def read_face_center(timeout=1.0):
    """调 ros_face_node/face_detect，返回 640×480 的 (cx, cy) 或 None。"""
    import rospy
    try:
        rospy.wait_for_service(FACE_DETECT, timeout=timeout)
        from ros_face_node.srv import FaceDetect
        proxy = rospy.ServiceProxy(FACE_DETECT, FaceDetect)
        resp = proxy()
        # .srv 不在本地，字段名按 facedetect_node.py 推断为 data（一维数组）。
        data = getattr(resp, 'data', None)
        if data is None:
            data = list(resp) if hasattr(resp, '__iter__') else []
        return parse_face_response(list(data))
    except Exception:
        return None


def run_gaze(read_target, deadline, max_seconds, not_found_code, not_found_msg):
    """通用注视循环：读目标 → gaze_controller 步进 → 发 HeadPosition → 对准停稳 → 回正。

    read_target() 返回 (cx, cy) 或 None。
    返回 (ok, code, message)；无论成功失败都先回正（停稳收尾）。
    """
    controller = GazeController()
    head = HeadPublisher()
    budget = min(max_seconds, max(1.0, deadline - time.monotonic()))
    end = time.monotonic() + budget
    ok = False
    while time.monotonic() < end:
        center = read_target()
        pan, tilt = controller.step(center)
        head.publish(pan, tilt)
        if center is not None and controller.state == 'hold':
            ok = True
            break
        time.sleep(1.0 / HEAD_HZ)
    # 回正并停稳收尾（成功/失败都做）
    head.publish(0.0, 0.0)
    time.sleep(0.6)
    if ok:
        return True, None, None
    return False, not_found_code, not_found_msg


def run_look_at_person(deadline, max_seconds=6.0):
    """注视玩家。"""
    return run_gaze(read_face_center, deadline, max_seconds, 'NO_FACE', '未找到可用人脸，已停稳')


def _read_card_center():
    """读卡牌位置（待 B 提供实时位置通道，见模块 docstring）。"""
    return None


def run_search_card(deadline, max_seconds=8.0):
    """搜索并注视卡牌。位置源未接入前，返回 NO_TARGET（已停稳）。"""
    return run_gaze(_read_card_center, deadline, max_seconds, 'NO_TARGET', '未找到卡牌，已停稳')
