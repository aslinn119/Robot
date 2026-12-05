"""Operator-controlled module recovery and opt-in, motion-free robot sessions."""
import copy
import json
from datetime import datetime
from .durable import DurableCoordinator
from .transport import ProtocolError, OWNERS


def uuid_valid(value):
    return isinstance(value, str) and len(value) == 32 and all(c in '0123456789abcdef' for c in value)


class ManagedCoordinator(DurableCoordinator):
    def __init__(self, tokens, directory, clock=None, enable_robot=False, listen_seconds=30):
        if type(listen_seconds) is not int or not 5 <= listen_seconds <= 120:
            raise ValueError('listen_seconds must be an integer from 5 to 120')
        self.listen_window_ms = listen_seconds * 1000
        self.allow_robot = enable_robot
        self.motion_enabled = False
        if clock is None:
            super().__init__(tokens, directory)
        else:
            super().__init__(tokens, directory, clock)

    def diagnostic(self, kind, **fields):
        row = dict(at=datetime.now().astimezone().isoformat(timespec='seconds'), kind=kind,
                   game_id=self.state['game_id'] if self.state else None,
                   input_epoch=self.state['input_epoch'] if self.state else None, source=getattr(self, '_diagnostic_source', 'system'), **fields)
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
                    'robot_enabled': self.allow_robot, 'motion_enabled': False,
                    'blocking_tasks': [dict(command_id=cid, game_id=t['command']['game_id'], target=t['command']['target'], command_type=t['command']['command_type'], status=t['status'], executor_state=t['executor_state'])
                                       for cid,t in self.tasks.items() if t['status'] in ('accepted','running') or t['executor_state']=='unknown']}

    def command(self, kind, payload):
        if kind == 'speech.listen':
            payload = dict(payload, max_listen_ms=self.listen_window_ms)
        return super().command(kind, payload)

    def enqueue(self, command):
        if command['command_type'] == 'speech.listen':
            command = copy.deepcopy(command)
            command['timeout_ms'] = command['payload']['max_listen_ms'] + 5000
        return super().enqueue(command)

    def apply_result(self, command, result):
        super().apply_result(command, result)
        if command['command_type'] == 'speech.listen':
            self.listen_failures = 0

    def handle_failure(self, command, payload):
        if self.state['paused']:
            return
        if command['command_type'] == 'speech.listen' and payload['status'] == 'failed' and (payload.get('error') or {}).get('code') == 'NO_SPEECH' and self.listen_failures < 2:
            self.listen_failures += 1
            self.say('没有收到回答，请在提示后再说一次。', 'feedback', 'listen')
            return
        self._pause_reason = dict(reason='TASK_FAILED', module=command['target'], command_id=command['command_id'], command_type=command['command_type'], code=(payload.get('error') or {}).get('code') if (payload.get('error') or {}).get('code') in ('NO_CARD','NO_SPEECH','TIMEOUT','TTS_FAILED','ASR_FAILED','CANCELLED','BAD_REQUEST','INTERNAL_ERROR','CAPABILITY_UNAVAILABLE') else 'TASK_ERROR')
        try:
            super().handle_failure(command, payload)
        finally:
            self._pause_reason = None

    def robot_requirements(self):
        if not self.allow_robot:
            raise ProtocolError(503, 'ROBOT_MODE_DISABLED')
        needed = {'A': {'speech.say', 'speech.listen'}, 'B': {'vision.capture', 'registration.confirm'}, 'D': {'strategy.decide'}}
        for role, capabilities in needed.items():
            module = self.modules.get(role)
            if not module or self.clock() - module['seen'] > 6:
                raise ProtocolError(503, 'MODULE_OFFLINE')
            if module['status'] != 'ready' or module.get('active_command_ids'):
                raise ProtocolError(503, 'MODULE_NOT_READY')
            if not capabilities.issubset(module.get('capabilities', [])):
                raise ProtocolError(503, 'CAPABILITY_UNAVAILABLE')
            # A and B must report actual devices. Pure D strategy is hardware-independent.
            if role in 'AB' and module.get('runtime_mode') != 'robot':
                raise ProtocolError(503, 'RUNTIME_MODE_MISMATCH')
            if role == 'D' and module.get('runtime_mode') == 'mock' and set(module['capabilities']) != {'strategy.decide'}:
                raise ProtocolError(503, 'RUNTIME_MODE_MISMATCH')

    def create_game(self, role, body, key):
        with self.lock:
            # Validate authorization/shape before robot readiness diagnostics.
            if role != 'C':
                raise ProtocolError(403, 'FORBIDDEN')
            if not isinstance(body, dict) or set(body) != {'protocol_version', 'mode', 'runtime_mode'} or body['protocol_version'] != '1.0' or body['mode'] not in ('robot_hides', 'player_hides') or body['runtime_mode'] not in ('robot', 'mock') or not uuid_valid(key):
                raise ProtocolError(400, 'BAD_REQUEST')
            if key not in self.creates and body['runtime_mode'] == 'robot':
                self.robot_requirements()
            def operation():
                response, replay = super(ManagedCoordinator, self).create_game(role, body, key)
                if not replay:
                    self.listen_failures = 0
                return response, replay
            return self._transaction(operation)

    def finish(self, outcome, reason, number):
        # All endings clean old work, but never manufacture a physical terminal acknowledgement.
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
        if isinstance(event, dict) and event.get('event_type') == 'control.module_reset':
            return self._transaction(lambda: self.reset_event(role, event))
        def operation():
            if role in ('A', 'B', 'D') and instance in self.retired_instances.get(role, []):
                raise ProtocolError(409, 'INSTANCE_RETIRED')
            heartbeat = isinstance(event, dict) and event.get('event_type') == 'module.heartbeat'
            if heartbeat:
                self.heartbeat_check(role, event, instance)
                if (role, event.get('request_id')) not in self.receipts:
                    self.take_over_idle_module(role, event, instance)
            result, replay = super(ManagedCoordinator, self).event(role, event, instance)
            if not replay and event.get('event_type') in ('task.accepted','task.started','task.result'):
                task = self.tasks.get(event.get('command_id'))
                if task:
                    cmd = task['command']
                    self.diagnostic(event['event_type'], module=role, command_id=cmd['command_id'], command_type=cmd['command_type'], command_epoch=cmd['input_epoch'], disposition=result.get('disposition'), status=task['status'])
                    if event['event_type']=='task.result' and task['status']=='failed' and self.state and cmd['game_id']==self.state['game_id'] and cmd['input_epoch']==self.state['input_epoch']:
                        code=(event['payload'].get('error') or {}).get('code')
                        self.diagnostic('task_fault',module=role,command_id=cmd['command_id'],command_type=cmd['command_type'],code=code if code in ('NO_CARD','NO_SPEECH','TIMEOUT','TTS_FAILED','ASR_FAILED','BAD_REQUEST','INTERNAL_ERROR','CAPABILITY_UNAVAILABLE') else 'TASK_ERROR')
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
        if action == 'resume':
            if any(t['status'] in ('accepted','running') or t['executor_state'] == 'unknown' for t in self.tasks.values()):
                raise ProtocolError(409, 'EXECUTOR_NOT_IDLE')
            if self.state and self.state['runtime_mode'] == 'robot':
                self.robot_requirements()
        pause_reason = None
        if action == 'pause':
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
        return expired
