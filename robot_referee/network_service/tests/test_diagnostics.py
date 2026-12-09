import json,unittest
from unittest.mock import patch
from urllib.error import HTTPError
from uuid import uuid4
import test_listen_recovery as fixtures
import test_console as httpfixtures
from network_v1.transport import ProtocolError
from network_v1.managed import ManagedCoordinator

class DiagnosticTests(unittest.TestCase):
 def setUp(self):
  self.f=fixtures.ListenRecoveryTests('runTest');self.f.setUp();self.addCleanup(self.f.doCleanups)
 def test_timeout_origin_and_running_state_not_faked(self):
  f=self.f;f.now=f.c.deadlines[f.listen['command_id']]+.1;f.c.tick()
  pause=[r for r in f.c.diagnostic_events if r['kind']=='paused'][-1]
  self.assertEqual(pause['reason'],'TASK_TIMEOUT');self.assertEqual(pause['command_id'],f.listen['command_id'])
  self.assertEqual(f.c.tasks[f.listen['command_id']]['executor_state'],'unknown')
 def test_failure_origin_and_manual_pause(self):
  f=self.f;f.fail(f.listen,'TTS_FAILED')
  self.assertEqual([r for r in f.c.diagnostic_events if r['kind']=='paused'][-1]['code'],'TTS_FAILED')
 def test_offline_origin(self):
  f=self.f;f.now+=7;f.c.tick()
  row=[r for r in f.c.diagnostic_events if r['kind']=='paused'][-1]
  self.assertEqual(row['reason'],'MODULE_OFFLINE');self.assertIn('A',row['modules'])
 def test_rejected_binding_audit_does_not_accept_task_or_leak_text(self):
  f=self.f;p=f.listen['payload'];r=dict(intent='unsupported',comparison=None,number=None,answer=None,pending_id=None,pending_version=None,question_id=None,utterance='PRIVATE_TEXT_987',parser='rule',reason='unsupported')
  e=dict(protocol_version='1.0',request_id=uuid4().hex,game_id=f.listen['game_id'],input_epoch=f.listen['input_epoch'],source='A',command_id=f.listen['command_id'],event_type='task.result',payload=dict(status='success',result=r,error=None))
  for _ in range(2):
   with self.assertRaises(ProtocolError):f.c.event('A',e,f.ids['A'])
  rows=[x for x in f.c.diagnostic_events if x['kind']=='result_rejected'];self.assertEqual(len(rows),1)
  self.assertEqual(rows[0]['differences'][0]['field'],'result.question_id')
  self.assertEqual(f.c.tasks[f.listen['command_id']]['status'],'running')
  out=f.c.operator_diagnostics('C');self.assertNotIn('PRIVATE_TEXT_987',json.dumps(out));self.assertNotIn('listen-test-',json.dumps(out))
  saved=json.loads(f.c.path.read_text(encoding='utf-8'));self.assertEqual(saved['diagnostic_events'][-1],rows[-1])
 def test_outer_epoch_difference_is_reported(self):
  f=self.f;cmd=dict(f.listen,input_epoch=99)
  with self.assertRaises(ProtocolError):f.fail(cmd,'TIMEOUT')
  row=f.c.diagnostic_events[-1];self.assertEqual(row['differences'][0],dict(field='input_epoch',expected=f.listen['input_epoch'],actual=99))
 def test_journal_failure_rolls_back_reason(self):
  f=self.f;n=len(f.c.diagnostic_events)
  with patch('network_v1.durable.os.replace',side_effect=OSError('disk')):
   with self.assertRaises(ProtocolError):f.fail(f.listen,'TTS_FAILED')
  self.assertEqual(len(f.c.diagnostic_events),n);self.assertFalse(f.c.state['paused'])
 def test_bounded_history_and_permissions(self):
  f=self.f
  for i in range(2005):f.c.diagnostic('resume')
  self.assertEqual(len(f.c.diagnostic_events),2000);self.assertEqual(len(f.c.operator_diagnostics('C')['events']),200)
  with self.assertRaises(ProtocolError):f.c.operator_diagnostics('A')
 def test_restart_retains_audit(self):
  f=self.f;f.c._transaction(lambda:f.c.control('pause'))
  restarted=ManagedCoordinator({r:'listen-test-'+r for r in 'ABCD'},f.temp.name)
  self.assertTrue(any(r['kind']=='paused' for r in restarted.diagnostic_events))

class DiagnosticHttpTests(unittest.TestCase):
 def test_c_only_endpoint(self):
  f=httpfixtures.ConsoleTests('runTest');f.setUp();self.addCleanup(f.doCleanups)
  for role,status in [(None,401),('A',403)]:
   with self.assertRaises(HTTPError) as e:f.request('/api/v1/operator/diagnostics',role=role)
   self.assertEqual(e.exception.code,status)
  with f.request('/api/v1/operator/diagnostics',role='C') as r:
   self.assertEqual(json.load(r)['data']['format_version'],1)

if __name__=='__main__':unittest.main()
