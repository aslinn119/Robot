"""团队动作命令到现有头部脚本的适配。"""
import json
import subprocess
import sys
import time

from .team_agent import MotionUncertain, RefereeError, failure, log, result


# 协议动作名与本地脚本名分开，回执始终使用协议动作名。
ACTION_SPECS = {'nod': ('nod', 'spoken_answer'), 'shake': ('shake', 'spoken_answer'),
                'look_at_cards': ('look_at_cards', 'observe'),
                'reset_pose': ('center', 'recovery'), 'celebrate': ('celebrate', 'result')}


class MotionHandler:
    def __init__(self, client, mode, script, *, lively=False, card_target=None):
        self.client = client
        self.mode = mode
        self.script = script
        self.lively = lively
        self.card_target = card_target

    def __call__(self, command, path, started_at):
        payload = command['payload']
        action = payload.get('action')
        reason = payload.get('reason')
        spec = ACTION_SPECS.get(action) if isinstance(action, str) else None
        if spec is None or reason != spec[1]:
            return failure('ACTION_UNSUPPORTED', '动作或用途超出当前 D 接口')
        if action == 'look_at_cards' and self.mode == 'robot' and self.card_target is None:
            return failure('ACTION_UNSUPPORTED', '实机看牌需要现场标定牌区角度')
        public = self.client.request('/state/public')['state']
        state = self.client.request(path)
        if (public is None or public['game_id'] != command['game_id']
                or public['input_epoch'] != command['input_epoch']
                or (public['paused'] and action != 'reset_pose')
                or (public['phase'] == 'finished' and action not in ('celebrate', 'reset_pose'))
                or (action == 'celebrate' and public['phase'] != 'finished')
                or state['cancel_requested'] or state['status'] != 'running'):
            return failure('CANCELLED', '本局或本轮动作已失效', 'cancelled')
        if public['runtime_mode'] != self.mode:
            return failure('ACTION_FAILED', 'D 的运行模式与本局不一致')
        remaining = min(command['timeout_ms'] / 1000 - (time.monotonic() - started_at),
                        state['remaining_ms'] / 1000)
        if remaining <= 0:
            return failure('ACTION_TIMEOUT', '发送关节指令前已超时')
        if self.mode == 'mock':
            log('D mock motion: ' + action)
            return result(dict(action=action, executed=True))
        name = spec[0]
        log('D motion dispatch: {} sync_group={} elapsed_ms={}'.format(
            command['command_id'], payload.get('sync_group_id'),
            round(1000 * (time.monotonic() - started_at)),
        ))
        outcome = self.run_head(name, path, time.monotonic() + remaining)
        if outcome['status'] == 'success':
            return result(dict(action=action, executed=True))
        return outcome

    def run_head(self, action, path, deadline):
        options = []
        if self.lively and action in ('nod', 'shake'):
            options.append('--lively')
        if action == 'look_at_cards':
            options.extend(('--card-target', *map(str, self.card_target)))
        try:
            process = subprocess.Popen(
                [sys.executable, '-X', 'utf8', '-u', str(self.script), action, *options, '--run'],
                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, start_new_session=True,
            )
        except OSError:
            return failure('ACTION_FAILED', '无法启动头部动作脚本')

        log('D robot motion: ' + action)
        cancellation_seen = False
        with process:
            while True:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    process.kill()
                    output, _ = process.communicate()
                    self.read_feedback(output)
                    raise MotionUncertain('ACTION_TIMEOUT')
                try:
                    output, _ = process.communicate(timeout=min(0.4, remaining))
                    break
                except subprocess.TimeoutExpired:
                    if not cancellation_seen:
                        cancellation_seen = self.check_cancellation(path, deadline)

        records = self.read_feedback(output)
        last = records[-1] if records else {}
        if process.returncode == 0 and last.get('status') == 'controller_completed' and last.get('action') == action:
            return result(dict(action=action, executed=True))
        if last.get('status') == 'failed' and not any(row.get('status') == 'started' for row in records):
            return failure('ACTION_FAILED', '动作开始前头部检查未通过，详见 D 终端反馈')
        raise MotionUncertain('ACTION_FAILED: controller completion unavailable')

    def check_cancellation(self, path, deadline):
        remaining = deadline - time.monotonic()
        if remaining > 0:
            try:
                state = self.client.request(path, attempts=1, timeout=min(0.35, remaining))
                if state['cancel_requested'] or state['status'] == 'expired':
                    log('D motion cancellation requested; waiting for controller completion')
                    return True
            except RefereeError:
                # 在有界时限内收集当前动作结果，避免通信短暂掉线中途截断动作。
                pass
        return False

    @staticmethod
    def read_feedback(output):
        records = []
        for line in output.decode('utf-8', errors='replace').splitlines():
            log('D head: ' + line)
            if line.startswith('{'):
                try:
                    record = json.loads(line)
                    if isinstance(record, dict):
                        records.append(record)
                except ValueError:
                    pass
        return records
