import unittest
import test_listen_recovery as fixtures

class ResumeFlowTests(unittest.TestCase):
 def setUp(self):
  self.f=fixtures.ListenRecoveryTests('runTest');self.f.setUp();self.addCleanup(self.f.doCleanups)
 def paused_listener(self):
  f=self.f;f.c.control('pause');f.fail(f.listen,'CANCELLED');return f.take()
 def test_explicit_resume_stops_pause_listener_then_resumes(self):
  f=self.f;control=self.paused_listener();epoch=f.c.state['input_epoch']
  f.c.control('resume')
  self.assertTrue(f.c.state['paused']);self.assertTrue(f.c.state['resume_requested'])
  self.assertTrue(f.c.tasks[control['command_id']]['cancel_requested'])
  self.assertEqual(f.c.tasks[control['command_id']]['executor_state'],'busy')
  f.fail(control,'CANCELLED');f.c.tick()
  self.assertFalse(f.c.state['paused']);self.assertEqual(f.c.state['input_epoch'],epoch+1);self.assertEqual(f.c.state['remaining_questions'],7)
 def test_cancel_waiting_resume_keeps_pause(self):
  f=self.f;control=self.paused_listener();f.c.control('resume');f.c.control('pause');f.fail(control,'CANCELLED');f.c.tick()
  self.assertTrue(f.c.state['paused']);self.assertFalse(f.c.state.get('resume_requested'))
 def test_unknown_terminal_never_forced_idle(self):
  f=self.f;control=self.paused_listener();f.c.control('resume');f.now=f.c.deadlines[control['command_id']]+.1;f.c.tick()
  self.assertTrue(f.c.state['paused']);self.assertFalse(f.c.state.get('resume_requested'));self.assertEqual(f.c.tasks[control['command_id']]['executor_state'],'unknown')


class RobotHeartbeatResumeTests(unittest.TestCase):
 def test_resume_waits_for_busy_heartbeat_to_clear_after_terminal(self):
  import test_managed as managed
  from uuid import uuid4
  f=managed.ManagedTests('runTest');f.setUp();self.addCleanup(f.doCleanups);f.create()
  cmd=f.c.next('A','A','main')['command']
  for kind in ('task.accepted','task.started'):f.c.event('A',f.envelope('A',kind,{},cmd),f.ids['A'])
  f.heartbeat('A',status='busy',active=[cmd['command_id']]);f.c.control('pause');f.c.control('resume')
  f.c.event('A',f.envelope('A','task.result',dict(status='cancelled',result=None,error=dict(code='CANCELLED',message='synthetic')),cmd),f.ids['A'])
  f.c.tick();self.assertTrue(f.c.state['paused']);self.assertTrue(f.c.state['resume_requested'])
  f.heartbeat('A');f.c.tick();self.assertFalse(f.c.state['paused'])

class MotionResumeTests(unittest.TestCase):
 def test_running_motion_waits_for_real_terminal(self):
  f=fixtures.ListenRecoveryTests('runTest');f.setUp();self.addCleanup(f.doCleanups)
  f.c.command('motion.execute',dict(action='nod',reason='spoken_answer',answer_id=None,sync_group_id=None));motion=f.take('D','motion')
  f.c.control('pause');f.fail(f.listen,'CANCELLED');f.c.control('resume');f.c.tick()
  self.assertTrue(f.c.state['paused']);self.assertTrue(f.c.tasks[motion['command_id']]['cancel_requested']);self.assertEqual(f.c.tasks[motion['command_id']]['executor_state'],'busy')
  f.fail(motion,'CANCELLED');f.c.tick();self.assertFalse(f.c.state['paused'])
 def test_unknown_motion_blocks_resume_instead_of_faking_success(self):
  from network_v1.transport import ProtocolError
  f=fixtures.ListenRecoveryTests('runTest');f.setUp();self.addCleanup(f.doCleanups)
  f.c.command('motion.execute',dict(action='nod',reason='spoken_answer',answer_id=None,sync_group_id=None));motion=f.take('D','motion')
  f.c.control('pause');f.fail(f.listen,'CANCELLED')
  t=f.c.tasks[motion['command_id']];t.update(status='expired',executor_state='unknown')
  with self.assertRaises(ProtocolError):f.c.control('resume')
  self.assertEqual(t['executor_state'],'unknown');self.assertTrue(f.c.state['paused'])

if __name__=='__main__':unittest.main()
