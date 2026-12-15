"""正式 D 客户端的 BodyHub 控制会话。仅在机器人实机模式使用。"""
import os
from pathlib import Path
import subprocess
import sys
import time

PREFIX = '/MediumSize/BodyHub/'
IDLE_STATES = {'ready', 'pause'}
LOCK_PATH = Path.home() / '.ros' / 'roban_game_bodyhub.lock'


class BodyHubSession:
    def __init__(self, policy, *, person_gaze, safe_to_release, gaze_backend='haar'):
        self.policy = policy
        self.person_gaze = person_gaze
        self.gaze_backend = gaze_backend
        self.safe_to_release = safe_to_release
        self.acquired = False
        self.lock = None

    @staticmethod
    def rosservice(operation, name, *args):
        try:
            return subprocess.run(
                ['rosservice', operation, name, *args], check=True, timeout=4,
                capture_output=True, encoding='utf-8',
            ).stdout
        except (OSError, subprocess.SubprocessError) as exc:
            raise RuntimeError('ROS 服务 {} {} 调用失败，请现场核对'.format(operation, name)) from exc

    @staticmethod
    def fields(output):
        return dict((key.strip(), value.strip().strip('"\'')) for key, sep, value in
                    (line.partition(':') for line in output.splitlines()) if sep)

    def state(self):
        owner = self.fields(self.rosservice('call', PREFIX + 'GetMasterID', 'get'))
        status = self.fields(self.rosservice('call', PREFIX + 'GetStatus', 'get'))
        try:
            return (int(owner['data']), status['data'],
                    int(status['poseQueueSize']), int(status['jointQueueSize']))
        except (KeyError, ValueError) as exc:
            raise RuntimeError('BodyHub 状态回执格式无效') from exc

    def wait_for(self, owner, states):
        deadline = time.monotonic() + 3
        while True:
            current = self.state()
            if current[0] == owner and current[1] in states and current[2:] == (0, 0):
                return
            if time.monotonic() >= deadline:
                raise RuntimeError('BodyHub 未达到预期状态，最后回读 {}'.format(current))
            time.sleep(0.2)

    def __enter__(self):
        import fcntl

        LOCK_PATH.parent.mkdir(exist_ok=True)
        fd = os.open(str(LOCK_PATH), os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
        self.lock = os.fdopen(fd, 'a')
        try:
            try:
                fcntl.flock(self.lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError as exc:
                raise RuntimeError('另一候选的 D 实机客户端已经占用会话锁') from exc
            if self.person_gaze and self.gaze_backend == 'haar':
                detector_type = self.rosservice('type', '/ros_face_node/face_detect').strip()
                if detector_type != 'ros_face_node/FaceDetect':
                    raise RuntimeError('厂商人脸服务类型不匹配：' + detector_type)
            current = self.state()
            if current[0] == 2 and current[1] in IDLE_STATES and current[2:] == (0, 0):
                print('BodyHub 复用现场已准备的 ID 2 会话', flush=True)
                return self
            if self.policy != 'prepare' or current != (0, 'preReady', 0, 0):
                raise RuntimeError('BodyHub 当前状态 {}，需要现场协调控制会话'.format(current))
            if not sys.stdin.isatty():
                raise RuntimeError('准备 BodyHub 会话需要现场交互终端')
            confirmation = input('已确认机器人有支撑、停止方式明确且动作控制独占？输入 READY：')
            if confirmation.strip().upper() != 'READY':
                raise RuntimeError('未确认准备 BodyHub 会话')
            if self.state() != (0, 'preReady', 0, 0):
                raise RuntimeError('现场确认期间 BodyHub 状态已变化')
            self.rosservice('call', PREFIX + 'StateJump', '2', 'setStatus')
            self.wait_for(2, IDLE_STATES)
            self.acquired = True
            print('BodyHub 已申请 ID 2，关节与姿态队列均为空', flush=True)
            return self
        except BaseException:
            self.lock.close()
            raise

    def __exit__(self, exc_type, _exc, _traceback):
        try:
            if not self.acquired:
                return
            if exc_type is not None or not self.safe_to_release():
                print('BodyHub 终态需现场确认，保留控制会话', file=sys.stderr, flush=True)
                return
            current = self.state()
            if current[0] != 2 or current[1] not in IDLE_STATES or current[2:] != (0, 0):
                raise RuntimeError('BodyHub 控制权或队列已变化，保留现状供现场交接')
            self.rosservice('call', PREFIX + 'StateJump', '2', 'reset')
            self.wait_for(0, {'preReady'})
            print('BodyHub 已交还，本次会话结束', flush=True)
        finally:
            self.lock.close()
