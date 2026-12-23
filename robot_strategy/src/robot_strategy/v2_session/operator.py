"""通过正式 C 接口编排匿名玩家、复盘与下一局。"""
import json
import unicodedata
import time
from dataclasses import dataclass
from pathlib import Path
from uuid import uuid4, uuid5, NAMESPACE_URL

from ..configured_rules import Rules
from ..team_agent import RefereeError
from .behavior import analyze_game, render_analysis, spoken_observations
from .director import recommend_rule, select_strategy_basis
from .memory import write_json
from .replay import render_replay
from .report_adapter import adapt_report
from .session import PlayerSession, is_normal_record


TERMINAL_TASKS = ('succeeded', 'failed', 'expired', 'cancelled')
OUTCOMES = dict(guesser_win='猜牌方获胜', hider_win='藏牌方获胜', invalid='本局无效',
                exited='本局已退出', interrupted='本局已中断')
DEFINITE_REFUSALS = {'BAD_REQUEST', 'INVALID_RULES', 'INVALID_SESSION_POLICY', 'GAME_ACTIVE',
                     'MODULE_OFFLINE', 'MODULE_NOT_READY', 'CONFIGURED_STRATEGY_UNAVAILABLE',
                     'EXECUTOR_NOT_IDLE', 'ROBOT_MODE_DISABLED', 'RUNTIME_MODE_MISMATCH',
                     'CAPABILITY_UNAVAILABLE', 'FORBIDDEN', 'UNAUTHORIZED'}


@dataclass
class Review:
    game_id: str
    player_id: str
    input_epoch: int
    rules: Rules
    result: dict
    observations: list
    memory_observations: list
    recommendation: dict
    details: str
    recap_command_id: str = None
    next_status: str = None

    @property
    def summary(self):
        outcome = self.result.get('outcome')
        reason = self.result.get('reason_code')
        if self.result.get('revealed_number') is None:
            if outcome in ('exited', 'interrupted'):
                return OUTCOMES[outcome] + '，牌面未核验'
            return '本局已结束，牌面未核验'
        if outcome == 'invalid' and reason == 'EXCESS_LIES':
            return '本局因超额说谎无效'
        return OUTCOMES.get(outcome, '本局已结算')

    def speech(self, *, voice_next=False):
        outcome = self.result.get('outcome')
        number = self.result.get('revealed_number')
        opening = self.summary + '。'
        if number is not None and outcome in ('guesser_win', 'hider_win'):
            player_guesses = self.rules.mode == 'robot_hides'
            if outcome == 'guesser_win':
                opening = ('没错，我藏的就是{}！' if player_guesses else
                           '我就知道，{}藏在你手里！').format(number)
            else:
                opening = ('谜底是{}！它可真会躲。' if player_guesses else
                           '原来是{}呀！我得再练练眼力啦！').format(number)
        ending = ''
        if self.recommendation and self.recommendation['changed']:
            proposed = self.recommendation['rules']
            changes = []
            for label, old, new in (
                    ('提问次数', self.rules.max_questions, proposed.max_questions),
                    ('说谎次数', self.rules.max_lies, proposed.max_lies)):
                if old != new:
                    changes.append(label + ('减少到' if new < old else '增加到') + ' %d 次' % new)
            if changes:
                ending = '下局咱们换个玩法，' + '，'.join(changes) + '。'
        if voice_next and self.recommendation:
            ending += '还想过过招吗？再来一局就说继续，想歇会儿就说取消。'
        text = opening
        for line in self.observations[:1] + self.memory_observations[:1]:
            line = line.replace('的提问把合法候选从 ', '把范围从 ').replace(' 个逐步缩小到了 ', ' 个数字一路缩到 ')
            line = line.replace('这一局你全程都说了实话。', '你全程都说了实话，这局走的是诚实路线！')
            if len(text + line + ending) <= 120:
                text += line
        return text + ending


class SessionOperator:
    """仅让 C 创建对局，终局之后才读正式报告。"""

    def __init__(self, client, directory, runtime_mode='mock', log=print):
        self.client = client
        self.directory = Path(directory) / runtime_mode
        self.runtime_mode = runtime_mode
        self.log = log
        self.last_review = None
        self.round_file = self.directory / 'active_round.json'
        self.round = json.loads(self.round_file.read_text(encoding='utf-8')) if self.round_file.exists() else None
        try:
            self.memory = PlayerSession(self.directory)
            self.player_id = self.memory.current_id()
        except (OSError, ValueError, TypeError, AttributeError, KeyError) as error:
            self.log('记忆暂不可用，本次按默认策略运行（%s）。' % type(error).__name__)
            self.memory = None
            self.player_id = 'anon-' + uuid4().hex
        if self.round:
            self.player_id = self.round['player_id']
        self.client.request('/health')

    def _persist(self):
        try:
            if self.round is None:
                self.round_file.unlink(missing_ok=True)
            else:
                write_json(self.round_file, self.round)
        except OSError as error:
            self.log('会话进度无法写盘，请保持当前终端直至结算（%s）。' % type(error).__name__)

    def change_player(self, *, clear=False):
        if self.round:
            raise ValueError('请先收尾当前对局，再管理匿名会话。')
        if self.memory:
            if clear:
                self.memory.clear(self.player_id)
            else:
                self.player_id = self.memory.new_anonymous()
        elif not clear:
            self.player_id = 'anon-' + uuid4().hex
        self.last_review = None

    def start(self, rules):
        if self.round:
            raise ValueError('当前终端有未收尾的对局，请先继续。')
        profile = {}
        if self.memory:
            try:
                profile = self.memory.normal_profile(self.player_id)
            except (KeyError, ValueError, TypeError):
                self.log('画像无法读取，本局使用默认策略。')
        basis = select_strategy_basis(profile, rules.mode, rules)
        self.round = dict(player_id=self.player_id, key=uuid4().hex, game_id=None,
                          server_instance=self.client.server_instance, rules=rules.document(), basis=basis,
                          runtime_mode=self.runtime_mode)
        self._persist()
        return self.resume_start()

    def resume_start(self):
        turn = self.round
        if turn['game_id']:
            return turn['game_id']
        if turn['server_instance'] != self.client.server_instance:
            raise ValueError('C 实例已改变，无法确认开局请求。请先在 C 工作台核对当前局。')
        rules = turn['rules']
        body = dict(protocol_version='1.0', mode=rules['mode'], runtime_mode=turn['runtime_mode'],
                    rules=rules, v2_lie_policy=turn['basis']['strategy'])
        try:
            response = self.client.request('/games', body, headers={'Idempotency-Key': turn['key']}, timeout=5)
        except RefereeError as error:
            if error.code in DEFINITE_REFUSALS:
                self.round = None
                self._persist()
            raise
        turn['game_id'] = response['state']['game_id']
        self._persist()
        return turn['game_id']

    def state(self):
        return self.client.request('/games/' + self.round['game_id'] + '/public')['state']

    def collect(self, *, details=False):
        """结算只读 C 结果。复盘、记忆和建议独立失败时仍可展示结算。"""
        turn = self.round
        state = self.state()
        if state['phase'] != 'finished':
            return None
        rules = Rules.from_document(turn['rules'])
        game_id = turn['game_id']
        review = Review(game_id, turn['player_id'], state['input_epoch'], rules,
                        state['result'] or {}, [], [], None, '')
        try:
            raw = self.client.request('/games/' + game_id + '/export?format=json', raw_json=True)
            game = raw['game']
            if (raw['report_schema'] != 'roban.public_report.v1' or game['game_id'] != game_id
                    or game['phase'] != 'finished' or game['mode'] != rules.mode
                    or game['rule_hash'] != rules.digest
                    or Rules.from_document(game['rules']) != rules):
                raise ValueError('终局报告与本次已确认的对局绑定不一致')
            adapted = adapt_report(raw)
        except (RefereeError, KeyError, ValueError, TypeError, AttributeError):
            self.log('正式报告暂不可用于增强组件，继续显示 C 的结算结果。')
        else:
            self._analyze(review, adapted, details)
            self._remember(review, adapted)
        try:
            write_json(self.directory / 'strategies' / (game_id + '.json'),
                       dict(game_id=game_id, rule_hash=rules.digest, mode=rules.mode,
                            outcome=review.result.get('outcome'), selection=turn['basis']))
        except OSError:
            self.log('策略选择依据未能写盘。')
        self.last_review = review
        self.round = None
        self._persist()
        return review

    def _analyze(self, review, adapted, details):
        try:
            analysis = analyze_game(adapted)
            review.observations = spoken_observations(analysis)
            if details:
                review.details = render_replay(adapted) + render_analysis(analysis)
        except (KeyError, ValueError, TypeError, IndexError):
            self.log('本局复盘生成失败，C 的结算结果仍有效。')

    def _remember(self, review, adapted):
        if not self.memory:
            return
        player_id = review.player_id
        role = review.rules.mode
        try:
            prefix = 'guesser.' if role == 'robot_hides' else 'hider.'
            old = self.memory.expressions(player_id, 'review')
            review.memory_observations = [e['text'] for e in old if e['evidence']['feature'].startswith(prefix)]
        except (KeyError, ValueError, TypeError):
            self.log('此前行为观察暂不可用。')
        try:
            self.memory.finish_game(player_id, adapted)
            if is_normal_record(adapted):
                records = self.memory.normal_records(player_id)
                review.recommendation = recommend_rule(records, role, review.rules)
        except (OSError, KeyError, ValueError, TypeError):
            self.log('记忆或难度推荐不可用；对局已结算，可按原规则继续。')

    def speak(self, review, *, wait_seconds=30, voice_next=False):
        """等待原结算动作及播报收尾，再让 C 调度 A。失败时保留终端显示。"""
        state = self._followup(review, 'v2_recap', {'text': review.speech(voice_next=voice_next)}, wait_seconds)
        if state['status'] != 'succeeded':
            return state['status']
        if (state.get('result_payload') or {}).get('result') != {'spoken': True}:
            return 'SPEECH_RESULT_INVALID'
        review.recap_command_id = state['command']['command_id']
        return 'succeeded'

    def voice_decision(self, review, *, wait_seconds=135):
        """只使用当前已播报建议的确认窗；缺字段或不支持的回执交给人工。"""
        review.next_status = 'unavailable'
        if not review.recap_command_id or not review.recommendation:
            return None
        state = self._followup(review, 'v2_next_confirm',
                               {'recap_command_id': review.recap_command_id}, wait_seconds)
        if state['status'] != 'succeeded':
            code = ((state.get('result_payload') or {}).get('error') or {}).get('code')
            review.next_status = code if code in ('ASR_FAILED', 'NO_SPEECH') else 'listen_failed'
            return None
        review.next_status = 'stale'
        result = (state.get('result_payload') or {}).get('result') or {}
        window = state['command']['payload']
        if (not window.get('pending_id') or window.get('question_id') is not None
                or type(result.get('pending_version')) is not int
                or any(key not in result or result[key] != window[key]
                       for key in ('pending_id', 'pending_version', 'question_id'))):
            return None
        review.next_status = 'unclear'
        intent = result.get('intent')
        if intent == 'cancel':
            review.next_status = 'cancelled'
            return False
        raw = result.get('utterance') or ''
        if not isinstance(raw, str):
            return None
        phrase = ''.join(unicodedata.normalize('NFKC', raw).split()).rstrip('。.!！,，')
        if phrase in ('不继续', '取消', '不玩了', '不要', '结束', '停止'):
            review.next_status = 'cancelled'
            return False
        if intent == 'confirm' and result.get('reason') is None:
            if any(word in phrase for word in ('不', '没', '别', '停', '取消', '结束', '算了', '休息', '等一下', '吗', '还是', '?')):
                return None
            review.next_status = 'accepted'
            return True
        # Only accept an entire affirmative phrase in this game's recap window.
        if (intent == 'unsupported' and result.get('reason') in (None, 'unsupported')
                and phrase in ('继续', '继续吧', '继续玩', '再来一局', '下一局', '继续下一局', '确认继续', '确认')
                and all(result.get(k) is None for k in ('answer', 'comparison', 'number'))):
            review.next_status = 'accepted'
            return True
        return None

    def _followup(self, review, kind, payload, wait_seconds):
        if review is not self.last_review or self.round:
            raise ValueError('局后交互已不属于当前操作窗口。')
        request_id = uuid5(NAMESPACE_URL, review.game_id + '/' + kind).hex
        event = dict(protocol_version='1.0', request_id=request_id, source='C',
                     event_type='control.' + kind, game_id=review.game_id,
                     input_epoch=review.input_epoch, command_id=None, payload=payload)
        deadline = time.monotonic() + wait_seconds
        while time.monotonic() < deadline:
            try:
                response = self.client.request('/events', event)
            except RefereeError as error:
                if error.code != 'EXECUTOR_NOT_IDLE':
                    return dict(status=error.code)
                time.sleep(0.25)
            else:
                command = response['command_id']
                break
        else:
            return dict(status='EXECUTOR_NOT_IDLE')
        while time.monotonic() < deadline:
            state = self.client.request('/commands/' + command)
            if state['status'] in TERMINAL_TASKS:
                return state
            time.sleep(0.25)
        return dict(status='TIMEOUT')

    def next_rules(self, review, accept):
        if review is not self.last_review or review.player_id != self.player_id or self.round:
            raise ValueError('上一局的建议已不属于当前操作窗口。')
        if accept and review.recommendation:
            return review.recommendation['rules']
        return review.rules
