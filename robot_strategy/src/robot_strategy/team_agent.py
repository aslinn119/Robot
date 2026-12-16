"""D 的两个执行通道共用同一个 v1.0 客户端和心跳。"""
import json
import threading
import time
import uuid
from functools import partial
from http.client import HTTPException
from urllib.error import HTTPError, URLError
from urllib.request import ProxyHandler, Request, build_opener

from .configured_rules import Rules
from .configured_strategy import CAPABILITY, SESSION_CAPABILITY, decide_for_c
from .lie_strategy import VALID, current_strategy, effective_strategy
from .strategy import opening_questions
from .team_strategy import decide, replay_profile


COMMAND_TYPES = {'strategy': 'strategy.decide', 'motion': 'motion.execute'}
TERMINAL = {'succeeded', 'failed', 'cancelled', 'expired'}
STALE_COMMAND = {'COMMAND_NOT_RUNNABLE', 'COMMAND_CANCELLED', 'COMMAND_EXPIRED', 'NOT_FOUND', 'STALE_INPUT'}


def log(message):
    print(message, flush=True)


def result(value):
    return dict(status='success', result=value, error=None)


def failure(code, message, status='failed', *, settled=None):
    error = dict(code=code, message=message)
    if settled is not None:
        error['settled'] = settled
    return dict(status=status, result=None, error=error)


class RefereeError(RuntimeError):
    def __init__(self, code):
        super().__init__(code)
        self.code = code


class RefereeClient:
    def __init__(self, server, token):
        if not token or any(not 33 <= ord(char) <= 126 for char in token):
            raise ValueError('ROBAN_TOKEN_D 必须是 C 分配的可打印 ASCII 令牌，不能包含空白')
        self.base_url = server.rstrip('/') + '/api/v1'
        self.instance_id = uuid.uuid4().hex
        self.server_instance = None
        self.headers = {'Authorization': 'Bearer ' + token,
                        'Content-Type': 'application/json; charset=utf-8',
                        'X-Roban-Instance': self.instance_id}
        self.opener = build_opener(ProxyHandler({}))

    def check(self, lanes):
        health = self.request('/health')
        if health.get('protocol_version') != '1.0':
            raise RefereeError('PROTOCOL_MISMATCH')
        for lane in lanes:
            self.next_command(lane, wait_ms=0)
        return health

    def next_command(self, lane, *, wait_ms=500):
        return self.request('/modules/D/commands/next?lane={}&wait_ms={}'.format(lane, wait_ms))['command']

    def request(self, path, payload=None, *, attempts=3, timeout=2, headers=None, raw_json=False):
        body = None if payload is None else json.dumps(payload, ensure_ascii=False).encode('utf-8')
        request = Request(self.base_url + path, data=body, headers={**self.headers, **(headers or {})})
        for attempt in range(attempts):
            delay = (0.3, 0.9)[min(attempt, 1)]
            try:
                with self.opener.open(request, timeout=timeout) as response:
                    reply = json.load(response)
                if raw_json:
                    return reply
                data = reply.get('data') if isinstance(reply, dict) else None
                if not isinstance(data, dict) or not reply.get('server_instance_id'):
                    raise ValueError('incomplete response')
                if self.server_instance is None:
                    self.server_instance = reply['server_instance_id']
                elif self.server_instance != reply['server_instance_id']:
                    raise RefereeError('SERVER_RESTARTED')
                if reply.get('ok') is not True:
                    raise RefereeError(reply.get('code', 'BAD_RESPONSE'))
                return data
            except HTTPError as exc:
                with exc:
                    try:
                        code = json.load(exc).get('code', 'HTTP_' + str(exc.code))
                    except (ValueError, AttributeError):
                        code = 'HTTP_' + str(exc.code)
                if exc.code not in (429, 502, 503) or attempt + 1 == attempts:
                    raise RefereeError(code) from exc
                if exc.code == 429:
                    retry_after = exc.headers.get('Retry-After', '')
                    delay = int(retry_after) if retry_after.isdecimal() else 1
            except (URLError, OSError, ValueError, HTTPException) as exc:
                if attempt + 1 == attempts:
                    raise RefereeError('REFEREE_UNREACHABLE') from exc
            time.sleep(delay)

    def event(self, kind, payload, command=None):
        context = command or {}
        body = dict(protocol_version='1.0', request_id=uuid.uuid4().hex,
                    game_id=context.get('game_id'), input_epoch=context.get('input_epoch'),
                    source='D', command_id=context.get('command_id'),
                    event_type=kind, payload=payload)
        # request 的 HTTP 重试复用同一份事件信封和请求编号。
        return self.request('/events', body)


class StrategyHandler:
    def __init__(self, client, enable_configurable_rules=False, enable_v2_session=False):
        self.client = client
        self.enable_configurable_rules = enable_configurable_rules
        self.enable_v2_session = enable_v2_session
        self.game_id = None
        self.profile = None
        self.lie_policy = None

    def legacy_profile(self, game_id):
        finished = []
        summaries = self.client.request('/games?limit=20')['games']
        for row in reversed(summaries):
            if row['phase'] != 'finished' or row['game_id'] == game_id:
                continue
            game = self.client.request('/games/' + row['game_id'] + '/public')['state']
            if 'rules' in game or (game.get('result') or {}).get('outcome') not in ('guesser_win', 'hider_win'):
                continue
            if game['mode'] == 'player_hides' and game['history']:
                first = game['history'][0]
                if (first['comparison'], first['number']) not in opening_questions():
                    continue
            finished.append(game)
        return replay_profile(finished)

    def __call__(self, command):
        game_id = command['game_id']
        payload = command['payload']
        try:
            configured = 'rules' in payload or 'rule_hash' in payload
            if configured and not self.enable_configurable_rules:
                return failure('CAPABILITY_UNAVAILABLE', '当前 D 未启用可配置猜牌')
            enhanced = 'v2_lie_policy' in payload
            if enhanced and (not self.enable_v2_session or not configured or payload['v2_lie_policy'] not in VALID):
                return failure('CAPABILITY_UNAVAILABLE', '当前 D 无法执行会话选定的策略')
            if game_id != self.game_id:
                # 增强局只使用会话画像选择的策略，不混入服务上其他玩家的 V1 局。
                self.profile = ((), 'mixed') if enhanced else self.legacy_profile(game_id)
                self.lie_policy = None
                if configured and payload.get('mode') == 'robot_hides':
                    preferred = current_strategy(payload.get('v2_lie_policy', 'bounded_seeded'))
                    self.lie_policy = effective_strategy(preferred, Rules.from_document(payload['rules']))
                    if enhanced:
                        log('D session policy: game_id={} strategy={}'.format(game_id, self.lie_policy))
                self.game_id = game_id
            openings, style = self.profile
            legacy = partial(decide, previous_openings=openings, style=style)
            return result(decide_for_c(game_id, payload, legacy_decide=legacy, lie_policy=self.lie_policy))
        except (ValueError, KeyError, TypeError) as exc:
            code = 'NO_CONSISTENT_CANDIDATE' if str(exc) == 'NO_CONSISTENT_CANDIDATE' else 'STRATEGY_INVALID'
            return failure(code, '策略无法处理当前公开历史或任务参数')


class MotionUncertain(RuntimeError):
    """关节动作可能已开始，控制器终态未确认。"""


class DAgent:
    def __init__(self, client, mode, motion, *, enable_configurable_rules=False, enable_v2_session=False):
        self.client = client
        self.mode = mode
        self.motion = motion
        self.lanes = ('strategy',) if motion is None else tuple(COMMAND_TYPES)
        self.strategy = StrategyHandler(client, enable_configurable_rules, enable_v2_session)
        self.capabilities = [COMMAND_TYPES[lane] for lane in self.lanes]
        if self.mode == 'robot' and getattr(motion, 'person_gaze', False) is True:
            self.capabilities.append('motion.look_at_person')
        if self.mode == 'robot' and getattr(self.motion, 'card_alignment', False) is True:
            self.capabilities.append('motion.search_card')
        if enable_configurable_rules:
            self.capabilities.append(CAPABILITY)
        if enable_v2_session:
            self.capabilities.append(SESSION_CAPABILITY)
        self.stop = threading.Event()
        if getattr(motion, 'person_gaze', False) is True or getattr(motion, 'card_alignment', False) is True:
            motion.stop = self.stop
        self.lock = threading.Lock()
        self.active = set()
        self.unknown_motion = False
        self.failed = False

    def heartbeat(self):
        with self.lock:
            active = sorted(self.active)
            status = 'unknown' if self.unknown_motion else 'busy' if active else 'ready'
        self.client.event('module.heartbeat', dict(
            instance_id=self.client.instance_id, module_status=status, active_command_ids=active,
            capabilities=self.capabilities, runtime_mode=self.mode,
        ))

    def run(self):
        self.client.request('/health')
        self.heartbeat()
        workers = [threading.Thread(target=self.run_lane, args=(lane,)) for lane in self.lanes]
        for worker in workers:
            worker.start()
        log('D ready: mode={} instance={} lanes={}'.format(
            self.mode, self.client.instance_id, ','.join(self.lanes)))
        try:
            while not self.stop.wait(2):
                self.heartbeat()
        except KeyboardInterrupt:
            log('D stopping; wait for active tasks')
        except RefereeError as exc:
            self.failed = True
            log('D heartbeat: ' + str(exc))
        finally:
            self.stop.set()
            for worker in workers:
                worker.join()
        return int(self.failed)

    def run_lane(self, lane):
        # 只有收到结果回执才继续领取；回执丢失不会导致重复执行。
        completed = set()
        try:
            while not self.stop.is_set():
                command = self.client.next_command(lane)
                if command is not None and command['command_id'] not in completed and not self.stop.is_set():
                    if not self.run_task(lane, command):
                        return
                    completed.add(command['command_id'])
                self.stop.wait(0.25)
        except (RefereeError, KeyError, TypeError) as exc:
            self.failed = True
            log('D {} stopped: {}'.format(lane, exc))
            self.stop.set()

    def run_task(self, lane, command):
        cid = command['command_id']
        if (command['target'] != 'D' or command['command_type'] != COMMAND_TYPES[lane]
                or command['protocol_version'] != '1.0'):
            raise RefereeError('INVALID_COMMAND')
        path = '/commands/' + cid
        try:
            self.client.event('task.accepted', {}, command)
        except RefereeError as exc:
            if exc.code in STALE_COMMAND:
                return True
            raise
        with self.lock:
            self.active.add(cid)
        uncertain = False
        try:
            state = self.client.request(path)
            if state['status'] in TERMINAL and state['executor_state'] != 'unknown':
                return True
            if state['status'] != 'accepted' or state['cancel_requested'] or state['remaining_ms'] <= 0 or self.stop.is_set():
                outcome = failure('CANCELLED', '执行前任务已取消或过期', 'cancelled')
            else:
                started_at = time.monotonic()
                try:
                    self.client.event('task.started', {}, command)
                except RefereeError as exc:
                    if exc.code in STALE_COMMAND:
                        return True
                    raise
                if self.stop.is_set():
                    outcome = failure('CANCELLED', 'D 已停止领取任务', 'cancelled')
                elif lane == 'motion':
                    outcome = self.motion(command, path, started_at)
                else:
                    outcome = self.strategy(command)
            if (lane == 'motion' and command['payload'].get('action') in ('look_at_person','search_card')
                    and outcome['status'] == 'cancelled' and 'settled' not in outcome['error']):
                outcome = failure('EXECUTOR_STATE_UNKNOWN', '注视在启动前取消，未核验 BodyHub 停姿',
                                  settled=False)
            error = outcome['error'] or {}
            if lane == 'motion' and error.get('settled') is False:
                # 显式报告未知以暂停 C，同时本地停止领取 motion。
                uncertain = True
                with self.lock:
                    self.unknown_motion = True
            try:
                self.client.event('task.result', outcome, command)
            except RefereeError as exc:
                if exc.code not in STALE_COMMAND:
                    raise
                log('D {} {}: result discarded ({})'.format(lane, cid, exc.code))
                return not uncertain
            log('D {} {}: {}'.format(lane, cid, error.get('code', outcome['status'])))
            return not uncertain
        except MotionUncertain as exc:
            uncertain = True
            with self.lock:
                self.unknown_motion = True
            # C 把任何结果回执都记为 idle。未知状态留待 C 超时记账和人工核对。
            log('D motion {}: {}. Control state unknown; motion lane suspended.'.format(cid, exc))
            return False
        finally:
            if not uncertain:
                with self.lock:
                    self.active.discard(cid)
