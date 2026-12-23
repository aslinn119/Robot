"""C-owned browser driver for the existing D V2 session implementation.

No hardware calls, tokens, raw speech, or private card values cross this bridge.
Blocking dialogue/review work runs outside the HTTP/coordinator locks.
"""
import copy
import json
import sys
import threading
import time
from pathlib import Path
from uuid import uuid4

from .reports import build_report
from .transport import ProtocolError


class LocalClient:
    """Same contract as D's RefereeClient, through C's checked public methods."""
    READY_WAIT = 5.0

    def __init__(self, coordinator, stopped, update=None):
        self.update = update
        self.c = coordinator
        self.stopped = stopped
        self.server_instance = coordinator.instance
        self.instance_id = uuid4().hex

    def _create_when_ready(self, payload, key):
        # Retry only a definite readiness refusal, never an ambiguous result.
        deadline = time.monotonic() + self.READY_WAIT
        while True:
            if self.stopped.is_set():
                raise ProtocolError(409, 'SESSION_STOPPED')
            with self.c.lock:
                try:
                    return self.c.create_game('C', payload, key)[0]
                except ProtocolError as exc:
                    if exc.code != 'MODULE_NOT_READY':
                        raise
                    roles = 'ABD' if payload.get('runtime_mode') == 'robot' else 'D'
                    waiting = [r for r in roles if self.c.modules.get(r, {}).get('status') != 'ready'
                               or self.c.modules.get(r, {}).get('active_command_ids')]
                    if any(t.get('executor_state') == 'unknown' for t in self.c.tasks.values()):
                        raise
                    if any(self.c.modules.get(r, {}).get('status') not in ('ready', 'busy') for r in waiting):
                        raise
            # Release coordinator lock so heartbeat updates can arrive.
            if self.update:
                self.update(phase='starting', waiting_modules=waiting, game_id=None,
                            rules=copy.deepcopy(payload['rules']), review=None, recap_status=None)
            left = deadline - time.monotonic()
            if left <= 0:
                raise ProtocolError(503, 'MODULE_NOT_READY')
            if self.stopped.wait(min(.25, left)):
                raise ProtocolError(409, 'SESSION_STOPPED')
            if time.monotonic() >= deadline:
                raise ProtocolError(503, 'MODULE_NOT_READY')

    def request(self, path, payload=None, *, headers=None, **unused):
        from robot_strategy.team_agent import RefereeError
        if self.stopped.is_set():
            raise RefereeError('SESSION_STOPPED')
        try:
            if path == '/health':
                return self.c.health()
            if path == '/games' and payload is not None:
                return self._create_when_ready(payload, (headers or {}).get('Idempotency-Key', ''))
            if path == '/events' and payload is not None:
                return self.c.event('C', payload, self.instance_id)[0]
            if path.startswith('/commands/'):
                return self.c.lookup('C', path.split('/')[2])
            parts = path.split('/')
            if len(parts) == 4 and parts[1] == 'games':
                state = self.c.game_public(parts[2])
                if parts[3] == 'public':
                    return {'state': state}
                if parts[3] == 'export?format=json':
                    return build_report(state)
            raise ProtocolError(404, 'NOT_FOUND')
        except ProtocolError as error:
            raise RefereeError(error.code) from None


class ConsoleSession:
    def __init__(self, coordinator):
        self.c = coordinator
        self.lock = threading.RLock()
        self.enabled = bool(getattr(coordinator, 'enable_v2_session', False))
        self.revision = 0
        self.phase = 'idle'
        self.error = None
        self.review = None
        self.operator = None
        self.config = None
        self.game_id = None
        self.rules = None
        self.recap_status = None
        self.thread = None
        self.waiting_modules = []
        self.requests = {}
        self.closed = threading.Event()

    def status(self, role):
        if role != 'C':
            raise ProtocolError(403, 'FORBIDDEN')
        with self.lock:
            review = self.review
            recommendation = review.recommendation if review else None
            return dict(waiting_modules=list(self.waiting_modules), enabled=self.enabled, revision=self.revision, phase=self.phase,
                        recoverable=bool(self.operator and self.operator.round and self.operator.round.get('game_id')),
                        game_id=self.game_id, rules=copy.deepcopy(self.rules), error=self.error,
                        recap_status=self.recap_status,
                        next_status=review.next_status if review else None,
                        runtime_mode=(self.config or {}).get('runtime_mode'),
                        review=None if review is None else dict(
                            game_id=review.game_id, summary=review.summary,
                            observations=list(review.observations),
                            memory_observations=list(review.memory_observations),
                            recommendation=None if not recommendation else dict(
                                text=recommendation['text'], changed=recommendation['changed'],
                                rules=recommendation['rules'].document())))

    def submit(self, role, body):
        if role != 'C':
            raise ProtocolError(403, 'FORBIDDEN')
        if not self.enabled:
            raise ProtocolError(503, 'V2_SESSION_DISABLED')
        if (not isinstance(body, dict) or set(body) != {'request_id', 'server_instance_id', 'revision', 'action', 'options'}
                or not isinstance(body['request_id'], str) or len(body['request_id']) != 32
                or any(c not in '0123456789abcdef' for c in body['request_id'])
                or type(body['revision']) is not int or not isinstance(body['options'], dict)):
            raise ProtocolError(400, 'BAD_REQUEST')
        if self.closed.is_set() or body['server_instance_id'] != self.c.instance:
            raise ProtocolError(409, 'SERVER_RESTARTED')
        fingerprint = json.dumps(body, sort_keys=True, allow_nan=False)
        with self.lock:
            if body['request_id'] in self.requests:
                previous, response = self.requests[body['request_id']]
                if previous != fingerprint:
                    raise ProtocolError(409, 'REQUEST_CONFLICT')
                return copy.deepcopy(response), True
            if body['revision'] != self.revision:
                raise ProtocolError(409, 'STALE_INPUT')
            if self.thread and self.thread.is_alive():
                raise ProtocolError(409, 'V2_SESSION_BUSY')
            action, options = body['action'], body['options']
            if action not in ('start', 'next_keep', 'next_accept', 'new_player', 'recover'):
                raise ProtocolError(400, 'BAD_REQUEST')
            if action == 'start':
                if set(options) != {'mode', 'runtime_mode', 'rule_source', 'max_questions', 'max_lies', 'voice_next'}:
                    raise ProtocolError(400, 'BAD_REQUEST')
                if (options['mode'] not in ('player_hides', 'robot_hides')
                        or options['runtime_mode'] not in ('mock', 'robot')
                        or options['rule_source'] not in ('manual', 'voice')
                        or type(options['voice_next']) is not bool
                        or type(options['max_questions']) is not int
                        or type(options['max_lies']) is not int
                        or not 0 <= options['max_lies'] <= options['max_questions'] <= 32):
                    raise ProtocolError(400, 'INVALID_RULES')
            elif options:
                raise ProtocolError(400, 'BAD_REQUEST')
            if action.startswith('next_') and (self.phase != 'awaiting_next' or not self.review):
                raise ProtocolError(409, 'STALE_INPUT')
            if action == 'recover' and (not self.operator or not self.operator.round):
                raise ProtocolError(409, 'STALE_INPUT')
            current = self.c.public()
            if current and current['phase'] != 'finished':
                raise ProtocolError(409, 'GAME_ACTIVE')
            if action.startswith('next_') and (not current or current['game_id'] != self.review.game_id):
                raise ProtocolError(409, 'STALE_INPUT')
            self.waiting_modules = []
            if action == 'start':
                self.game_id = self.rules = self.review = self.recap_status = None
            self.phase = 'starting'
            self.error = None
            self.revision += 1
            response = dict(accepted=True, request_id=body['request_id'], revision=self.revision)
            self.requests[body['request_id']] = (fingerprint, response)
            # Never evict request IDs: a delayed retry must not start another game.
            self.thread = threading.Thread(target=self._run, args=(action, copy.deepcopy(options)), daemon=True)
            self.thread.start()
            return copy.deepcopy(response), False

    def _update(self, **fields):
        with self.lock:
            for key, value in fields.items():
                setattr(self, key, value)
            self.revision += 1

    def _get_operator(self, mode):
        from robot_strategy.v2_session.operator import SessionOperator
        if self.operator and self.operator.runtime_mode == mode:
            return self.operator
        if self.operator and self.operator.round:
            raise ValueError('UNFINISHED_SESSION')
        operator = SessionOperator(LocalClient(self.c, self.closed, self._update), self.c.directory / 'console_v2_session',
                                   runtime_mode=mode, log=lambda _: None)
        self.operator = operator
        return operator

    def _run(self, action, options):
        try:
            # Load exactly the D implementation alongside this deployment, not another checkout.
            source = str(Path(__file__).resolve().parents[4] / 'robot_strategy' / 'src')
            if source not in sys.path:
                sys.path.insert(0, source)
            from robot_strategy.configured_rules import COMPARISONS, Rules
            from robot_strategy.v2_session.rules_dialog import RuleDialog
            if action == 'new_player':
                if self.operator:
                    self.operator.change_player()
                self._update(phase='idle', review=None, game_id=None, rules=None, recap_status=None)
                return
            if action == 'recover':
                operator = self.operator
                self.config = self.config or dict(runtime_mode=operator.runtime_mode, voice_next=False)
                if operator.round.get('game_id') is None:
                    # Never replay an uncertain create across a C restart.
                    raise ValueError('UNCERTAIN_START')
            elif action == 'start':
                operator = self._get_operator(options['runtime_mode'])
                if operator.round:
                    raise ValueError('UNFINISHED_SESSION')
                self.config = options
                if options['rule_source'] == 'voice':
                    self._update(phase='negotiating', review=None, recap_status=None)
                    rules = RuleDialog(operator.client).negotiate(options['mode'])
                    if rules is None:
                        self._update(phase='idle', rules=None)
                        return
                else:
                    rules = Rules(options['mode'], options['max_questions'], options['max_lies'], COMPARISONS)
                operator.start(rules)
            else:
                operator = self.operator
                rules = operator.next_rules(self.review, accept=action == 'next_accept')
                operator.start(rules)
            while not self.closed.is_set():
                self._update(phase='playing', waiting_modules=[], game_id=operator.round['game_id'],
                             rules=copy.deepcopy(operator.round['rules']), review=None, recap_status=None)
                while not self.closed.wait(.25):
                    if operator.state()['phase'] == 'finished':
                        break
                if self.closed.is_set():
                    return
                self._update(phase='reviewing')
                review = operator.collect(details=True)
                self._update(review=review)
                voice_next = self.config.get('voice_next', False) and bool(review.recommendation)
                if not voice_next:
                    review.next_status = 'manual' if review.recommendation else 'no_recommendation'
                spoken = operator.speak(review, voice_next=voice_next)
                self._update(recap_status=spoken)
                if voice_next and spoken == 'succeeded':
                    self._update(phase='confirming_next')
                    accepted = operator.voice_decision(review)
                    if accepted is True:
                        operator.start(operator.next_rules(review, accept=True))
                        continue
                self._update(phase='awaiting_next')
                return
        except Exception as error:
            # Do not expose exception text: it can contain private files or raw utterances.
            code = getattr(error, 'code', None)
            if not code:
                code = str(error) if str(error) in ('UNFINISHED_SESSION', 'UNCERTAIN_START') else 'V2_SESSION_ERROR'
            self._update(phase='error', error=code)

    def close(self):
        self.closed.set()
