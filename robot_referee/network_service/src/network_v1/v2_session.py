"""将增强会话的局后交互排入 C 已有的 A 通道。"""
import json

from .transport import ProtocolError


def enqueue_followup(coordinator, role, event, valid_id):
    if role != 'C' or event.get('source') != 'C':
        raise ProtocolError(403, 'FORBIDDEN')
    if not coordinator.enable_v2_session:
        raise ProtocolError(503, 'V2_SESSION_DISABLED')
    fields = {'protocol_version', 'request_id', 'game_id', 'input_epoch', 'source',
              'command_id', 'event_type', 'payload'}
    payload = event.get('payload')
    recap = event['event_type'] == 'control.v2_recap'
    key_name = 'text' if recap else 'recap_command_id'
    if (set(event) != fields or event['protocol_version'] != '1.0' or event['command_id'] is not None
            or not valid_id(event['request_id']) or not isinstance(payload, dict) or set(payload) != {key_name}):
        raise ProtocolError(400, 'BAD_REQUEST')
    value = payload[key_name]
    if recap and (not isinstance(value, str) or not 1 <= len(value.strip()) <= 120):
        raise ProtocolError(400, 'BAD_REQUEST')
    if not recap and not valid_id(value):
        raise ProtocolError(400, 'BAD_REQUEST')
    key = (role, event['request_id'])
    fingerprint = json.dumps(event, sort_keys=True, allow_nan=False)
    if key in coordinator.receipts:
        original, response = coordinator.receipts[key]
        if original != fingerprint:
            raise ProtocolError(409, 'REQUEST_CONFLICT')
        return response, True
    state = coordinator.state
    if (not state or state['phase'] != 'finished' or coordinator.session_lie_policy is None
            or event['game_id'] != state['game_id'] or type(event['input_epoch']) is not int
            or event['input_epoch'] != state['input_epoch']):
        raise ProtocolError(409, 'STALE_INPUT')
    a = coordinator.modules.get('A', {})
    speech_capability = 'speech.say' if recap else 'speech.listen'
    if (coordinator.clock() - a.get('seen', float('-inf')) > 6
            or speech_capability not in a.get('capabilities', ())):
        raise ProtocolError(503, 'CAPABILITY_UNAVAILABLE')
    if a['status'] != 'ready' or any(
            task['command']['target'] in ('A', 'D') and
            (task['status'] in ('queued', 'accepted', 'running') or task['executor_state'] == 'unknown')
            for task in coordinator.tasks.values()):
        raise ProtocolError(409, 'EXECUTOR_NOT_IDLE')
    # finished 态的任务仍走原回执，结果只更新队列，不再触发裁判状态迁移。
    if recap:
        cid = coordinator.command('speech.say', dict(text=value.strip(), purpose='feedback',
                                                    answer_id=None, sync_group_id=None))
        coordinator.tasks[cid]['_v2_recap'] = True
    else:
        previous = coordinator.tasks.get(value, {})
        command = previous.get('command', {})
        if (not previous.get('_v2_recap') or command.get('game_id') != state['game_id']
                or command.get('input_epoch') != state['input_epoch'] or previous.get('status') != 'succeeded'
                or (previous.get('result_payload') or {}).get('result') != {'spoken': True}):
            raise ProtocolError(409, 'V2_RECAP_NOT_SPOKEN')
        cid = coordinator.command('speech.listen', dict(allowed_intents=['confirm', 'cancel'],
                                  pending_id=event['request_id'], pending_version=1, question_id=None))
        coordinator.tasks[cid]['_v2_next_confirm'] = True
    response = dict(disposition='queued', command_id=cid)
    coordinator.receipts[key] = (fingerprint, response)
    return response, False

def session_overview(coordinator):
    """C-owned task metadata only; never expose recap text, voice content, or recommendations."""
    state = coordinator.state
    if not state:
        return dict(game_id=None,input_epoch=None,enhanced_game=False,phase='no_game',task=None)
    enhanced = coordinator.session_lie_policy is not None and 'rules' in state
    base = dict(game_id=state['game_id'],input_epoch=state['input_epoch'],enhanced_game=enhanced,task=None)
    if not enhanced:
        return dict(base,phase='ordinary_game')
    if state['phase'] != 'finished':
        return dict(base,phase='in_game')
    followups = [t for t in coordinator.tasks.values()
                 if t['command']['game_id']==state['game_id']
                 and t['command']['input_epoch']==state['input_epoch']
                 and (t.get('_v2_recap') or t.get('_v2_next_confirm'))]
    if not followups:
        return dict(base,phase='awaiting_operator')
    task = followups[-1]
    kind = 'recap' if task.get('_v2_recap') else 'next_confirm'
    status = task['status'] if task['status'] in ('queued','accepted','running','succeeded','failed','cancelled','expired') else 'unknown'
    if task['executor_state']=='unknown':status='unknown'
    command=task['command']
    error=(task.get('result_payload') or {}).get('error') or {}
    code=error.get('code')
    summary=dict(command_id=command['command_id'],kind=kind,status=status,
                 error_code=code if code in ('NO_SPEECH','TIMEOUT','TTS_FAILED','ASR_FAILED','CAPABILITY_UNAVAILABLE','CANCELLED','BAD_REQUEST','INTERNAL_ERROR') else None)
    return dict(base,phase=kind+'_'+status,task=summary)
