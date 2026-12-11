"""Player-hides orchestration and private JPEG evidence handling."""
import base64
import copy
import hashlib
import io
import json
import warnings
from datetime import datetime
from dataclasses import asdict
from PIL import Image
from .coordinator import Coordinator, uid
from .transport import ProtocolError
from .visual_attention import marker_center
from vendor_d.configured_analysis import analyze
from vendor_d.configured_rules import Rules, RuleError, candidates, original_rules, truth
from vendor_d.configured_strategy import LIE_POLICIES, policy_name


class GameCoordinator(Coordinator):
    def __init__(self, tokens):
        super().__init__(tokens)
        self.candidate = None
        self.mismatch_count = 0
        self.capture_attempt = 0
        self.evidence = {}
        self.evidence_requests = {}
        self.exit_context = None
        self.answer_corrections = []

    def public(self):
        state = super().public()
        if state and state.get('pending') and state['pending']['kind'] == 'reveal':
            # A 播报给正在核验的玩家，公开接口要等最终揭牌确认。
            state['pending']['number'] = None
        return state

    def create_game(self, role, body, key):
        if not isinstance(body, dict) or body.get('mode') not in ('player_hides','robot_hides'):
            return super().create_game(role, body, key)
        if role != 'C':
            raise ProtocolError(403, 'FORBIDDEN')
        if key in self.creates:
            original, response = self.creates[key]
            # JSON 指纹区分布尔值与同值整数，已确认规则不可借重试改写。
            if 'rules' in body or 'rules' in original:
                matches = json.dumps(original, sort_keys=True) == json.dumps(body, sort_keys=True)
            else:
                matches = original == body
            if not matches:
                raise ProtocolError(409, 'REQUEST_CONFLICT')
            return copy.deepcopy(response), True
        configured = None
        enhanced = 'v2_lie_policy' in body
        policy = body.get('v2_lie_policy')
        if 'rules' in body:
            if not getattr(self, 'enable_configurable_rules', False):
                raise ProtocolError(400, 'BAD_REQUEST')
            try:
                configured = Rules.from_document(body['rules'])
            except RuleError as error:
                raise ProtocolError(400, 'INVALID_RULES') from error
            if configured.mode != body['mode']:
                raise ProtocolError(400, 'INVALID_RULES')
            if enhanced and (not getattr(self, 'enable_v2_session', False) or policy not in LIE_POLICIES
                             or (configured.mode != 'robot_hides' or configured.max_lies != 1)
                             and policy != 'bounded_seeded'):
                raise ProtocolError(400, 'INVALID_SESSION_POLICY')
            self.require_configured_strategy(session=enhanced)
        translated = dict(body, mode='robot_hides')
        translated.pop('rules', None)
        translated.pop('v2_lie_policy', None)
        super().create_game(role, translated, key)
        self.session_lie_policy = policy
        self.secret = None
        self.candidate = None
        self.mismatch_count = self.capture_attempt = 0
        self.exit_context = None
        self.answer_corrections = []
        for task in self.tasks.values():
            if task['status'] == 'queued':
                task['status'] = 'cancelled'
        self.state.update(mode=body['mode'])
        if configured:
            self.state.update(rules=configured.document(), rule_hash=configured.digest,
                              rule_analysis=asdict(analyze(configured)), strategy_policy=policy_name(configured),
                              remaining_questions=configured.max_questions)
        if body['mode'] == 'player_hides':
            self.state['phase'] = 'waiting_strategy'
            text = '猜牌小侦探上线！请藏好卡牌，先别让我看到牌面。'
            if configured:
                text += '本局我最多提问%s次，你最多可以说%s次假话。' % (configured.max_questions, configured.max_lies)
            self.say(text, 'prompt', 'strategy')
        else:
            self.state['phase'] = 'registration_capture'
            self.capture('registration')
        response = {'state': self.public()}
        self.creates[key] = (copy.deepcopy(body), copy.deepcopy(response))
        return response, False

    def command(self, kind, payload):
        if kind not in ('vision.capture', 'registration.confirm'):
            return super().command(kind, payload)
        command = dict(protocol_version='1.0', command_id=uid(), game_id=self.state['game_id'], input_epoch=self.state['input_epoch'], target='B', command_type=kind, timeout_ms=60000 if kind == 'registration.confirm' else 45000, payload=payload)
        self.enqueue(command)
        return command['command_id']

    def capture(self, purpose):
        self.capture_attempt += 1
        self.candidate = None
        self.state.update(phase='registration_capture' if purpose == 'registration' else 'reveal_capture', pending=None)
        self.command('vision.capture', dict(purpose=purpose, camera_topic='/camera/color/image_raw', dictionary='DICT_4X4_50', min_consistent_frames=3, min_marker_side_px=25, attempt=self.capture_attempt))

    def private_confirm(self):
        c = self.candidate
        self.command('registration.confirm', dict(candidate_id=c['id'], candidate_version=c['version'], value=c['value'], evidence_id=c['evidence_id']))

    def listen(self):
        s = self.state
        if not s or s['mode'] != 'player_hides':
            return super().listen()
        p = s['pending']
        if p and p['kind'] == 'exit':
            allowed = ['confirm', 'cancel', 'help']
        elif s['paused']:
            allowed = ['resume', 'exit', 'help']
        elif p:
            allowed = ['confirm', 'cancel', 'pause', 'exit', 'help']
        elif s['phase'] == 'waiting_answer':
            allowed = ['answer', 'pause', 'exit', 'help', 'repeat_last']
        else:
            raise ProtocolError(409, 'INVALID_PHASE')
        editable = (not s['paused'] and s['history'] and s['final_submission'] is None and s['phase'] in ('waiting_answer', 'waiting_final_confirm') and (not p or p['kind'] == 'final_submit'))
        if editable:
            allowed.append('correct_answer')
        question = s['locked_question']
        self.command('speech.listen', dict(allowed_intents=allowed, pending_id=p['pending_id'] if p else None, pending_version=p['pending_version'] if p else None, question_id=question['question_id'] if question else None, max_listen_ms=15000, correction_question_id=s['history'][-1]['question_id'] if editable else None))

    def strategy(self):
        if self.state['mode'] != 'player_hides':
            return super().strategy()
        self.state['phase'] = 'waiting_strategy'
        self.strategy_command(purpose='guess_next', remaining_questions=self.state['remaining_questions'])

    def candidates(self):
        s = self.state
        rules = Rules.from_document(s['rules']) if 'rules' in s else original_rules(s['mode'])
        return [card for card, _ in candidates(rules, s['history'])]

    def apply_result(self, cmd, r):
        if self.state['mode'] != 'player_hides' and cmd['command_type'] not in ('vision.capture','registration.confirm'):
            return super().apply_result(cmd, r)
        kind = cmd['command_type']
        if kind == 'speech.say':
            if set(r) != {'spoken'} or r['spoken'] is not True:
                raise ProtocolError(400, 'BAD_RESULT')
            after = self.after_say.get(cmd['command_id'])
            if after == 'strategy':
                self.strategy()
            elif after == 'listen':
                self.listen()
        elif kind == 'vision.capture':
            self.capture_result(cmd, r)
        elif kind == 'registration.confirm':
            c = self.candidate
            if not c or set(r) != {'candidate_id', 'candidate_version', 'confirmed'} or r['candidate_id'] != c['id'] or type(r['candidate_version']) is not int or r['candidate_version'] != c['version'] or type(r['confirmed']) is not bool:
                raise ProtocolError(400, 'BAD_RESULT')
            if not r['confirmed']:
                self.capture('registration')
            else:
                self.secret = c['value']
                self.candidate = None
                self.state.update(pending=None, phase='waiting_question')
                text = '记住啦，秘密装进小脑袋了！请收好牌，轮到你提问。'
                if 'rules' in self.state:
                    max_questions = self.state['rules']['max_questions']
                    if max_questions:
                        text += '本局你最多提问%s次，我最多可以说%s次假话。' % (
                            max_questions, self.max_lies())
                    else:
                        text = '记住啦，秘密装进小脑袋了！请收好牌，本局请直接说最终提交和你猜的数字。'
                self.say(text, 'prompt', 'listen')
        elif kind == 'strategy.decide':
            self.guess_result(r)
        elif kind == 'speech.listen':
            self.player_input(cmd['payload'], r)
        else:
            super().apply_result(cmd, r)

    def capture_result(self, cmd, r):
        fields = {'purpose','value','marker_id','consistent_frames','frame_seq','captured_at','evidence_id'}
        center=marker_center(r)
        if set(r) not in (fields, fields | {'marker_center_px'}) or r['purpose'] != cmd['payload']['purpose'] or type(r['value']) is not int or not 1 <= r['value'] <= 10 or type(r['marker_id']) is not int or r['marker_id'] != r['value']-1 or type(r['consistent_frames']) is not int or r['consistent_frames'] < 3 or type(r['frame_seq']) is not int or r['frame_seq'] < 0:
            raise ProtocolError(400, 'BAD_RESULT')
        try:
            stamp = datetime.fromisoformat(r['captured_at'])
            if stamp.tzinfo is None:
                raise ValueError()
        except (TypeError, ValueError):
            raise ProtocolError(400, 'BAD_RESULT')
        evidence = self.evidence.get(r['evidence_id'])
        if not evidence or evidence['command_id'] != cmd['command_id'] or evidence['game_id'] != cmd['game_id']:
            raise ProtocolError(409, 'EVIDENCE_REQUIRED')
        self.candidate = dict(id=uid(), version=self.capture_attempt, value=r['value'], evidence_id=r['evidence_id'])
        if center is not None:self.candidate['marker_center_px']=center
        if r['purpose'] == 'registration':
            self.state['phase'] = 'registration_confirm'
            self.private_confirm()
        else:
            self.pending('reveal', number=r['value'])
            self.state['phase'] = 'reveal_confirm'
            self.say('当当，识别到的数字是%s！请说确认；拿错牌就说取消，重新出示原牌。' % r['value'], 'confirmation', 'listen')

    def pending(self, kind, number=None, answer=None):
        self.state['pending'] = dict(pending_id=uid(), pending_version=1, kind=kind, comparison=None, number=number, answer=answer)

    def guess_result(self, r):
        fields = {'decision','comparison','number','answer','lie_applied','candidates','certainty'}
        if self.state['phase'] != 'waiting_strategy' or set(r) != fields or r['answer'] is not None or r['lie_applied'] is not None or type(r['number']) is not int or not 1 <= r['number'] <= 10 or not isinstance(r['candidates'], list) or any(type(n) is not int for n in r['candidates']) or r['candidates'] != self.candidates():
            raise ProtocolError(400, 'BAD_RESULT')
        if r['decision'] == 'question':
            if self.state['remaining_questions'] < 1 or r['comparison'] not in self.question_types() or r['certainty'] != 'not_final':
                raise ProtocolError(409, 'INVALID_STRATEGY')
            self.state['locked_question'] = dict(question_id=uid(), comparison=r['comparison'], number=r['number'])
            self.state['phase'] = 'waiting_answer'
            leads=('我再探探路，','接着过招，','换个角度问你，')
            lead='第一问来啦，' if not self.state['history'] else leads[(len(self.state['history'])-1) % len(leads)]
            text = lead + '数字%s%s吗？' % ({'gt':'大于','lt':'小于','eq':'等于'}[r['comparison']],r['number'])
            self.last_answer = dict(text=text)
            self.say(text, 'question', 'listen')
        elif r['decision'] == 'final_submit':
            expected = 'unique' if len(r['candidates']) == 1 else 'guess'
            if r['comparison'] is not None or r['number'] not in r['candidates'] or r['certainty'] != expected:
                raise ProtocolError(409, 'INVALID_STRATEGY')
            self.pending('final_submit', number=r['number'])
            self.state['phase'] = 'waiting_final_confirm'
            self.say('我要交卷啦，最终猜测是%s。请把原牌标记完整朝向摄像头，放稳后说确认。' % r['number'], 'confirmation', 'listen')
        else:
            raise ProtocolError(400, 'BAD_RESULT')

    def player_input(self, window, r):
        fields = {'intent','comparison','number','answer','pending_id','pending_version','question_id','utterance','parser','reason'}
        if isinstance(r, dict) and r.get('intent') == 'correct_answer':
            fields.add('correction_question_id')
        if set(r) != fields or r['parser'] not in ('rule','qwen','manual_mock') or not isinstance(r['utterance'],str) or len(r['utterance']) > 160:
            raise ProtocolError(400, 'BAD_RESULT')
        if any(r[k] != window[k] for k in ('pending_id','pending_version','question_id')):
            raise ProtocolError(409, 'STALE_INPUT')
        intent = r['intent']
        if intent == 'unsupported':
            if r['reason'] not in ('ambiguous','unsupported') or any(r[k] is not None for k in ('comparison','number','answer')):
                raise ProtocolError(400,'BAD_RESULT')
            if self.state['paused']:
                text = '当前对局已暂停。' + ('请把卡牌正面的识别标记完整朝向摄像头并保持不动，然后在工作台点击恢复对局。说是或不是不会恢复。' if self.state.get('resume_phase') == 'reveal_capture' else '请在工作台恢复或结束；暂停期间不会继续收音。')
            else:
                text = '哎呀，这句没接稳。请按刚才的提示再说一次。'
            self.say(text,'feedback','listen')
            return
        if intent not in window['allowed_intents'] or r['comparison'] is not None or r['number'] is not None or r['reason'] is not None or (type(r['answer']) is not bool if intent in ('answer','correct_answer') else r['answer'] is not None):
            raise ProtocolError(400,'BAD_RESULT')
        s = self.state
        if intent in ('pause','resume'):
            self.control(intent)
        elif intent == 'help':
            text = '咱们先歇一拍。请在工作台恢复或结束；揭牌前请将原牌标记朝向摄像头并保持不动。' if s['paused'] else '问题播完后直接回答是或不是；更正上一题时请明确说上一题。'
            self.say(text,'feedback','listen')
        elif intent == 'repeat_last':
            self.say(self.last_answer['text'] if self.last_answer else '请继续。','feedback','listen')
        elif intent == 'exit':
            self.exit_context = dict(pending=copy.deepcopy(s['pending']), phase=s['phase'])
            self.pending('exit')
            self.say('这局先收工吗？请说确认或取消。','confirmation','listen')
        elif intent == 'answer':
            if s['phase'] != 'waiting_answer' or s['pending'] or not s['locked_question']:
                raise ProtocolError(409, 'INVALID_PHASE')
            s['history'].append(dict(s['locked_question'], answer=r['answer']))
            s['remaining_questions'] -= 1
            s['locked_question'] = None
            self.strategy()
        elif intent == 'correct_answer':
            if (s['paused'] or s['final_submission'] is not None or not s['history']
                    or s['phase'] not in ('waiting_answer', 'waiting_final_confirm')
                    or (s['pending'] and s['pending']['kind'] != 'final_submit')):
                raise ProtocolError(409, 'INVALID_PHASE')
            previous = s['history'][-1]
            if r['correction_question_id'] != window.get('correction_question_id') or r['correction_question_id'] != previous['question_id']:
                raise ProtocolError(409, 'STALE_INPUT')
            self.answer_corrections.append(dict(game_id=s['game_id'], question_id=previous['question_id'], old_answer=previous['answer'], answer=r['answer'], corrected_at=datetime.now().astimezone().isoformat()))
            previous['answer'] = r['answer']
            s['input_epoch'] += 1
            for task in self.tasks.values():
                if task['status'] == 'queued':
                    task['status'] = 'cancelled'
                elif task['status'] in ('accepted', 'running'):
                    task['cancel_requested'] = True
            s['pending'] = None
            s['locked_question'] = None
            s['phase'] = 'waiting_strategy'
            self.say('收到，上一题改好啦！我重新琢磨下一问。', 'feedback', 'strategy')
        elif intent == 'cancel':
            p = s['pending']
            s['pending'] = None
            if p['kind'] == 'reveal':
                self.capture('reveal')
            elif p['kind'] == 'answer':
                s['phase'] = 'waiting_answer'
                self.say('收到，这个回答先作废，请重新回答。','feedback','listen')
            elif p['kind'] == 'exit':
                context = self.exit_context
                self.exit_context = None
                if context:
                    s.update(pending=context['pending'],phase=context['phase'])
                self.say('不收工啦，咱们继续过招！','feedback','listen')
            else:
                self.strategy()
        elif intent == 'confirm':
            p = s['pending']
            s['pending'] = None
            if p['kind'] == 'answer':
                s['history'].append(dict(s['locked_question'],answer=p['answer']))
                s['remaining_questions'] -= 1
                s['locked_question'] = None
                self.strategy()
            elif p['kind'] == 'final_submit':
                s['final_submission'] = p['number']
                self.capture('reveal')
            elif p['kind'] == 'exit':
                self.finish('exited','UNVERIFIED',None)
            elif p['kind'] == 'reveal':
                self.verify_reveal(p['number'])

    def verify_reveal(self, value):
        # First knowledge of the player's card: only after final guess is locked.
        self.secret = value
        lies = []
        for i, q in enumerate(self.state['history'],1):
            if truth(value, q['comparison'], q['number']) != q['answer']:
                lies.append(i)
        if len(lies) > self.max_lies():
            self.finish('invalid','EXCESS_LIES',value)
        else:
            win = self.state['final_submission'] == value
            self.finish('guesser_win' if win else 'hider_win','CORRECT_GUESS' if win else 'WRONG_GUESS',value)

    def control(self, action):
        if not self.state or action != 'resume':
            return super().control(action)
        if not self.state['paused']:
            raise ProtocolError(409,'INVALID_PHASE')
        phase = self.state['resume_phase']
        # Parent resumes with a speech window; B stages instead require private B tasks.
        if phase in ('registration_capture','registration_confirm','reveal_capture'):
            for task in self.tasks.values():
                if task['status'] == 'queued':task['status'] = 'cancelled'
            self.state.update(paused=False,resume_phase=None,phase=phase,input_epoch=self.state['input_epoch']+1)
            if phase == 'registration_confirm' and self.candidate:
                self.candidate['id'] = uid()
                self.candidate['version'] += 1
                self.private_confirm()
            else:
                self.capture('registration' if phase == 'registration_capture' else 'reveal')
        else:
            super().control(action)

    def finish(self, outcome, reason, number):
        # Exit before registration has no truth value and must not reveal anything.
        original = self.secret
        if original is None:
            self.secret = 0  # no reveal: public audit fields remain null
        try:
            super().finish(outcome, reason, number)
        finally:
            self.secret = original

    def upload_evidence(self, role, body, key):
        if role != 'B':raise ProtocolError(403,'FORBIDDEN')
        if not isinstance(key,str) or len(key)!=32 or any(c not in '0123456789abcdef' for c in key):raise ProtocolError(400,'BAD_REQUEST')
        fields={'protocol_version','game_id','command_id','input_epoch','mime_type','image_base64'}
        if not isinstance(body,dict) or set(body)!=fields or body['protocol_version']!='1.0' or body['mime_type']!='image/jpeg':raise ProtocolError(400,'BAD_REQUEST')
        fingerprint=hashlib.sha256(__import__('json').dumps(body,sort_keys=True).encode()).hexdigest()
        if key in self.evidence_requests:
            original,response=self.evidence_requests[key]
            if original!=fingerprint:raise ProtocolError(409,'REQUEST_CONFLICT')
            return copy.deepcopy(response),True
        self.current(body)
        task=self.tasks.get(body['command_id'])
        if not task or task['command']['command_type']!='vision.capture' or task['command']['input_epoch']!=body['input_epoch'] or task['command']['game_id']!=body['game_id'] or task['status'] not in ('accepted','running'):raise ProtocolError(409,'INVALID_PHASE')
        if any(e['command_id']==body['command_id'] for e in self.evidence.values()):raise ProtocolError(409,'EVIDENCE_EXISTS')
        try:
            raw=base64.b64decode(body['image_base64'],validate=True)
            if len(raw)>2*1024*1024:raise ProtocolError(413,'PAYLOAD_TOO_LARGE')
            with warnings.catch_warnings():
                warnings.simplefilter('error', Image.DecompressionBombWarning)
                with Image.open(io.BytesIO(raw)) as image:
                    if image.format!='JPEG':raise ValueError()
                    image.verify()
                with Image.open(io.BytesIO(raw)) as image:image.load()
        except ProtocolError:raise
        except (ValueError,TypeError,OSError,Image.DecompressionBombWarning,Image.DecompressionBombError):raise ProtocolError(400,'INVALID_IMAGE')
        eid=uid()
        response=dict(evidence_id=eid,sha256=hashlib.sha256(raw).hexdigest())
        self.evidence[eid]=dict(game_id=body['game_id'],command_id=body['command_id'],image_base64=body['image_base64'])
        self.evidence_requests[key]=(fingerprint,response)
        return response,False

    def evidence_image(self,role,eid):
        if role not in ('B','C'):raise ProtocolError(403,'FORBIDDEN')
        if eid not in self.evidence:raise ProtocolError(404,'NOT_FOUND')
        return base64.b64decode(self.evidence[eid]['image_base64'])
