"""独立私密终端：单键确认，不改变 registration.confirm 返回格式。"""
from contextlib import contextmanager
import math
import os
import select
import sys
import time


@contextmanager
def single_key_input():
    if os.name == 'nt':
        import msvcrt
        while msvcrt.kbhit():
            msvcrt.getwch()

        def read_key(wait):
            if msvcrt.kbhit():
                key = msvcrt.getwch()
                if key in ('\x00', '\xe0'):
                    msvcrt.getwch()
                    return ''
                return key
            time.sleep(min(wait, 0.05))
            return ''
        yield read_key
    else:
        import termios
        fd = sys.stdin.fileno()
        previous = termios.tcgetattr(fd)
        attributes = termios.tcgetattr(fd)
        attributes[3] &= ~(termios.ICANON | termios.ECHO)
        attributes[6][termios.VMIN] = 1
        attributes[6][termios.VTIME] = 0
        try:
            # 清掉上一任务残留的按键，避免误确认新候选。
            termios.tcsetattr(fd, termios.TCSAFLUSH, attributes)

            def read_key(wait):
                ready, _, _ = select.select([fd], [], [], wait)
                if not ready:
                    return ''
                data = os.read(fd, 1)
                if not data:
                    raise EOFError('私密终端已关闭')
                return data.decode('ascii', errors='ignore')
            yield read_key
        finally:
            termios.tcsetattr(fd, termios.TCSAFLUSH, previous)


def private_confirm(candidate, timeout=30.0, cancel_event=None):
    value = candidate['value']
    if type(value) is not int or not 1 <= value <= 10:
        raise ValueError('无效的候选牌值')
    if not sys.stdin.isatty():
        raise RuntimeError('需要独立交互终端')
    if timeout <= 0:
        raise TimeoutError('私密确认超时')
    deadline = time.monotonic() + timeout
    last_second = None
    try:
        with single_key_input() as read_key:
            print('\n========== 私密登记确认 ==========')
            print('请仅由藏牌玩家查看此窗口，勿投屏。')
            print('识别到的数字：', value)
            print('按 Y 确认 / 按 N 重新识别，无需回车。')
            print('误识别请按 N，不要直接修改数字。')
            while True:
                if cancel_event is not None and cancel_event.is_set():
                    raise InterruptedError('任务已取消')
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise TimeoutError('私密确认超时')
                second = math.ceil(remaining)
                if second != last_second:
                    print('\r等待选择：Y / N　剩余 %2d 秒   ' % second, end='', flush=True)
                    last_second = second
                key = read_key(min(remaining, 0.1)).lower()
                if key in ('\x03', '\x04'):
                    raise InterruptedError('任务已取消')
                if key not in ('y', 'n'):
                    continue
                # 等待输入期间取消/到期的候选不能再被确认。
                if cancel_event is not None and cancel_event.is_set():
                    raise InterruptedError('任务已取消')
                if time.monotonic() >= deadline:
                    raise TimeoutError('私密确认超时')
                return dict(candidate_id=candidate['candidate_id'],
                            candidate_version=candidate['candidate_version'],
                            confirmed=key == 'y')
    finally:
        print('\033[2J\033[3J\033[H', end='', flush=True)


if __name__ == '__main__':
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument('--demo', action='store_true', required=True)
    parser.parse_args()
    try:
        result = private_confirm(dict(candidate_id='demo', candidate_version=1,
                                      value=7, evidence_id='demo'), timeout=20)
        print('演示选择：' + ('确认' if result['confirmed'] else '重新识别') + '；未发送裁判。')
    except (TimeoutError, InterruptedError, KeyboardInterrupt) as exc:
        print('演示结束：', str(exc) or '已取消')
