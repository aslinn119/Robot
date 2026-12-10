import unittest
import test_listen_recovery as fixtures
class RevealRecoveryTests(unittest.TestCase):
 def setUp(self):
  self.f=fixtures.ListenRecoveryTests('runTest');self.f.setUp();self.addCleanup(self.f.doCleanups)
 def test_capture_window_and_terminal_margin(self):
  f=self.f;f.c.capture('reveal');b='b'*32;f.ids['B']=b
  f.event('B','module.heartbeat',dict(instance_id=b,module_status='ready',active_command_ids=[],capabilities=['vision.capture','registration.confirm'],runtime_mode='mock'))
  cmd=f.take('B');self.assertEqual(cmd['timeout_ms'],45000)
  self.assertEqual(f.c.deadlines[cmd['command_id']]-f.now,50.)
  f.event('B','task.result',dict(status='failed',result=None,error=dict(code='NO_CARD',message='NO_CARD')),cmd)
  pause=[r for r in f.c.diagnostic_events if r['kind']=='paused'][-1]
  self.assertEqual(pause['module'],'B');self.assertEqual(pause['code'],'NO_CARD')
 def test_private_confirmation_window_and_terminal_margin(self):
  f=self.f;b='b'*32;f.ids['B']=b
  f.event('B','module.heartbeat',dict(instance_id=b,module_status='ready',active_command_ids=[],capabilities=['vision.capture','registration.confirm'],runtime_mode='mock'))
  f.c.command('registration.confirm',dict(candidate_id='c'*32,candidate_version=1,value=7,evidence_id='e'*32))
  cmd=f.take('B');self.assertEqual(cmd['timeout_ms'],60000)
  self.assertEqual(f.c.deadlines[cmd['command_id']]-f.now,65.)
 def test_paused_unsupported_explains_reveal_instead_of_generic_repeat(self):
  f=self.f;f.c.state['phase']='reveal_capture';f.c.control('pause');f.fail(f.listen,'CANCELLED');f.c.command('speech.listen',dict(allowed_intents=['resume','exit','help'],pending_id=None,pending_version=None,question_id=None,max_listen_ms=30000));cmd=f.take();p=cmd['payload']
  f.done(cmd,dict(intent='unsupported',comparison=None,number=None,answer=None,pending_id=p['pending_id'],pending_version=p['pending_version'],question_id=p['question_id'],utterance='yes',parser='rule',reason='unsupported'))
  speech=f.take();text=speech['payload']['text'];self.assertIn('摄像头',text);self.assertIn('说是或不是不会恢复',text)
  self.assertTrue(f.c.state['paused']);self.assertEqual(f.c.state['remaining_questions'],7)
if __name__=='__main__':unittest.main()
