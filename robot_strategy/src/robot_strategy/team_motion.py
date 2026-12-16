"""团队动作命令到现有头部脚本的适配。"""
import json
import os
import signal
import subprocess
import sys
import time

from .gaze_runner import ACTION_BUDGET, RETURN_RESERVE, DEFAULT_BACKEND
from .team_agent import MotionUncertain, RefereeError, failure, log, result


# 协议动作名与本地脚本名分开，回执始终使用协议动作名。
ACTION_SPECS = {'search_card': ('search_card', 'card_search'),
                'nod': ('nod', 'spoken_answer'), 'shake': ('shake', 'spoken_answer'),
                'look_at_cards': ('look_at_cards', 'observe'),
                'reset_pose': ('center', 'recovery'), 'celebrate': ('celebrate', 'result'),
                'bow': ('lose', 'result'), 'think': ('think', 'thinking'),
                'look_at_person': ('look_at_person', 'thinking')}

def opening_trace(stage, **fields):
    if os.getenv('ROBAN_F02_TRACE') == '1':
        try:
            log('F02 ' + json.dumps(dict(ms=time.time_ns() // 1000000, stage=stage, **fields)))
        except OSError:
            pass


def gaze_unknown(message):
    return failure('EXECUTOR_STATE_UNKNOWN', message, settled=False)


class MotionHandler:
    def __init__(self, client, mode, script, *, lively=False, card_target=None,
                 result_style='head', person_gaze=False, stop=None, gaze_backend=DEFAULT_BACKEND, card_alignment=False,
                 nod_amplitude=None, shake_amplitude=None, answer_segment_seconds=None):
        self.client = client
        self.mode = mode
        self.script = script
        self.lively = lively
        self.card_target = card_target
        self.result_style = result_style
        self.person_gaze = person_gaze
        self.card_alignment = card_alignment
        self.gaze_backend = gaze_backend
        self.stop = stop
        self.nod_amplitude = nod_amplitude
        self.shake_amplitude = shake_amplitude
        self.answer_segment_seconds = answer_segment_seconds

    def __call__(self, command, path, started_at):
        payload = command['payload']
        action = payload.get('action')
        reason = payload.get('reason')
        gaze = action == 'look_at_person'
        spec = ACTION_SPECS.get(action) if isinstance(action, str) else None
        if spec is None or reason != spec[1]:
            return failure('ACTION_UNSUPPORTED', '动作或用途超出当前 D 接口')
        if action == 'search_card' and (self.mode != 'robot' or not self.card_alignment):
            return gaze_unknown('未开启揭牌对准')
        if gaze and (self.mode != 'robot' or not self.person_gaze):
            return gaze_unknown('当前 D 实例未开放人脸注视')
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
                or (action == 'look_at_cards' and not permits_card_view(public))
                or state['cancel_requested'] or state['status'] != 'running'):
            if gaze or action == 'search_card':
                return gaze_unknown('视觉动作启动前任务已失效，未核验 BodyHub 停姿')
            return failure('CANCELLED', '本局或本轮动作已失效', 'cancelled')
        if public['runtime_mode'] != self.mode:
            if gaze or action == 'search_card':
                return gaze_unknown('视觉动作运行模式不一致，未核验 BodyHub 停姿')
            return failure('ACTION_FAILED', 'D 的运行模式与本局不一致')
        remaining = min(command['timeout_ms'] / 1000 - (time.monotonic() - started_at),
                        state['remaining_ms'] / 1000)
        if remaining <= 0:
            if gaze or action == 'search_card':
                return gaze_unknown('视觉动作启动前已超时，未核验 BodyHub 停姿')
            return failure('ACTION_TIMEOUT', '发送关节指令前已超时')
        if self.mode == 'mock':
            log('D mock motion: ' + action)
            return result(dict(action=action, executed=True))
        name = spec[0]
        log('D motion dispatch: {} sync_group={} elapsed_ms={}'.format(
            command['command_id'], payload.get('sync_group_id'),
            round(1000 * (time.monotonic() - started_at)),
        ))
        if action in ('think','look_at_person'):
            opening_trace('D_dispatch', command=command['command_id'], group=payload.get('sync_group_id'), action=action)
        deadline = time.monotonic() + remaining
        if action == 'search_card':
            from .card_alignment import run_reveal
            return run_reveal(self, command, path, public, deadline)
        if action == 'think' and self.person_gaze and 'opening_speech' in state:
            from .opening_gaze import run_opening
            return run_opening(self, path, deadline, payload['sync_group_id'])
        if action == 'think':
            outcome = self.run_action(self.script.with_name('game_gesture.py'), name,
                                      ['--managed'], path, deadline)
            if outcome['status'] == 'success':
                if time.monotonic() >= deadline:
                    raise MotionUncertain('ACTION_TIMEOUT: think pose not restored')
                outcome = self.run_head('center', path, deadline)
                if outcome['status'] != 'success':
                    raise MotionUncertain('ACTION_FAILED: think pose not restored')
        elif gaze:
            return self.run_gaze(path, deadline)
        elif reason == 'result' and self.result_style == 'full-body':
            gesture = 'win_fast' if action == 'celebrate' else name
            outcome = self.run_action(self.script.with_name('game_gesture.py'), gesture,
                                      ['--managed'], path, deadline)
        else:
            outcome = self.run_head(name, path, deadline)
        if outcome['status'] == 'success':
            return result(dict(action=action, executed=True))
        return outcome

    def run_head(self, action, path, deadline):
        options = []
        if self.lively and action in ('nod', 'shake'):
            options.append('--lively')
        amplitude = {'nod': self.nod_amplitude, 'shake': self.shake_amplitude}.get(action)
        if amplitude is not None:
            options.extend(('--amplitude', str(amplitude)))
        if action in ('nod', 'shake') and self.answer_segment_seconds is not None:
            options.extend(('--seconds', str(self.answer_segment_seconds)))
        if action == 'look_at_cards':
            options.extend(('--card-target', *map(str, self.card_target)))
        return self.run_action(self.script, action, options, path, deadline)

    @staticmethod
    def launch(script, action, options):
        return subprocess.Popen(
            [sys.executable, '-X', 'utf8', '-u', str(script), action, *options, '--run'],
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, start_new_session=True,
        )

    def run_gaze(self, path, deadline):
        action = 'look_at_person'
        budget = min(ACTION_BUDGET, deadline - time.monotonic() - 0.9)
        if budget <= RETURN_RESERVE or (self.stop is not None and self.stop.is_set()):
            return gaze_unknown('注视未启动，没有足够时间核验安全停姿')
        try:
            process = self.launch(self.script.with_name('gaze_action.py'), action,
                                  ['--max-seconds', str(budget), '--gaze-backend', self.gaze_backend])
        except OSError:
            return gaze_unknown('无法启动注视脚本，未核验 BodyHub 停姿')

        cancellation_seen = False
        with process:
            while True:
                remaining = deadline - time.monotonic() - 0.45
                if remaining <= 0:
                    process.kill()
                    output, _ = process.communicate()
                    self.read_feedback(output)
                    return gaze_unknown('注视执行到期，未收到有效的停姿回执')
                try:
                    output, _ = process.communicate(timeout=min(0.2, remaining))
                    break
                except subprocess.TimeoutExpired:
                    if not cancellation_seen:
                        cancellation_seen = ((self.stop is not None and self.stop.is_set())
                                             or self.check_cancellation(path, deadline, gaze=True))
                        if cancellation_seen:
                            # Noetic 上 SIGTERM 只置子进程停止标志，由子进程回正并验证。
                            try:
                                process.send_signal(signal.SIGTERM)
                            except ProcessLookupError:
                                pass

        records = self.read_feedback(output)
        last = records[-1] if records else {}
        if last.get('action') != action or last.get('settled') is not True:
            return gaze_unknown('注视子进程未确认安全停姿：' + str(last.get('message') or '无有效回执'))
        status, code = last.get('status'), last.get('code')
        if process.returncode == 0 and status == 'controller_completed':
            if not cancellation_seen:
                return result(dict(action=action, executed=True, settled=True))
            return failure('CANCELLED', '已确认安全停姿', 'cancelled', settled=True)
        if process.returncode == 1 and status == 'failed' and code in (
                'CANCELLED', 'NO_FACE', 'CAPABILITY_UNAVAILABLE'):
            if cancellation_seen or code == 'CANCELLED':
                return failure('CANCELLED', '已确认安全停姿', 'cancelled', settled=True)
            return failure(code, last.get('message') or '注视失败', settled=True)
        return gaze_unknown('注视退出码和停姿回执不一致')

    def run_action(self, script, action, options, path, deadline):
        try:
            process = self.launch(script, action, options)
        except OSError:
            return failure('ACTION_FAILED', '无法启动动作脚本')

        if action in ('think','center'):
            opening_trace('D_spawned', action=action, command=path.rsplit('/',1)[-1])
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
        if action in ('think','center'):
            opening_trace('D_exit', action=action, command=path.rsplit('/',1)[-1], cancel_seen=cancellation_seen)
        if process.returncode == 0 and last.get('status') == 'controller_completed' and last.get('action') == action:
            return result(dict(action=action, executed=True))
        if last.get('status') == 'failed' and not any(row.get('status') == 'started' for row in records):
            return failure('ACTION_FAILED', '动作开始前检查未通过，详见 D 终端反馈')
        raise MotionUncertain('ACTION_FAILED: controller completion unavailable')

    def check_cancellation(self, path, deadline, *, gaze=False):
        remaining = deadline - time.monotonic()
        if remaining > 0:
            try:
                state = self.client.request(path, attempts=1, timeout=min(0.35, remaining))
                if (state['cancel_requested'] or state['status'] == 'expired'
                        or (gaze and state['status'] != 'running')):
                    opening_trace('D_cancel_check', command=path.rsplit('/',1)[-1],
                                  cancel=state.get('cancel_requested'), status=state.get('status'))
                    log('D motion cancellation requested; waiting for controller completion')
                    return True
            except RefereeError:
                # 注视依赖当前会话，无法确认仍有效时停止视觉修正。
                return gaze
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
