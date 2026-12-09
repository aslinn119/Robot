import json,tempfile,unittest
from pathlib import Path
from uuid import uuid4
import test_listen_recovery as fixtures
from network_v1.managed import ManagedCoordinator
from network_v1.transport import ProtocolError

class ReconnectTests(unittest.TestCase):
 def setUp(self):
  t=tempfile.TemporaryDirectory();self.addCleanup(t.cleanup);self.now=100
  self.c=ManagedCoordinator({r:'reconnect-'+r for r in 'ABCD'},t.name,clock=lambda:self.now)
 def beat(self,role,instance,active=None,status='ready',rid=None):
  caps={'A':['speech.say','speech.listen'],'B':['vision.capture','registration.confirm'],'D':['strategy.decide']}[role]
  e=dict(protocol_version='1.0',request_id=rid or uuid4().hex,source=role,event_type='module.heartbeat',game_id=None,input_epoch=None,command_id=None,payload=dict(instance_id=instance,module_status=status,active_command_ids=active or [],capabilities=caps,runtime_mode='mock'))
  return self.c.event(role,e,instance)
 def test_offline_idle_roles_rebind_between_games(self):
  for role in 'ABD':
   old,new=uuid4().hex,uuid4().hex;self.beat(role,old);self.now+=7;self.beat(role,new)
   self.assertEqual(self.c.modules[role]['instance'],new)
   with self.assertRaises(ProtocolError):self.beat(role,old)
 def test_online_role_cannot_be_replaced(self):
  old=uuid4().hex;self.beat('D',old)
  with self.assertRaises(ProtocolError):self.beat('D',uuid4().hex)
  self.assertEqual(self.c.modules['D']['instance'],old)
 def test_new_busy_instance_cannot_replace(self):
  old=uuid4().hex;self.beat('D',old);self.now+=7
  with self.assertRaises(ProtocolError):self.beat('D',uuid4().hex,status='busy')
 def test_active_game_cannot_rebind_even_when_paused(self):
  old=uuid4().hex;self.beat('D',old);self.c.create_game('C',dict(protocol_version='1.0',mode='player_hides',runtime_mode='mock'),uuid4().hex);self.now+=7
  with self.assertRaises(ProtocolError):self.beat('D',uuid4().hex)
  self.assertEqual(self.c.modules['D']['instance'],old)
 def test_unknown_task_blocks_takeover(self):
  old=uuid4().hex;self.beat('D',old);cid=uuid4().hex
  self.c.tasks[cid]=dict(command=dict(target='D'),status='expired',executor_state='unknown')
  self.now+=7
  with self.assertRaises(ProtocolError):self.beat('D',uuid4().hex)
 def test_bad_heartbeat_cannot_retire_old_instance(self):
  old=uuid4().hex;self.beat('D',old);self.now+=7
  with self.assertRaises(ProtocolError):self.beat('D',uuid4().hex,status='not-valid')
  self.assertEqual(self.c.modules['D']['instance'],old);self.assertNotIn(old,self.c.retired_instances.get('D',[]))

class CleanupTests(unittest.TestCase):
 def test_finish_requests_stop_and_accepts_late_terminal_without_replay(self):
  f=fixtures.ListenRecoveryTests('runTest');f.setUp();self.addCleanup(f.doCleanups)
  cmd=f.listen;f.c.control('exit')
  self.assertTrue(f.c.tasks[cmd['command_id']]['cancel_requested'])
  self.assertEqual(f.c.tasks[cmd['command_id']]['executor_state'],'busy')
  f.fail(cmd,'CANCELLED')
  self.assertEqual(f.c.tasks[cmd['command_id']]['executor_state'],'idle')
  self.assertEqual(f.c.state['phase'],'finished');self.assertEqual(f.c.state['remaining_questions'],7)
  f.beat();f.c.create_game('C',dict(protocol_version='1.0',mode='player_hides',runtime_mode='mock'),uuid4().hex)
  self.assertEqual(f.c.state['phase'],'waiting_strategy')
 def test_normal_finish_cancels_queued_old_work_but_keeps_result_speech(self):
  f=fixtures.ListenRecoveryTests('runTest');f.setUp();self.addCleanup(f.doCleanups)
  extra=f.c.command('strategy.decide',dict(purpose='guess_next'))
  f.c.finish('exited','UNVERIFIED',None)
  self.assertEqual(f.c.tasks[extra]['status'],'cancelled')
  queued=[t['command'] for t in f.c.tasks.values() if t['status']=='queued']
  self.assertEqual(len(queued),1);self.assertEqual(queued[0]['payload']['purpose'],'result')

class FoldedConsoleTests(unittest.TestCase):
 def test_timeline_is_native_details_closed_by_default(self):
  from html.parser import HTMLParser
  class Parser(HTMLParser):
   def handle_starttag(self,tag,attrs):
    a=dict(attrs)
    if a.get('id')=='diagnostic-panel':self.panel=(tag,a)
  parser=Parser();parser.feed((Path(__file__).resolve().parents[1]/'web/console/index.html').read_text(encoding='utf-8'))
  self.assertEqual(parser.panel[0],'details');self.assertNotIn('open',parser.panel[1])

if __name__=='__main__':unittest.main()
