"""Reproduce real NO_SPEECH -> paused listen -> unreleased executor incident."""
import sys,tempfile,unittest
from unittest.mock import patch
from pathlib import Path
from uuid import uuid4
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'src'))
from network_v1.managed import ManagedCoordinator


class ListenRecoveryTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.now=100.
        self.c=ManagedCoordinator({r:'listen-test-'+r for r in 'ABCD'},self.temp.name,clock=lambda:self.now)
        self.ids={r:uuid4().hex for r in 'AD'}
        self.beat()
        self.c.create_game('C',dict(protocol_version='1.0',mode='player_hides',runtime_mode='mock'),uuid4().hex)
        cmd=self.take();self.done(cmd,{'spoken':True})
        cmd=self.take('D','strategy')
        self.done(cmd,dict(decision='question',comparison='gt',number=5,answer=None,lie_applied=None,candidates=list(range(1,11)),certainty='not_final'))
        cmd=self.take();self.done(cmd,{'spoken':True})
        self.listen=self.take()

    def event(self,role,kind,payload,cmd=None):
        e=dict(protocol_version='1.0',request_id=uuid4().hex,game_id=cmd['game_id'] if cmd else None,input_epoch=cmd['input_epoch'] if cmd else None,source=role,command_id=cmd['command_id'] if cmd else None,event_type=kind,payload=payload)
        return self.c.event(role,e,self.ids.get(role,''))

    def beat(self):
        for r in 'AD':
            self.event(r,'module.heartbeat',dict(instance_id=self.ids[r],module_status='ready',active_command_ids=[],capabilities=['speech.say','speech.listen'] if r=='A' else ['strategy.decide'],runtime_mode='mock'))

    def take(self,role='A',lane='main'):
        cmd=self.c.next(role,role,lane)['command'];self.assertIsNotNone(cmd)
        self.event(role,'task.accepted',{},cmd);self.event(role,'task.started',{},cmd)
        return cmd

    def done(self,cmd,result):return self.event(cmd['target'],'task.result',dict(status='success',result=result,error=None),cmd)
    def fail(self,cmd,code):return self.event(cmd['target'],'task.result',dict(status='failed',result=None,error=dict(code=code,message='test failure')),cmd)

    def test_first_silence_reprompts_without_pausing_or_counting(self):
        q=self.c.public()['locked_question']
        self.fail(self.listen,'NO_SPEECH')
        self.assertFalse(self.c.public()['paused'])
        self.assertEqual(self.c.public()['remaining_questions'],7)
        self.assertEqual(self.c.public()['locked_question'],q)
        cmd=self.take();self.assertEqual(cmd['command_type'],'speech.say');self.done(cmd,{'spoken':True})
        nxt=self.take();self.assertEqual(nxt['payload']['question_id'],q['question_id'])

    def test_paused_window_late_failure_releases_executor(self):
        self.c.control('pause')
        self.done(self.listen,dict(intent='answer',comparison=None,number=None,answer=True,pending_id=None,pending_version=None,question_id=self.listen['payload']['question_id'],utterance='late',parser='rule',reason=None))
        control=self.take()
        self.now=self.c.deadlines[control['command_id']]+0.1
        self.c.tick()
        self.assertEqual(self.c.tasks[control['command_id']]['executor_state'],'unknown')
        self.fail(control,'TIMEOUT')
        self.assertEqual(self.c.tasks[control['command_id']]['executor_state'],'idle')
        self.assertTrue(self.c.state['paused'])
        self.c.control('exit');self.beat()
        self.c.create_game('C',dict(protocol_version='1.0',mode='player_hides',runtime_mode='mock'),uuid4().hex)

    def test_listen_has_completion_margin(self):
        self.assertEqual(self.listen['payload']['max_listen_ms'],30000)
        self.assertEqual(self.listen['timeout_ms'],35000)

    def test_silence_retries_are_bounded(self):
        cmd=self.listen
        for attempt in range(3):
            self.fail(cmd,'NO_SPEECH')
            self.assertEqual(self.c.public()['remaining_questions'],7)
            if attempt<2:
                self.assertFalse(self.c.state['paused'])
                prompt=self.take();self.done(prompt,{'spoken':True});cmd=self.take()
        self.assertTrue(self.c.state['paused'])
        paused=self.take()
        self.fail(paused,'NO_SPEECH')
        self.assertTrue(self.c.state['paused'])
        self.assertIsNone(self.c.next('A','A','main')['command'])
        self.assertFalse(any(t['executor_state']=='unknown' for t in self.c.tasks.values()))
        self.c.control('resume')
        self.assertEqual(self.c.listen_failures,0)

    def test_valid_response_resets_silence_counter(self):
        self.fail(self.listen,'NO_SPEECH')
        prompt=self.take();self.done(prompt,{'spoken':True});cmd=self.take();p=cmd['payload']
        self.done(cmd,dict(intent='answer',comparison=None,number=None,answer=True,pending_id=p['pending_id'],pending_version=p['pending_version'],question_id=p['question_id'],utterance='yes',parser='rule',reason=None))
        self.assertEqual(self.c.listen_failures,0)
        self.assertEqual(self.c.state['remaining_questions'],7)
        self.assertEqual(self.c.state['pending']['kind'],'answer')

    def test_retry_and_terminal_ack_roll_back_if_journal_fails(self):
        with patch('network_v1.durable.os.replace',side_effect=OSError('disk')):
            with self.assertRaises(Exception):self.fail(self.listen,'NO_SPEECH')
        self.assertEqual(self.c.listen_failures,0)
        self.assertEqual(self.c.tasks[self.listen['command_id']]['status'],'running')
        self.fail(self.listen,'NO_SPEECH')
        self.assertEqual(self.c.listen_failures,1)

    def test_blocker_query_identifies_module_without_payload(self):
        self.c.control('pause')
        blocks=self.c.operator_modules('C')['blocking_tasks']
        self.assertEqual(blocks[0]['target'],'A')
        self.assertEqual(blocks[0]['command_type'],'speech.listen')
        self.assertNotIn('payload',blocks[0])

if __name__=='__main__':unittest.main()
