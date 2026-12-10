import unittest
import test_listen_recovery as fixtures
class PauseQuietTests(unittest.TestCase):
 def test_pause_does_not_start_new_a_control_recording(self):
  f=fixtures.ListenRecoveryTests('runTest');f.setUp();self.addCleanup(f.doCleanups)
  before=len([t for t in f.c.tasks.values() if t['command']['target']=='A'])
  f.c.control('pause')
  self.assertEqual(len([t for t in f.c.tasks.values() if t['command']['target']=='A']),before)
  f.fail(f.listen,'CANCELLED')
  self.assertIsNone(f.c.next('A','A','main')['command'])
  self.assertTrue(f.c.state['paused'])

class PauseCauseTests(unittest.TestCase):
 def test_b_failure_remains_root_cause_without_new_a_task(self):
  f=fixtures.ListenRecoveryTests('runTest');f.setUp();self.addCleanup(f.doCleanups)
  f.ids['B']='b'*32
  f.event('B','module.heartbeat',dict(instance_id=f.ids['B'],module_status='ready',active_command_ids=[],capabilities=['vision.capture','registration.confirm'],runtime_mode='mock'))
  f.c.command('registration.confirm',dict(candidate_id='c'*32,candidate_version=1,value=7,evidence_id='e'*32))
  cmd=f.take('B');before=sum(t['command']['target']=='A' for t in f.c.tasks.values())
  f.fail(cmd,'CAPABILITY_UNAVAILABLE')
  pause=[x for x in f.c.diagnostic_events if x['kind']=='paused'][-1]
  self.assertEqual((pause['module'],pause['code']),('B','CAPABILITY_UNAVAILABLE'))
  self.assertEqual(sum(t['command']['target']=='A' for t in f.c.tasks.values()),before)

if __name__=='__main__':unittest.main()
