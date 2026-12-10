"""Per-game motion circuit breaker; never changes D ownership or fabricates terminals."""
import copy
import json
from datetime import datetime
from .transport import ProtocolError
from . import visual_attention as attention

ORDINARY = {'nod', 'shake', 'think', 'celebrate', 'bow'}
UNKNOWN = {'EXECUTOR_STATE_UNKNOWN'}


def degraded(c):
    return bool(c.state and c.state.get('motion_degraded'))


def suspend(c, command, payload):
    if not c.auto_motion or not c.state or command['game_id'] != c.state['game_id'] or command['payload'].get('action') not in ORDINARY or payload['status'] != 'failed':
        return False
    error = payload.get('error') or {}
    if error.get('code') in UNKNOWN or error.get('settled') is False:
        return False
    if not degraded(c):
        code = error.get('code')
        c.state['motion_degraded'] = dict(command_id=command['command_id'], action=command['payload']['action'],
            code=code if code in ('ACTION_FAILED','CAPABILITY_UNAVAILABLE','TIMEOUT','INTERNAL_ERROR','BAD_REQUEST') else 'ACTION_FAILED',
            at=datetime.now().astimezone().isoformat(timespec='seconds'))
        c.diagnostic('motion_degraded', module='D', command_id=command['command_id'], code=c.state['motion_degraded']['code'])
    static_captures = []
    for task in c.tasks.values():
        cmd = task['command']
        if cmd['game_id'] == c.state['game_id'] and cmd['command_type'] == 'motion.execute':
            if task['status'] == 'queued':
                task.update(status='cancelled',remaining_ms=0)
                if task.get('_capture_after_motion'):static_captures.append(cmd)
            elif task['status'] in ('accepted','running'):
                task['cancel_requested'] = True
    for cmd in static_captures:
        attention.continue_capture(c,cmd)
    return True


def reenable(c, role, event, valid_id):
    if role != 'C' or event.get('source') != 'C':
        raise ProtocolError(403,'FORBIDDEN')
    if set(event) != {'protocol_version','request_id','game_id','input_epoch','source','command_id','event_type','payload'} or event['protocol_version'] != '1.0' or not valid_id(event['request_id']) or event['command_id'] is not None:
        raise ProtocolError(400,'BAD_REQUEST')
    key = ('C',event['request_id'])
    fingerprint = json.dumps(event,sort_keys=True,allow_nan=False)
    if key in c.receipts:
        old,response = c.receipts[key]
        if old != fingerprint:raise ProtocolError(409,'REQUEST_CONFLICT')
        return copy.deepcopy(response),True
    c.current(event)
    if not c.state['paused'] or not degraded(c) or not c.auto_motion:
        raise ProtocolError(409,'INVALID_PHASE')
    p = event['payload']
    if not isinstance(p,dict) or set(p) != {'module_instance_id','failed_command_id','confirmed_idle'}:
        raise ProtocolError(400,'BAD_REQUEST')
    if p['confirmed_idle'] is not True:raise ProtocolError(409,'IDLE_CONFIRMATION_REQUIRED')
    d = c.modules.get('D',{})
    if p['module_instance_id'] != d.get('instance'):raise ProtocolError(409,'INSTANCE_MISMATCH')
    if p['failed_command_id'] != c.state['motion_degraded']['command_id']:raise ProtocolError(409,'STALE_INPUT')
    if not d or c.clock()-d['seen'] > 6:raise ProtocolError(503,'MODULE_OFFLINE')
    if d['status'] != 'ready' or d.get('active_command_ids'):raise ProtocolError(409,'EXECUTOR_NOT_IDLE')
    if d.get('runtime_mode') != 'robot' or 'motion.execute' not in d.get('capabilities',[]):raise ProtocolError(503,'CAPABILITY_UNAVAILABLE')
    if any(t['command']['command_type']=='motion.execute' and (t['status'] in ('queued','accepted','running') or t['executor_state']=='unknown') for t in c.tasks.values()):
        raise ProtocolError(409,'EXECUTOR_NOT_IDLE')
    c.state.pop('motion_degraded')
    c.diagnostic('motion_reenabled',module='D')
    response = dict(disposition='applied',command_status=None)
    c.receipts[key] = (fingerprint,response)
    return response,False
