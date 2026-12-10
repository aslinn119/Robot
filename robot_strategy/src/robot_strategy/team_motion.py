"""团队动作命令到现有头部脚本的适配。"""
import json
import subprocess
import sys
import time

from .team_agent import MotionUncertain, RefereeError, failure, log, result


# 协议动作名与本地脚本名分开，回执始终使用协议动作名。
ACTION_SPECS = {'nod': ('nod', 'spoken_answer'), 'shake': ('shake', 'spoken_answer'),
                'look_at_cards': ('look_at_cards', 'observe'),
                'reset_pose': ('center', 'recovery'), 'celebrate': ('celebrate', 'result'),
                'bow': ('lose', 'result'), 'think': ('think', 'thinking'),
                'look_at_person': ('look_at_person', 'thinking'),
                'search_card': ('search_card', 'card_search')}

# 视觉注视类动作：成功回执必须带 settled=true，失败 error 带 settled（C 的 VISUAL_ATTENTION §4）。
GAZE_ACTIONS = ('look_at_person', 'search_card')


class MotionHandler:
    def __init__(self, client, mode, script, *, lively=False, card_target=None, result_style='head'):
        self.client = client
        self.mode = mode
        self.script = script
        self.lively = lively
        self.card_target = card_target
        self.result_style = result_style

    def __call__(self, command, path, started_at):
        payload = command['payload']
        action = payload.get('action')
        reason = payload.get('reason')
        spec = ACTION_SPECS.get(action) if isinstance(action, str) else None
        if spec is None or reason != spec[1]:
            return failure('ACTION_UNSUPPORTED', '动作或用途超出当前 D 接口')
        if action == 'look_at_cards' and self.mode == 'robot' and self.card_target is None:
            return failure('ACTION_UNSUPPORTED', '实机看牌需要现场标定牌区角度')
        if action == 'bow' and self.mode == 'robot' and self.result_style != 'full-body':
            return failure('ACTION_UNSUPPORTED', '未启用全身局末动作')
        if action == 'think' and self.mode == 'robot' and self.result_style != 'full-body':
            return failure('ACTION_UNSUPPORTED', '未启用全身思考动作')
        public = self.client.request('/state/public')['state']
        state = self.client.request(path)
        if (public is None or public['game_id'] != command['game_id']
                or public['input_epoch'] != command['input_epoch']
                or (public['paused'] and action != 'reset_pose')
                or (public['phase'] == 'finished' and reason not in ('result', 'recovery'))
                or (reason == 'result' and not matches_result(public, action))
                or (action in ('think', 'look_at_person') and (public['mode'], public['phase']) != ('player_hides', 'waiting_answer'))
                or (action in ('look_at_cards', 'search_card') and not permits_card_view(public))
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
        deadline = time.monotonic() + remaining
        if action == 'think':
            outcome = self.run_action(self.script.with_name('game_gesture.py'), name,
                                      ['--managed'], path, deadline)
            if outcome['status'] == 'success':
                if time.monotonic() >= deadline:
                    raise MotionUncertain('ACTION_TIMEOUT: think pose not restored')
                outcome = self.run_head('center', path, deadline)
                if outcome['status'] != 'success':
                    raise MotionUncertain('ACTION_FAILED: think pose not restored')
        elif action in GAZE_ACTIONS:
            outcome = self.run_action(self.script.with_name('gaze_action.py'), name,
                                      ['--max-seconds', str(remaining)], path, deadline)
        elif reason == 'result' and self.result_style == 'full-body':
            gesture = 'win_fast' if action == 'celebrate' else name
            outcome = self.run_action(self.script.with_name('game_gesture.py'), gesture,
                                      ['--managed'], path, deadline)
        else:
            outcome = self.run_head(name, path, deadline)
        if outcome['status'] == 'success':
            value = dict(action=action, executed=True)
            if action in GAZE_ACTIONS:
                value['settled'] = True
            return result(value)
        return outcome

    def run_head(self, action, path, deadline):
        options = []
        if self.lively and action in ('nod', 'shake'):
            options.append('--lively')
        if action == 'look_at_cards':
            options.extend(('--card-target', *map(str, self.card_target)))
        return self.run_action(self.script, action, options, path, deadline)

    def run_action(self, script, action, options, path, deadline):
        try:
            process = subprocess.Popen(
                [sys.executable, '-X', 'utf8', '-u', str(script), action, *options, '--run'],
                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, start_new_session=True,
            )
        except OSError:
            return failure('ACTION_FAILED', '无法启动动作脚本')

        log('D robot motion: ' + action)
        cancellation_seen = False
        with process:
            while True:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    process.kill()
                    output, _ = process.communicate()
                    records = self.read_feedback(output)
                    # 两个受管脚本都在可能下发动作之前同步输出 started。
                    if not any(row.get('status') == 'started' for row in records):
                        return failure('ACTION_TIMEOUT', '启动检查超时，尚未下发动作')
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
            value = dict(action=action, executed=True)
            if action in GAZE_ACTIONS:
                value['settled'] = last.get('settled', True)
            return result(value)
        if last.get('status') == 'failed' and not any(row.get('status') == 'started' for row in records):
            return failure('ACTION_FAILED', '动作开始前检查未通过，详见 D 终端反馈')
        if action in GAZE_ACTIONS and last.get('status') == 'failed':
            # 视觉动作失败：回执带 code/settled（NO_FACE / NO_TARGET / CAPABILITY_UNAVAILABLE / EXECUTOR_STATE_UNKNOWN）
            return failure(last.get('code') or 'ACTION_FAILED', last.get('message') or '视觉动作失败',
                           settled=last.get('settled', False))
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
            log('D action: ' + line)
            if line.startswith('{'):
                try:
                    record = json.loads(line)
                    if isinstance(record, dict):
                        records.append(record)
                except ValueError:
                    pass
        return records


def permits_card_view(public):
    return ((public['mode'], public['phase']) == ('robot_hides', 'registration_capture')
            or ((public['mode'], public['phase']) == ('player_hides', 'reveal_capture')
                and public['final_submission'] is not None))


def matches_result(public, action):
    outcome = (public.get('result') or {}).get('outcome')
    if public['phase'] != 'finished' or outcome not in ('guesser_win', 'hider_win'):
        return False
    robot_won = outcome == ('guesser_win' if public['mode'] == 'player_hides' else 'hider_win')
    return action == ('celebrate' if robot_won else 'bow')
