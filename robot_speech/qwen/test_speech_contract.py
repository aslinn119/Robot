import unittest
from speech_contract import build_listen_result


class ContractTests(unittest.TestCase):
    def command(self, intents):
        return dict(target='A', command_type='speech.listen', payload=dict(
            allowed_intents=intents, pending_id='p', pending_version=2,
            question_id='q', max_listen_ms=15000))

    def test_negative_is_answer_not_missing(self):
        result = build_listen_result(self.command(['answer']), '不是。')
        self.assertIs(result['answer'], False)
        self.assertEqual(result['question_id'], 'q')
        self.assertIsNone(result['pending_id'])

    def test_confirmation_is_not_game_answer(self):
        result = build_listen_result(self.command(['confirm', 'cancel']), '是。')
        self.assertEqual(result['intent'], 'confirm')
        self.assertIsNone(result['answer'])
        self.assertEqual(result['pending_version'], 2)

    def test_ambiguous_and_empty(self):
        self.assertEqual(build_listen_result(self.command(['answer']), '是不是')['intent'], 'unsupported')
        self.assertEqual(build_listen_result(self.command(['answer', 'confirm']), '是')['reason'], 'ambiguous')
        with self.assertRaises(ValueError):
            build_listen_result(self.command(['answer']), '')

    def test_unallowed_control(self):
        self.assertEqual(build_listen_result(self.command(['answer']), '暂停')['intent'], 'unsupported')
        self.assertEqual(build_listen_result(self.command(['pause']), '暂停')['intent'], 'pause')


if __name__ == '__main__':
    unittest.main()
