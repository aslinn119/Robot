"""使用 A 的现有播报及识别协议，在实际开局前协商两项规则。"""
import re
import time
import unicodedata
from uuid import uuid4

from ..configured_rules import COMPARISONS, Rules
from ..team_agent import RefereeError

DIGITS = {char: index for index, char in enumerate('零一二三四五六七八九')}
DIGITS.update({'〇': 0, '两': 2})
COUNT = re.compile(r'(?:我想要?|我希望|希望|允许|可以|我要|就)?\s*(?:最多)?\s*(?:提问|问|说谎|撒谎)?\s*([0-9]{1,2}|[零〇一二两三四五六七八九十]{1,3})\s*(?:次(?:提问|机会|说谎|谎言|谎)?|问|谎)?(?:吧|就行|就好)?[。！？!?.,，]*')


def parse_count(result):
    if result.get('intent') not in ('unsupported', 'final_submit'):
        return None
    raw = result.get('utterance')
    if not isinstance(raw, str):
        return None
    text = unicodedata.normalize('NFKC', raw).strip()
    match = COUNT.fullmatch(text)
    if not match:
        return None
    value = match.group(1)
    if value.isascii() and value.isdecimal():
        return int(value)
    if value in DIGITS:
        return DIGITS[value]
    if value.count('十') == 1:
        tens, units = value.split('十')
        if (not tens or tens in DIGITS and DIGITS[tens] != 0) and (not units or units in DIGITS):
            return (DIGITS[tens] if tens else 1) * 10 + (DIGITS[units] if units else 0)
    return None


class RuleDialog:
    def __init__(self, client):
        self.client = client
        self.dialog_id = uuid4().hex
        self.epoch = 0

    def task(self, payload):
        event = dict(protocol_version='1.0', request_id=uuid4().hex, source='C',
                     event_type='control.v2_rule_dialog', game_id=self.dialog_id,
                     input_epoch=self.epoch, command_id=None, payload=payload)
        deadline = time.monotonic() + 27
        while True:
            try:
                cid = self.client.request('/events', event)['command_id']
                break
            except RefereeError as exc:
                if exc.code != 'EXECUTOR_NOT_IDLE' or time.monotonic() >= deadline:
                    raise
                time.sleep(0.20)
        while time.monotonic() < deadline:
            task = self.client.request('/commands/' + cid)
            if task['status'] in ('succeeded', 'failed', 'cancelled', 'expired'):
                if task['status'] != 'succeeded':
                    error = (task.get('result_payload') or {}).get('error') or {}
                    raise RefereeError(error.get('code') or 'V2_RULE_' + task['status'].upper())
                result = (task.get('result_payload') or {}).get('result') or {}
                if payload.get('input_kind') == 'confirm' and result.get('intent') in ('confirm', 'cancel'):
                    if (result.get('pending_id') != event['request_id']
                            or type(result.get('pending_version')) is not int
                            or result['pending_version'] != 1 or result.get('question_id') is not None):
                        raise RefereeError('STALE_INPUT')
                return cid, result
            time.sleep(0.20)
        raise RefereeError('V2_RULE_TIMEOUT')

    def ask(self, prompt, kind):
        self.epoch += 1
        cid, spoken = self.task(dict(text=prompt))
        if spoken != {'spoken': True}:
            raise RefereeError('V2_RULE_PROMPT_NOT_SPOKEN')
        return self.task(dict(prompt_id=cid, input_kind=kind))[1]

    def count(self, prompt, maximum, label):
        for _ in range(3):
            try:
                result = self.ask(prompt, 'count')
            except RefereeError as exc:
                if exc.code != 'NO_SPEECH':
                    raise
            else:
                value = parse_count(result)
                if value is not None and 0 <= value <= maximum:
                    return value
            prompt = '咱们再试一次！{}次数是多少？只说一个数字，零到{}都可以。'.format(label, maximum)
        raise RefereeError('V2_RULE_COUNT_UNCONFIRMED')

    def negotiate(self, mode):
        questions = self.count('来，玩法你来定！这局最多问多少次？请只说零到三十二之间的数字。', 32, '提问')
        lies = self.count('好嘞！那允许说几次谎呢？请只说零到{}之间的数字。'.format(questions),
                          questions, '说谎')
        rules = Rules(mode, questions, lies, COMPARISONS)
        prompt = '咱们对一下！最多提问{}次，最多说谎{}次。说确认就开玩，想重选就说取消。'.format(questions, lies)
        for _ in range(2):
            try:
                result = self.ask(prompt, 'confirm')
            except RefereeError as exc:
                if exc.code != 'NO_SPEECH':
                    raise
            else:
                if result.get('intent') == 'confirm' and result.get('reason') is None:
                    return rules
                if result.get('intent') == 'cancel' and result.get('reason') is None:
                    return None
        raise RefereeError('V2_RULE_CONFIRM_UNAVAILABLE')
