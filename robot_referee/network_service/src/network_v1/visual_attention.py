"""Opt-in visual attention policy. Never copy card values into D commands."""
import math
from uuid import uuid4
from .transport import ProtocolError
CAP_PERSON='motion.look_at_person'
CAP_SEARCH='motion.search_card'
NEW_ACTIONS={'look_at_person','search_card'}

def search_allowed(state):
    if not state or state.get('paused'):
        return False
    if state.get('phase')=='registration_capture':
        return state.get('mode')=='robot_hides'
    return (state.get('phase')=='reveal_capture' and state.get('mode')=='player_hides'
            and type(state.get('final_submission')) is int and 1<=state['final_submission']<=10)

def marker_center(result):
    if 'marker_center_px' not in result:return None
    point=result['marker_center_px']
    if not isinstance(point,list) or len(point)!=2:raise ProtocolError(400,'BAD_RESULT')
    for value,limit in zip(point,(640,480)):
        if type(value) not in (int,float) or not 0<=value<limit or not math.isfinite(value):
            raise ProtocolError(400,'BAD_RESULT')
    return list(point)

def capable(c,cap):return cap in c.modules.get('D',{}).get('capabilities',[])

def validate_dispatch(c,payload):
    action=payload.get('action')
    if action not in NEW_ACTIONS:return
    fields={'action','reason','answer_id','sync_group_id'} | ({'phase','purpose'} if action=='search_card' else set())
    if set(payload)!=fields or payload['answer_id'] is not None or payload['reason']!=('card_search' if action=='search_card' else 'thinking'):
        raise ProtocolError(400,'BAD_REQUEST')
    if not c.auto_motion or not c.state or c.state['runtime_mode']!='robot' or c.state['paused']:
        raise ProtocolError(409,'ATTENTION_DISABLED')
    if action=='search_card':
        if not c.enable_card_search or not search_allowed(c.state):raise ProtocolError(409,'CARD_SEARCH_NOT_ALLOWED')
        if payload['phase']!=c.state['phase'] or payload['purpose']!=('registration' if c.state['phase']=='registration_capture' else 'reveal'):
            raise ProtocolError(400,'BAD_REQUEST')
        cap=CAP_SEARCH
    else:
        if (c.thinking_action!='look_at_person' or c.state['mode']!='player_hides'
                or c.state['phase']!='waiting_answer' or c.state['history']):
            raise ProtocolError(409,'ATTENTION_NOT_ALLOWED')
        cap=CAP_PERSON
    if not capable(c,cap):raise ProtocolError(503,'CAPABILITY_UNAVAILABLE')
    if any(t['command']['command_type']=='vision.capture' and (t['status'] in ('accepted','running') or t['executor_state']=='unknown') for t in c.tasks.values()):
        raise ProtocolError(409,'VISION_BUSY')

def route_capture(c,purpose):
    if purpose not in ('registration','reveal'):raise ProtocolError(400,'BAD_REQUEST')
    if not (c.enable_card_search and c.auto_motion and c.state['runtime_mode']=='robot' and capable(c,CAP_SEARCH)):
        return False
    proposed=dict(c.state,phase='registration_capture' if purpose=='registration' else 'reveal_capture')
    if not search_allowed(proposed):raise ProtocolError(409,'CARD_SEARCH_NOT_ALLOWED')
    c.state.update(phase=proposed['phase'],pending=None)
    for t in c.tasks.values():
        if t['command']['game_id']==c.state['game_id'] and t['command']['input_epoch']==c.state['input_epoch'] and t.get('_capture_after_motion')==purpose and t['status'] in ('queued','accepted','running'):
            return True
    cid=c.command('motion.execute',dict(action='search_card',reason='card_search',answer_id=None,
                                      sync_group_id=uuid4().hex,phase=c.state['phase'],purpose=purpose))
    c.tasks[cid]['_capture_after_motion']=purpose
    return True

def continue_capture(c,cmd):
    task=c.tasks[cmd['command_id']]
    if task.get('_capture_dispatched') or not search_allowed(c.state):return
    if cmd['game_id']!=c.state['game_id'] or cmd['input_epoch']!=c.state['input_epoch']:return
    purpose=task.get('_capture_after_motion')
    if purpose not in ('registration','reveal'):return
    task['_capture_dispatched']=True
    c.capture_without_attention(purpose)

def validate_result(cmd,result):
    if cmd['command_type']!='motion.execute' or cmd['payload'].get('action') not in NEW_ACTIONS:return result
    if (set(result)!={'action','executed','settled'} or result['action']!=cmd['payload']['action']
            or result['executed'] is not True or result['settled'] is not True):
        raise ProtocolError(400,'BAD_RESULT')
    return dict(action=result['action'],executed=True)

def handle_failure(c,cmd,payload):
    if cmd['command_type']!='motion.execute' or cmd['payload'].get('action') not in NEW_ACTIONS:return False
    error=payload.get('error') or {};action=cmd['payload']['action']
    if error.get('settled') is not True or error.get('code')=='EXECUTOR_STATE_UNKNOWN':
        c.tasks[cmd['command_id']]['executor_state']='unknown'
        return False
    if action=='search_card' and error.get('code') in ('NO_TARGET','NO_CARD','CAPABILITY_UNAVAILABLE'):
        c.diagnostic('card_search_fallback',module='D',command_id=cmd['command_id'])
        continue_capture(c,cmd);return True
    if action=='look_at_person' and error.get('code') in ('NO_FACE','CAPABILITY_UNAVAILABLE'):
        replacement=c.command('motion.execute',dict(action='think',reason='thinking',answer_id=None,sync_group_id=cmd['payload']['sync_group_id']))
        for task in c.tasks.values():
            if task.get('_after_motion')==cmd['command_id']:
                task['_after_motion']=replacement;c.deadlines[task['command']['command_id']]=c.clock()+24.
            if task.get('_motion_cue',{}).get('id')==cmd['command_id']:
                task['_motion_cue'].update(id=replacement,start_by=c.clock()+1.5)
        c.diagnostic('person_gaze_fallback',module='D',command_id=cmd['command_id'])
        return True
    return False
