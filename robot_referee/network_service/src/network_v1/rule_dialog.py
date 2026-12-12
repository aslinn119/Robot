"""增强会话的开局前语音窗。临时会话号不写入对局记录。"""
import json
from uuid import uuid4

from .transport import ProtocolError

EVENT = 'control.v2_rule_dialog'
FIELDS = {'protocol_version', 'request_id', 'game_id', 'input_epoch', 'source',
          'command_id', 'event_type', 'payload'}


def active_rule_dialog(coordinator):
    return any(task.get('_v2_rule_dialog') and (
        task['status'] in ('queued', 'accepted', 'running') or task['executor_state'] == 'unknown')
        for task in coordinator.tasks.values())


def enqueue_rule_dialog(coordinator, role, event, valid_id):
    if role != 'C' or event.get('source') != 'C':
        raise ProtocolError(403, 'FORBIDDEN')
    if not coordinator.enable_v2_session:
        raise ProtocolError(503, 'V2_SESSION_DISABLED')
    payload = event.get('payload')
    if (set(event) != FIELDS or event['protocol_version'] != '1.0'
            or event['command_id'] is not None or not valid_id(event['request_id'])
            or not valid_id(event['game_id']) or type(event['input_epoch']) is not int
            or event['input_epoch'] < 0 or not isinstance(payload, dict)):
        raise ProtocolError(400, 'BAD_REQUEST')
    key = (role, event['request_id'])
    fingerprint = json.dumps(event, sort_keys=True, allow_nan=False)
    if key in coordinator.receipts:
        original, result = coordinator.receipts[key]
        if original != fingerprint:
            raise ProtocolError(409, 'REQUEST_CONFLICT')
        return result, True
    if coordinator.state and coordinator.state['phase'] != 'finished':
        raise ProtocolError(409, 'GAME_ACTIVE')
    if set(payload) == {'text'}:
        text = payload['text']
        if not isinstance(text, str) or not 1 <= len(text.strip()) <= 120:
            raise ProtocolError(400, 'BAD_REQUEST')
        kind = 'speech.say'
        task_payload = dict(text=text.strip(), purpose='prompt', answer_id=None, sync_group_id=None)
        preceding = None
    elif set(payload) == {'prompt_id', 'input_kind'}:
        preceding = payload['prompt_id']
        if not valid_id(preceding) or payload['input_kind'] not in ('count', 'confirm'):
            raise ProtocolError(400, 'BAD_REQUEST')
        prompt = coordinator.tasks.get(preceding) or {}
        cmd = prompt.get('command') or {}
        if (not prompt.get('_v2_rule_dialog') or cmd.get('command_type') != 'speech.say'
                or cmd.get('game_id') != event['game_id'] or cmd.get('input_epoch') != event['input_epoch']
                or prompt['status'] != 'succeeded'
                or (prompt.get('result_payload') or {}).get('result') != {'spoken': True}):
            raise ProtocolError(409, 'V2_RULE_PROMPT_NOT_SPOKEN')
        if any(task.get('_v2_rule_after') == preceding for task in coordinator.tasks.values()):
            raise ProtocolError(409, 'STALE_INPUT')
        kind = 'speech.listen'
        confirmation = payload['input_kind'] == 'confirm'
        task_payload = dict(allowed_intents=['confirm', 'cancel'] if confirmation else ['final_submit'],
                            pending_id=event['request_id'] if confirmation else None,
                            pending_version=1 if confirmation else None,
                            question_id=None, max_listen_ms=12000)
    else:
        raise ProtocolError(400, 'BAD_REQUEST')

    a = coordinator.modules.get('A', {})
    if (coordinator.clock() - a.get('seen', float('-inf')) > 6
            or kind not in a.get('capabilities', ())):
        raise ProtocolError(503, 'CAPABILITY_UNAVAILABLE')
    if a['status'] != 'ready' or active_rule_dialog(coordinator) or any(
            task['command']['target'] in ('A', 'D') and (
                task['status'] in ('queued', 'accepted', 'running') or task['executor_state'] == 'unknown')
            for task in coordinator.tasks.values()):
        raise ProtocolError(409, 'EXECUTOR_NOT_IDLE')
    cid = uuid4().hex
    coordinator.enqueue(dict(protocol_version='1.0', command_id=cid, game_id=event['game_id'],
                             input_epoch=event['input_epoch'], target='A', command_type=kind,
                             timeout_ms=17000 if kind == 'speech.listen' else 15000,
                             payload=task_payload))
    coordinator.tasks[cid]['_v2_rule_dialog'] = True
    if preceding is not None:
        coordinator.tasks[cid]['_v2_rule_after'] = preceding
    result = dict(disposition='queued', command_id=cid)
    coordinator.receipts[key] = (fingerprint, result)
    return result, False
