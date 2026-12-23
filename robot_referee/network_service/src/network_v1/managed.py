"""Operator-controlled module recovery and opt-in, motion-free robot sessions."""
import copy
import json
from datetime import datetime
from .coordinator import uid
from .durable import DurableCoordinator
from .transport import ProtocolError, OWNERS
from . import visual_attention as attention
from . import motion_policy as motion_guard
from . import acceptance
from vendor_d.configured_strategy import CAPABILITY, SESSION_CAPABILITY
from .v2_session import enqueue_followup, session_overview
from .rule_dialog import EVENT as RULE_DIALOG_EVENT, active_rule_dialog, enqueue_rule_dialog


def uuid_valid(value):
    return isinstance(value, str) and len(value) == 32 and all(c in '0123456789abcdef' for c in value)


class ManagedCoordinator(DurableCoordinator):
    def __init__(self, tokens, directory, clock=None, enable_robot=False, listen_seconds=30,
                 *, enable_motion=False, thinking_action='think', enable_card_search=False,
                 enable_configurable_rules=False, enable_v2_session=False):
        if type(listen_seconds) is not int or not 5 <= listen_seconds <= 120:
            raise ValueError('listen_seconds must be an integer from 5 to 120')
        self.listen_window_ms = listen_seconds * 1000
        self.allow_robot = enable_robot
        self.enable_configurable_rules = enable_configurable_rules
        if enable_v2_session and not enable_configurable_rules:
            raise ValueError('V2 会话需要可配置规则')
        self.enable_v2_session = enable_v2_session
        if enable_motion and not enable_robot:
            raise ValueError('自动动作需要启用实机模式')
        self.motion_enabled = False  # 受管模式在播报入队时配对，旧触发分支保持关闭。
        self.auto_motion = enable_motion
        if thinking_action not in ('think','look_at_person','think_gaze'):
            raise ValueError('Unknown thinking action')
        if (thinking_action!='think' or enable_card_search) and not enable_motion:
            raise ValueError('Visual attention requires explicit motion enablement')
        self.thinking_action = thinking_action
        self.enable_card_search = enable_card_search
        if clock is None:
            super().__init__(tokens, directory)
        else:
            super().__init__(tokens, directory, clock)

    def public(self):
        with self.lock:
            state = super().public()
            if state and isinstance(state.get('acceptance'),dict):
                state['acceptance'] = acceptance.project(state,self.tasks)
            return state

    def diagnostic(self, kind, **fields):
        row = dict(at=datetime.now().astimezone().isoformat(timespec='seconds'), kind=kind,
                   game_id=self.state['game_id'] if self.state else None,
                   input_epoch=self.state['input_epoch'] if self.state else None, source=getattr(self, '_diagnostic_source', 'system'), **fields)
        metrics = self.state.get('acceptance') if self.state else None
        if isinstance(metrics,dict):
            if kind == 'paused':metrics['pause_count'] += 1
            if kind == 'motion_degraded':metrics['motion_ever_degraded'] = True
            if self.state['phase'] == 'finished':
                self.archives[self.state['game_id']] = self.public()
        self.diagnostic_events.append(row)
        del self.diagnostic_events[:-2000]

    def module_notices(self, role, module):
        from .notices import module_notices
        return module_notices(self, role, module)

    def operator_diagnostics(self, role):
        if role != 'C':
            raise ProtocolError(403, 'FORBIDDEN')
        with self.lock:
            gid = self.state['game_id'] if self.state else None
            rows = [r for r in self.diagnostic_events if r['game_id'] == gid][-200:]
            return dict(format_version=1, server_instance_id=self.instance,
                        generated_at=datetime.now().astimezone().isoformat(timespec='seconds'),
                        game_id=gid, input_epoch=self.state['input_epoch'] if self.state else None,
                        phase=self.state['phase'] if self.state else None,
                        operator=self.operator_modules(role), events=copy.deepcopy(rows))

    def rejected_event_diagnostic(self, role, event, instance, error):
        if (isinstance(event,dict) and role in ('A','B','D') and event.get('event_type')=='module.heartbeat'
                and error.code in ('MODULE_CONFLICT','INSTANCE_RETIRED') and uuid_valid(instance)):
            if not any(r.get('kind')=='connection_rejected' and r.get('module')==role and r.get('instance_id')==instance and r.get('code')==error.code for r in self.diagnostic_events):
                self.diagnostic('connection_rejected',module=role,instance_id=instance,code=error.code)
            return
        # Only record an authenticated, bound executor's known task. Never store raw text/payload.
        if not isinstance(event, dict) or role not in ('A','B','D') or self.modules.get(role, {}).get('instance') != instance:
            return
        task = self.tasks.get(event.get('command_id'))
        if not task or task['command']['target'] != role or event.get('event_type') != 'task.result':
            return
        if not uuid_valid(event.get('request_id')):
            return
        if any(r.get('request_id') == event['request_id'] and r.get('module') == role and r.get('code') == error.code for r in self.diagnostic_events):
            return
        cmd = task['command']
        def safe(value, key):
            if value is None or (key in ('input_epoch','pending_version') and type(value) is int):
                return value
            return value if uuid_valid(value) else '<invalid>'
        differences = []
        for key in ('game_id','input_epoch'):
            if event.get(key) != cmd[key] or (key == 'input_epoch' and type(event.get(key)) is not int):
                differences.append(dict(field=key, expected=safe(cmd[key],key), actual=safe(event.get(key),key)))
        result = (event.get('payload') or {}).get('result') if isinstance(event.get('payload'),dict) else None
        if cmd['command_type'] == 'speech.listen' and isinstance(result,dict):
            for key in ('question_id','pending_id','pending_version'):
                if result.get(key) != cmd['payload'].get(key):
                    differences.append(dict(field='result.'+key, expected=safe(cmd['payload'].get(key),key), actual=safe(result.get(key),key)))
        self.diagnostic('result_rejected', module=role, command_id=cmd['command_id'], command_type=cmd['command_type'],
                        command_epoch=cmd['input_epoch'], request_id=event['request_id'], code=error.code, differences=differences)

    def health(self):
        with self.lock:
            states = {r: self.modules.get(r, {}).get('status', 'offline') for r in 'ABD'}
            for role in states:
                if self.clock() - self.modules.get(role, {}).get('seen', -100) > 6:
                    states[role] = 'offline'
            return dict(protocol_version='1.0', service_status='degraded', server_instance_id=self.instance, modules=states)

    def operator_modules(self, role):
        if role != 'C':
            raise ProtocolError(403, 'FORBIDDEN')
        with self.lock:
            return {'modules': {r: dict(instance_id=m.get('instance'), module_status=self.health()['modules'][r],
                                       runtime_mode=m.get('runtime_mode'), capabilities=m.get('capabilities', []),
                                       active_command_ids=m.get('active_command_ids', []))
                                for r in 'ABD' for m in [self.modules.get(r, {})]},
                    'configurable_rules_enabled': self.enable_configurable_rules, 'v2_session_enabled': self.enable_v2_session, 'session_overview': session_overview(self),
                    'robot_enabled': self.allow_robot, 'motion_enabled': self.auto_motion, 'motion_status': 'degraded' if motion_guard.degraded(self) else 'enabled' if self.auto_motion else 'disabled', 'motion_fault': copy.deepcopy(self.state.get('motion_degraded')) if self.state else None, 'thinking_action':self.thinking_action, 'card_search_enabled':self.enable_card_search,
                    'blocking_tasks': [dict(command_id=cid, game_id=t['command']['game_id'], target=t['command']['target'], command_type=t['command']['command_type'], status=t['status'], executor_state=t['executor_state'], cancel_requested=t.get('cancel_requested',False), remaining_ms=max(0,int((self.deadlines.get(cid,self.clock())-self.clock())*1000)))
                                       for cid,t in self.tasks.items() if t['status'] in ('accepted','running') or t['executor_state']=='unknown']}

    def listen(self):
        # Pausing is quiet: do not create a new A task that blocks UI recovery.
        # Existing tasks still need their real terminal acknowledgement.
        if self.state and self.state['paused']:
            return None
        return super().listen()

    def capture_without_attention(self, purpose):
        return super().capture(purpose)

    def capture(self, purpose):
        if not motion_guard.degraded(self) and attention.route_capture(self,purpose):return
        return super().capture(purpose)

    def command(self, kind, payload):
        if kind=='motion.execute':
            if motion_guard.degraded(self):raise ProtocolError(409,'MOTION_DISABLED')
            attention.validate_dispatch(self,payload)
        if kind == 'speech.listen':
            payload = dict(payload, max_listen_ms=self.listen_window_ms)
        return super().command(kind, payload)

    def enqueue(self, command):
        if command['command_type'] == 'speech.listen':
            command = copy.deepcopy(command)
            command['timeout_ms'] = command['payload']['max_listen_ms'] + 5000
        return super().enqueue(command)

    def say(self, text, purpose, after=None, answer_id=None):
        if not self.auto_motion or motion_guard.degraded(self) or self.state['runtime_mode'] != 'robot':
            return super().say(text, purpose, after, answer_id)
        if purpose == 'answer' and answer_id and text in ('是。', '不是。'):
            action, lead = ('nod', .30) if text == '是。' else ('shake', .50)
            self.motion_speech(action, 'spoken_answer', lead, text, purpose, after, answer_id)
            return
        if purpose == 'result':
            outcome = (self.state['result'] or {}).get('outcome')
            if outcome in ('guesser_win', 'hider_win'):
                guessing = self.state['mode'] == 'player_hides'
                won = outcome == ('guesser_win' if guessing else 'hider_win')
                phrase = ('猜中啦！这分归我啦！' if guessing else '嘿嘿，这回我藏得够好吧！') if won else '这局你赢啦！漂亮，佩服佩服！'
                self.motion_speech('celebrate' if won else 'bow', 'result', .90, phrase, purpose, after)
                return
        if purpose == 'question' and not self.state['history'] and not any(
                t['command']['game_id'] == self.state['game_id']
                and t['command']['command_type'] == 'motion.execute'
                and t['command']['payload']['action'] in ('think','look_at_person') for t in self.tasks.values()):
            capable = attention.capable(self, attention.CAP_PERSON)
            opening = self.thinking_action == 'think_gaze' and capable
            action = 'look_at_person' if self.thinking_action == 'look_at_person' and capable else 'think'
            motion = self.motion_speech(action, 'thinking', 1.90, '有啦，我想到一招！', 'feedback', opening=opening)
            # 首问同时等过渡播报结束和 D 完成回正。
            question = self.command('speech.say', dict(text=text, purpose=purpose, answer_id=None, sync_group_id=None))
            self.after_say[question] = after
            self.tasks[question]['_after_motion'] = motion
            self.deadlines[question] = self.clock() + (42.0 if opening else 24.0)
            return
        return super().say(text, purpose, after, answer_id)

    def motion_speech(self, action, reason, lead, text, purpose, after=None, answer_id=None, *, opening=False):
        group = answer_id or uid()
        motion = self.command('motion.execute', dict(action=action, reason=reason,
                              answer_id=answer_id, sync_group_id=group))
        speech = self.command('speech.say', dict(text=text, purpose=purpose,
                              answer_id=answer_id, sync_group_id=group))
        if opening:
            # 仍按 think 开始 + 1.90 秒交付过渡语；留出播完及唯一一次回正的预算。
            self.tasks[motion]['_opening_voice'] = speech
            self.tasks[motion]['command']['timeout_ms'] = 33000
        self.after_say[speech] = after
        self.tasks[speech]['_motion_cue'] = dict(id=motion, lead=lead, start_by=self.clock() + 1.5)
        return motion

    def lookup(self, role, cid):
        with self.lock:
            data = super().lookup(role, cid)
            voice = self.tasks[cid].get('_opening_voice')
            if role == 'D' and voice:
                # 只允许读取自身动作绑定的过渡语状态，禁止读取语音正文及其他 A 任务。
                spoken = self.tasks[voice]
                status = spoken['status']
                if status == 'succeeded':
                    payload = spoken.get('result_payload') or {}
                    if (payload.get('result') or {}).get('spoken') is not True:
                        status = 'failed'
                data['opening_speech'] = status
            return data

    def next(self, role, module, lane):
        with self.lock:
            result = super().next(role, module, lane)
            command = result['command']
            if not command:return result
            if module == 'D' and lane == 'strategy' and 'rules' in command['payload']:
                if not self.has_configured_strategy(session='v2_lie_policy' in command['payload']):
                    return {'command': None}
            active_vision=any(t['command']['command_type']=='vision.capture' and (t['status'] in ('accepted','running') or t['executor_state']=='unknown') for t in self.tasks.values())
            active_motion=any(t['command']['command_type']=='motion.execute' and (t['status'] in ('queued','accepted','running') or t['executor_state']=='unknown') for t in self.tasks.values())
            if module=='B' and command['command_type']=='vision.capture' and active_motion:return {'command':None}
            if module=='D' and lane=='motion' and active_vision:return {'command':None}
            if module=='D' and lane=='motion' and command['payload'].get('action')=='search_card' and not attention.search_allowed(self.state):
                def cancel_search():
                    self.tasks[command['command_id']].update(status='cancelled',remaining_ms=0)
                self._transaction(cancel_search)
                return {'command':None}
            if module != 'A':return result
            task = self.tasks[command['command_id']]
            if barrier := task.get('_after_motion'):
                motion = self.tasks[barrier]
                if motion['status'] in ('queued', 'accepted', 'running') or motion['executor_state'] == 'unknown':
                    return {'command': None}
            if cue := task.get('_motion_cue'):
                motion = self.tasks[cue['id']]
                now = self.clock()
                if motion['status'] in ('running', 'succeeded') and '_started_at' in motion:
                    if now < motion['_started_at'] + cue['lead']:
                        return {'command': None}
                elif motion['status'] in ('queued', 'accepted'):
                    if now < cue['start_by']:
                        return {'command': None}
                    # D 未及时开工时放行语音，避免迟到动作追上下一轮。
                    def skip():
                        if motion['status'] == 'queued':
                            motion.update(status='cancelled', remaining_ms=0)
                        else:
                            motion['cancel_requested'] = True
                    self._transaction(skip)
            return result

    def apply_result(self, command, result):
        super().apply_result(command, attention.validate_result(command,result))
        if command['command_type']=='motion.execute' and command['payload'].get('action')=='search_card':
            attention.continue_capture(self,command)
        if command['command_type'] == 'speech.listen':
            self.listen_failures = 0

    def handle_failure(self, command, payload):
        if self.state['paused']:
            return
        if attention.handle_failure(self,command,payload):return
        if motion_guard.suspend(self,command,payload):return
        if command['command_type'] == 'speech.listen' and payload['status'] == 'failed' and (payload.get('error') or {}).get('code') == 'NO_SPEECH' and self.listen_failures < 2:
            self.listen_failures += 1
            self.say('咦，刚才没听到。等我说完，再来一次吧！', 'feedback', 'listen')
            return
        self._pause_reason = dict(reason='TASK_FAILED', module=command['target'], command_id=command['command_id'], command_type=command['command_type'], code=(payload.get('error') or {}).get('code') if (payload.get('error') or {}).get('code') in ('NO_FACE','NO_TARGET','EXECUTOR_STATE_UNKNOWN','NO_CARD','NO_SPEECH','TIMEOUT','TTS_FAILED','ASR_FAILED','CANCELLED','BAD_REQUEST','INTERNAL_ERROR','CAPABILITY_UNAVAILABLE') else 'TASK_ERROR')
        try:
            super().handle_failure(command, payload)
        finally:
            self._pause_reason = None

    def robot_requirements(self, allow_busy=False):
        if not self.allow_robot:
            raise ProtocolError(503, 'ROBOT_MODE_DISABLED')
        needed = {'A': {'speech.say', 'speech.listen'}, 'B': {'vision.capture', 'registration.confirm'}, 'D': {'strategy.decide'}}
        if self.auto_motion:
            needed['D'].add('motion.execute')
        for role, capabilities in needed.items():
            module = self.modules.get(role)
            if not module or self.clock() - module['seen'] > 6:
                raise ProtocolError(503, 'MODULE_OFFLINE')
            if allow_busy and module['status'] not in ('ready','busy'):
                raise ProtocolError(503, 'MODULE_NOT_READY')
            if not allow_busy and (module['status'] != 'ready' or module.get('active_command_ids')):
                raise ProtocolError(503, 'MODULE_NOT_READY')
            if not capabilities.issubset(module.get('capabilities', [])):
                raise ProtocolError(503, 'CAPABILITY_UNAVAILABLE')
            # A and B must report actual devices. Pure D strategy is hardware-independent.
            if role in 'AB' and module.get('runtime_mode') != 'robot':
                raise ProtocolError(503, 'RUNTIME_MODE_MISMATCH')
            if role == 'D' and module.get('runtime_mode') == 'mock' and set(module['capabilities']) - {CAPABILITY, SESSION_CAPABILITY} != {'strategy.decide'}:
                raise ProtocolError(503, 'RUNTIME_MODE_MISMATCH')

    def has_configured_strategy(self, *, session=False):
        module = self.modules.get('D', {})
        capabilities = {'strategy.decide', CAPABILITY}
        if session:
            capabilities.add(SESSION_CAPABILITY)
        return (self.clock() - module.get('seen', float('-inf')) <= 6
                and capabilities.issubset(module.get('capabilities', ())))

    def require_configured_strategy(self, allow_busy=False, *, session=False):
        module = self.modules.get('D', {})
        if not self.has_configured_strategy(session=session):
            raise ProtocolError(503, 'CONFIGURED_STRATEGY_UNAVAILABLE')
        if module['status'] not in (('ready', 'busy') if allow_busy else ('ready',)):
            raise ProtocolError(503, 'MODULE_NOT_READY')
        if not allow_busy and module.get('active_command_ids'):
            raise ProtocolError(503, 'MODULE_NOT_READY')

    def create_game(self, role, body, key):
        with self.lock:
            # Validate authorization/shape before robot readiness diagnostics.
            if role != 'C':
                raise ProtocolError(403, 'FORBIDDEN')
            fields = {'protocol_version', 'mode', 'runtime_mode'}
            shapes = (fields, fields | {'rules'}) if self.enable_configurable_rules else (fields,)
            if self.enable_v2_session:
                shapes += (fields | {'rules', 'v2_lie_policy'},)
            if not isinstance(body, dict) or set(body) not in shapes or body['protocol_version'] != '1.0' or body['mode'] not in ('robot_hides', 'player_hides') or body['runtime_mode'] not in ('robot', 'mock') or not uuid_valid(key):
                raise ProtocolError(400, 'BAD_REQUEST')
            if key not in self.creates and active_rule_dialog(self):
                raise ProtocolError(409, 'EXECUTOR_NOT_IDLE')
            if key not in self.creates and body['runtime_mode'] == 'robot':
                self.robot_requirements()
            if key not in self.creates and self.auto_motion and self.state and self.state['phase'] == 'finished' and any(
                    t['status'] == 'queued' and t['command']['game_id'] == self.state['game_id']
                    and t['command']['payload'].get('purpose', t['command']['payload'].get('reason')) == 'result'
                    for t in self.tasks.values()):
                raise ProtocolError(409, 'EXECUTOR_NOT_IDLE')
            def operation():
                response, replay = super(ManagedCoordinator, self).create_game(role, body, key)
                if not replay:
                    self.listen_failures = 0
                    self.state['acceptance'] = dict(version=1,pause_count=0,motion_enabled=self.auto_motion and self.state['runtime_mode']=='robot',motion_ever_degraded=False)
                return response, replay
            return self._transaction(operation)

    def finish(self, outcome, reason, number):
        # All endings clean old work, but never manufacture a physical terminal acknowledgement.
        self.state['resume_requested'] = False
        gid = self.state['game_id']
        for task in self.tasks.values():
            if task['command']['game_id'] != gid:
                continue
            if task['status'] == 'queued':
                task.update(status='cancelled', remaining_ms=0)
            elif task['status'] in ('accepted','running') or task['executor_state'] == 'unknown':
                task['cancel_requested'] = True
        super().finish(outcome, reason, number)
        self.diagnostic('game_cleanup', reason='GAME_FINISHED')

    def take_over_idle_module(self, role, event, instance):
        old = self.modules.get(role)
        if not old or old['instance'] == instance:
            return
        # Rebinding is only a between-games operation, after a full idle acknowledgement.
        if self.state and self.state['phase'] != 'finished':
            return
        if self.clock() - old['seen'] <= 6 or old.get('active_command_ids'):
            return
        p = event['payload']
        if p['module_status'] != 'ready' or p['active_command_ids']:
            return
        if any(t['command']['target'] == role and (t['status'] in ('queued','accepted','running') or t['executor_state'] == 'unknown') for t in self.tasks.values()):
            return
        previous = old['instance']
        self.retired_instances.setdefault(role, []).append(previous)
        del self.modules[role]
        self.diagnostic('module_rebound', module=role, previous_instance_id=previous, instance_id=instance, reason='OFFLINE_AND_IDLE')

    def heartbeat_check(self, role, event, instance):
        payload = event.get('payload')
        fields = {'instance_id', 'module_status', 'active_command_ids', 'capabilities', 'runtime_mode'}
        if role not in ('A', 'B', 'D') or not isinstance(payload, dict) or set(payload) != fields or not uuid_valid(instance) or payload['instance_id'] != instance:
            raise ProtocolError(400, 'BAD_REQUEST')
        if instance in self.retired_instances.get(role, []):
            raise ProtocolError(409, 'INSTANCE_RETIRED')
        caps, active = payload['capabilities'], payload['active_command_ids']
        allowed = {kind for kind, (owner, _) in OWNERS.items() if owner == role}
        if role=='D':
            allowed |= {attention.CAP_PERSON,attention.CAP_SEARCH}
            if self.enable_configurable_rules:
                allowed.add(CAPABILITY)
            if self.enable_v2_session:
                allowed.add(SESSION_CAPABILITY)
        if payload['runtime_mode'] not in ('mock', 'robot') or not isinstance(caps, list) or any(not isinstance(c, str) or c not in allowed for c in caps) or len(set(caps)) != len(caps) or not isinstance(active, list) or len(active) > (2 if role == 'D' else 1) or any(not uuid_valid(c) for c in active) or len(set(active)) != len(active):
            raise ProtocolError(400, 'BAD_REQUEST')
        for cid in active:
            if cid not in self.tasks or self.tasks[cid]['command']['target'] != role:
                raise ProtocolError(409, 'INVALID_ACTIVE_COMMAND')
        old = self.modules.get(role)
        if old and old['instance'] == instance and (old.get('runtime_mode') != payload['runtime_mode'] or old.get('capabilities') != caps):
            active_game = self.state and self.state['phase'] != 'finished'
            if active_game:
                raise ProtocolError(409, 'MODULE_CONFIG_CHANGED')

    def event(self, role, event, instance):
        self.tick()
        if isinstance(event,dict) and event.get('event_type') == 'control.motion_reenable':
            return self._transaction(lambda: motion_guard.reenable(self,role,event,valid_id=uuid_valid))
        if isinstance(event, dict) and event.get('event_type') == 'control.module_reset':
            return self._transaction(lambda: self.reset_event(role, event))
        if isinstance(event, dict) and event.get('event_type') == RULE_DIALOG_EVENT:
            return self._transaction(lambda: enqueue_rule_dialog(self, role, event, uuid_valid))
        if isinstance(event, dict) and event.get('event_type') in ('control.v2_recap', 'control.v2_next_confirm'):
            return self._transaction(lambda: enqueue_followup(self, role, event, uuid_valid))
        def operation():
            if role in ('A', 'B', 'D') and instance in self.retired_instances.get(role, []):
                raise ProtocolError(409, 'INSTANCE_RETIRED')
            heartbeat = isinstance(event, dict) and event.get('event_type') == 'module.heartbeat'
            if heartbeat:
                self.heartbeat_check(role, event, instance)
                if (role, event.get('request_id')) not in self.receipts:
                    self.take_over_idle_module(role, event, instance)
            candidate=self.tasks.get(event.get('command_id')) if isinstance(event,dict) else None
            if (candidate and candidate['command']['target']==role and self.modules.get(role,{}).get('instance')==instance
                    and event.get('event_type')=='task.result' and isinstance(event.get('payload'),dict)
                    and event['payload'].get('status')=='success'):
                attention.validate_result(candidate['command'],event['payload'].get('result') or {})
            result, replay = super(ManagedCoordinator, self).event(role, event, instance)
            if (not replay and candidate and candidate['command']['command_type']=='motion.execute'
                    and candidate['command']['payload'].get('action') in attention.NEW_ACTIONS
                    and event.get('event_type')=='task.result' and event['payload']['status']!='success'
                    and (event['payload'].get('error') or {}).get('settled') is not True):
                candidate['executor_state']='unknown'

            if (not replay and candidate and candidate['command']['command_type']=='motion.execute'
                    and event.get('event_type')=='task.result' and event['payload']['status']!='success'):
                error = event['payload'].get('error') or {}
                if error.get('code') in motion_guard.UNKNOWN or error.get('settled') is False:
                    candidate['executor_state'] = 'unknown'
                    if self.state and self.state['phase']!='finished' and not self.state['paused']:
                        self.control('pause')
                else:
                    motion_guard.suspend(self,candidate['command'],event['payload'])

            if not replay and event.get('event_type') in ('task.accepted','task.started','task.result'):
                task = self.tasks.get(event.get('command_id'))
                if task:
                    cmd = task['command']
                    self.diagnostic(event['event_type'], module=role, command_id=cmd['command_id'], command_type=cmd['command_type'], command_epoch=cmd['input_epoch'], disposition=result.get('disposition'), status=task['status'])
                    if event['event_type']=='task.result' and task['status']=='failed' and self.state and cmd['game_id']==self.state['game_id'] and cmd['input_epoch']==self.state['input_epoch']:
                        code=(event['payload'].get('error') or {}).get('code')
                        self.diagnostic('task_fault',module=role,command_id=cmd['command_id'],command_type=cmd['command_type'],code=code if code in ('NO_FACE','NO_TARGET','EXECUTOR_STATE_UNKNOWN','NO_CARD','NO_SPEECH','TIMEOUT','TTS_FAILED','ASR_FAILED','BAD_REQUEST','INTERNAL_ERROR','CAPABILITY_UNAVAILABLE') else 'TASK_ERROR')
            if heartbeat and not replay:
                module = self.modules[role]
                module.update(seen=self.clock(), runtime_mode=event['payload']['runtime_mode'],
                              capabilities=copy.deepcopy(event['payload']['capabilities']),
                              active_command_ids=list(event['payload']['active_command_ids']))
            return result, replay
        def invoked():
            previous = getattr(self, '_diagnostic_source', 'system')
            self._diagnostic_source = role
            try:
                return operation()
            finally:
                self._diagnostic_source = previous
        try:
            return self._transaction(invoked)
        except ProtocolError as error:
            if error.code != 'JOURNAL_UNAVAILABLE':
                with self.lock:
                    try:
                        self._transaction(lambda: self.rejected_event_diagnostic(role, event, instance, error))
                    except ProtocolError:
                        pass  # Diagnostics must not replace the original protocol error.
            raise

    def reset_event(self, role, event):
        if role != 'C' or event.get('source') != 'C':
            raise ProtocolError(403, 'FORBIDDEN')
        if set(event) != {'protocol_version','request_id','game_id','input_epoch','source','command_id','event_type','payload'} or event['protocol_version'] != '1.0' or not uuid_valid(event['request_id']) or event['command_id'] is not None:
            raise ProtocolError(400, 'BAD_REQUEST')
        key = ('C', event['request_id'])
        fingerprint = json.dumps(event, sort_keys=True, allow_nan=False)
        if key in self.receipts:
            original, response = self.receipts[key]
            if original != fingerprint:
                raise ProtocolError(409, 'REQUEST_CONFLICT')
            return copy.deepcopy(response), True
        payload = event['payload']
        if not isinstance(payload, dict) or set(payload) != {'module','previous_instance_id','confirmed_idle'} or payload['module'] not in ('A','B','D') or not uuid_valid(payload['previous_instance_id']):
            raise ProtocolError(400, 'BAD_REQUEST')
        if payload['confirmed_idle'] is not True:
            raise ProtocolError(409, 'IDLE_CONFIRMATION_REQUIRED')
        active_game = self.state and self.state['phase'] != 'finished'
        if active_game:
            self.current(event)
        elif event['game_id'] is not None or event['input_epoch'] is not None:
            raise ProtocolError(409, 'STALE_INPUT')
        module = payload['module']
        old = self.modules.get(module)
        if not old:
            raise ProtocolError(409, 'MODULE_NOT_BOUND')
        if old['instance'] != payload['previous_instance_id']:
            raise ProtocolError(409, 'INSTANCE_MISMATCH')
        if self.clock() - old['seen'] <= 6:
            raise ProtocolError(409, 'MODULE_STILL_ONLINE')
        if active_game and not self.state['paused']:
            self.control('pause')
        affected = []
        for cid, task in self.tasks.items():
            if task['command']['target'] == module and (task['status'] in ('queued','accepted','running') or task['executor_state'] == 'unknown'):
                task.update(status='cancelled', cancel_requested=True, executor_state='idle', remaining_ms=0)
                task['_operator_reset'] = event['request_id']
                affected.append(cid)
        self.retired_instances.setdefault(module, []).append(old['instance'])
        del self.modules[module]
        self.reset_audit.append(dict(request_id=event['request_id'], module=module,
                                     previous_instance_id=old['instance'], confirmed_idle=True,
                                     affected_command_ids=affected, at=datetime.now().astimezone().isoformat()))
        response = dict(disposition='applied', command_status=None)
        self.receipts[key] = (fingerprint, response)
        return response, False

    def control(self, action):
        if action == 'pause' and self.state and self.state['paused'] and self.state.get('resume_requested'):
            self.state.update(resume_requested=False, resume_wait_error=None)
            self.diagnostic('resume_cancelled')
            return
        if action == 'resume' and self.state and self.state['paused']:
            if any(t['executor_state'] == 'unknown' for t in self.tasks.values()):
                raise ProtocolError(409, 'EXECUTOR_NOT_IDLE')
            if self.state['runtime_mode'] == 'robot':
                self.robot_requirements(allow_busy=True)
            if 'rules' in self.state:
                self.require_configured_strategy(allow_busy=True, session=self.session_lie_policy is not None)
            busy = any(t['status'] in ('accepted','running') for t in self.tasks.values())
            if self.state['runtime_mode'] == 'robot':
                busy = busy or any(m['status'] != 'ready' or m.get('active_command_ids') for m in self.modules.values())
            if busy:
                first = not self.state.get('resume_requested')
                self.state.update(resume_requested=True, resume_wait_error=None)
                for task in self.tasks.values():
                    cmd = task['command']
                    if task['status'] in ('accepted','running'):
                        task['cancel_requested'] = True
                    elif task['status'] == 'queued' and cmd['command_type'] == 'speech.listen':
                        task.update(status='cancelled', remaining_ms=0)
                if first:
                    self.diagnostic('resume_waiting')
                return
            self.state.update(resume_requested=False, resume_wait_error=None)
        pause_reason = None
        if action == 'pause':
            self.state.update(resume_requested=False, resume_wait_error=None)
            pause_reason = getattr(self, '_pause_reason', None)
            if not pause_reason:
                expired = [t for t in self.tasks.values() if t['status'] == 'expired' and t['command']['game_id'] == self.state['game_id'] and t['command']['input_epoch'] == self.state['input_epoch']]
                lost = [r for r,m in self.modules.items() if self.clock()-m['seen'] > 6]
                if expired:
                    cmd = expired[-1]['command']
                    pause_reason = dict(reason='TASK_TIMEOUT', module=cmd['target'], command_id=cmd['command_id'], command_type=cmd['command_type'])
                elif lost:
                    pause_reason = dict(reason='MODULE_OFFLINE', modules=lost)
                else:
                    pause_reason = dict(reason='EXPLICIT_PAUSE')
        result = super().control(action)
        self.diagnostic('paused' if action == 'pause' else action, **(pause_reason or {}))
        if action == 'resume':
            self.listen_failures = 0
        return result

    def resume_prompt(self):
        s = self.state
        pending = s.get('pending')
        if pending:
            kind = pending['kind']
            if kind == 'exit':
                return '刚才咱们说到这局要不要收工。请说确认或取消。'
            if kind == 'final_submit':
                label = '我的最终猜测' if s['mode'] == 'player_hides' else '你的最终提交'
                return '接着刚才的，%s是%s。请说确认或取消。' % (label, pending['number'])
            if kind == 'reveal':
                return '咱们接着看牌！我看到的是%s。请说确认或取消。' % pending['number']
            if kind == 'question':
                return '刚才的问题是数字%s%s吗？请说确认或取消。' % ({'gt':'大于','lt':'小于','eq':'等于'}[pending['comparison']], pending['number'])
        if s['phase'] == 'waiting_answer' and s.get('locked_question'):
            question = s['locked_question']
            return '回来啦，接着刚才这题：数字%s%s吗？请直接回答是或不是。' % ({'gt':'大于','lt':'小于','eq':'等于'}[question['comparison']], question['number'])
        if s['phase'] == 'waiting_question':
            if s['remaining_questions'] == 0:
                if 'rules' in s:
                    return '问题问完啦！说最终提交，再告诉我你猜的数字吧。'
                return '问题问完啦！说最终提交，再告诉我你猜的数字吧。'
            return '回来啦，轮到你提问！还剩%s次，直接说问题就好。' % s['remaining_questions']
        return super().resume_prompt()

    def complete_requested_resume(self):
        if not self.state or not self.state['paused'] or not self.state.get('resume_requested'):
            return
        if any(t['executor_state'] == 'unknown' for t in self.tasks.values()):
            self.state.update(resume_requested=False, resume_wait_error='EXECUTOR_NOT_IDLE')
            self.diagnostic('resume_wait_failed', code='EXECUTOR_NOT_IDLE')
            return
        try:
            if self.state['runtime_mode'] == 'robot':
                self.robot_requirements(allow_busy=True)
            if 'rules' in self.state:
                self.require_configured_strategy(allow_busy=True, session=self.session_lie_policy is not None)
        except ProtocolError as error:
            self.state.update(resume_requested=False, resume_wait_error=error.code)
            self.diagnostic('resume_wait_failed', code=error.code)
            return
        if any(t['status'] in ('accepted','running') for t in self.tasks.values()):
            return
        if self.state['runtime_mode'] == 'robot' and any(m['status'] != 'ready' or m.get('active_command_ids') for m in self.modules.values()):
            return
        self.control('resume')

    def tick(self):
        expired = super().tick()
        def pause_if_lost():
            if self.state and self.state['phase'] != 'finished' and not self.state['paused']:
                # Only monitor roles that registered. Mock unit fixtures may omit roles.
                if any(self.clock() - m['seen'] > 6 for m in self.modules.values()):
                    self.control('pause')
        with self.lock:
            if self.state and self.state['phase'] != 'finished' and not self.state['paused'] and any(self.clock()-m['seen']>6 for m in self.modules.values()):
                self._transaction(pause_if_lost)
        with self.lock:
            if self.state and self.state.get('resume_requested'):
                self._transaction(self.complete_requested_resume)
        return expired
