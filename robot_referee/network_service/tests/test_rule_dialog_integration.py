"""完整 V2 正式 C/D 协议上的开局前规则协商回归。"""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import unittest

from test_v2_session_integration import RefereeClient, SessionLab, SessionOperator
from robot_strategy.v2_session.rules_dialog import RuleDialog, parse_count


class RuleDialogIntegration(unittest.TestCase):
    def test_parse_count_does_not_accept_ambiguous_or_negative_inputs(self):
        for text, expected in (('零次', 0), ('十二', 12), ('希望三十二次', 32),
                               ('７次提问', 7), ('两次说谎', 2), ('二或三', None),
                               ('-1', None), ('一点五', None), ('十零一', None)):
            with self.subTest(text=text):
                self.assertEqual(parse_count(dict(intent='unsupported', utterance=text)), expected)

    def test_confirmation_freezes_rules_and_cancel_creates_no_game(self):
        for intent in ('confirm', 'cancel'):
            with self.subTest(intent=intent):
                lab = SessionLab()
                try:
                    self._negotiate(lab, intent)
                finally:
                    lab.close()

    def _negotiate(self, lab, intent):
        operator = RefereeClient(lab.base, lab.tokens['C'])
        with ThreadPoolExecutor(max_workers=1) as worker:
            result = worker.submit(RuleDialog(operator).negotiate, 'player_hides')
            for phrase, word, expected in (('最多问多少次', '十二', 'final_submit'),
                                           ('允许说几次谎', '两次', 'final_submit'),
                                           ('最多提问12次', '', 'confirm')):
                self.assertIsNone(lab.state())
                prompt = lab.prompt()
                self.assertIn(phrase, prompt['payload']['text'])
                command = lab.take()
                self.assertEqual(command['game_id'], prompt['game_id'])
                self.assertIn(expected, command['payload']['allowed_intents'])
                window = command['payload']
                reply = dict(intent='unsupported', utterance=word, reason='unsupported')
                if expected == 'confirm':
                    reply = dict(intent=intent, reason=None, pending_id=window['pending_id'],
                                 pending_version=window['pending_version'], question_id=None)
                lab.done(command, reply)
            rules = result.result(timeout=5)
        self.assertIsNone(lab.state())
        if intent == 'cancel':
            self.assertIsNone(rules)
            return
        self.assertEqual((rules.max_questions, rules.max_lies), (12, 2))
        lab.event('D', 'module.heartbeat', dict(
            instance_id=lab.ids['D'], module_status='ready', active_command_ids=[],
            capabilities=['strategy.decide','strategy.configured_rules.v1','strategy.v2_session.v1'],
            runtime_mode='mock'))
        session = SessionOperator(operator, Path(lab.temp.name) / 'voice_session', log=lambda _: None)
        session.start(rules)
        state = lab.state()
        self.assertEqual(state['rules'], rules.document())
        self.assertEqual(state['remaining_questions'], 12)
        self.assertIsNotNone(lab.c.session_lie_policy)


if __name__ == '__main__':
    unittest.main()
