import unittest
from unittest.mock import patch
import test_network_player as fixtures
from network_v1.transport import ProtocolError

class AnswerFlowTests(unittest.TestCase):
    def setUp(self):
        self.f=fixtures.PlayerNetworkTests('runTest');self.f.setUp();self.addCleanup(self.f.doCleanups)
        self.f.register();self.f.question(True)
        self.previous=self.f.c.state['history'][-1]['question_id']

    def correction(self, value=False, target=None):
        f=self.f;cmd=f.take();p=cmd['payload']
        result=dict(intent='correct_answer', comparison=None, number=None, answer=value, pending_id=p['pending_id'], pending_version=p['pending_version'], question_id=p['question_id'], utterance='上一题应该不是', parser='rule', reason=None, correction_question_id=target or self.previous)
        return cmd,result

    def test_correction_recomputes_strategy_without_counting(self):
        f=self.f;f.strategy();f.prompt();cmd,r=self.correction()
        (_, _),event=f.done(cmd,r)
        f.c.event('A',event,f.instances['A'])
        self.assertEqual(f.c.state['remaining_questions'],6)
        self.assertFalse(f.c.state['history'][-1]['answer'])
        self.assertEqual(len(f.c.answer_corrections),1)
        self.assertIsNone(f.c.state['locked_question'])
        f.prompt();d=f.take('D','strategy')
        self.assertFalse(d['payload']['history'][-1]['answer'])

    def test_bare_no_answers_current_question(self):
        f=self.f;f.strategy();f.prompt();f.utter('answer',False)
        self.assertEqual([q['answer'] for q in f.c.state['history']],[True,False])
        self.assertEqual(f.c.state['remaining_questions'],5)

    def test_older_question_cannot_be_corrected(self):
        f=self.f;f.question(False);f.strategy();f.prompt();cmd,r=self.correction()
        with self.assertRaises(ProtocolError):f.done(cmd,r)
        self.assertEqual(f.c.state['remaining_questions'],5)
        self.assertEqual([q['answer'] for q in f.c.state['history']],[True,False])

    def test_final_proposal_can_be_retracted_before_confirmation(self):
        f=self.f;f.strategy('final_submit',7);f.prompt();cmd,r=self.correction();f.done(cmd,r)
        self.assertIsNone(f.c.state['pending']);self.assertIsNone(f.c.state['final_submission'])
        self.assertIsNone(f.c.next('B','B','main')['command'])

    def test_reveal_window_rejects_correction(self):
        f=self.f;f.final();f.capture(7);f.prompt();cmd,r=self.correction()
        self.assertNotIn('correct_answer',cmd['payload']['allowed_intents'])
        with self.assertRaises(ProtocolError):f.done(cmd,r)
        self.assertEqual(f.c.state['final_submission'],7)

    def test_journal_failure_rolls_back_correction(self):
        f=self.f;f.strategy();f.prompt();cmd,r=self.correction()
        with patch('network_v1.durable.os.replace',side_effect=OSError('disk')):
            with self.assertRaises(Exception):f.done(cmd,r)
        self.assertTrue(f.c.state['history'][-1]['answer'])
        self.assertEqual(f.c.answer_corrections,[])
        self.assertEqual(f.c.tasks[cmd['command_id']]['status'],'running')

if __name__=='__main__':unittest.main()
