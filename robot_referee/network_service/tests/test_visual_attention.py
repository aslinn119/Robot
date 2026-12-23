import base64,json,tempfile,unittest
import test_network_player as fixtures
from network_v1.managed import ManagedCoordinator
from network_v1.transport import ProtocolError
from network_v1.visual_attention import search_allowed,marker_center,CAP_PERSON,CAP_SEARCH

class AttentionTests(unittest.TestCase):
 def build(self,mode='player_hides',person=False,search=False,caps=()):
  f=fixtures.PlayerNetworkTests('runTest');f.setUp();self.addCleanup(f.doCleanups)
  t=tempfile.TemporaryDirectory();self.addCleanup(t.cleanup);self.now=100.
  f.c=ManagedCoordinator({r:'test-'+r for r in 'ABCD'},t.name,clock=lambda:self.now,enable_robot=True,enable_motion=True,thinking_action='think_gaze' if person=='combined' else 'look_at_person' if person else 'think',enable_card_search=search)
  for role in 'ABD':
   abilities={'A':['speech.say','speech.listen'],'B':['vision.capture','registration.confirm'],'D':['strategy.decide','motion.execute']+list(caps)}[role]
   f.send(role,'module.heartbeat',dict(instance_id=f.instances[role],module_status='ready',active_command_ids=[],capabilities=abilities,runtime_mode='robot'))
  from uuid import uuid4
  f.c.create_game('C',dict(protocol_version='1.0',mode=mode,runtime_mode='robot'),uuid4().hex)
  return f
 def first_question(self,**kw):
  f=self.build(**kw);f.register();f.strategy();return f
 def motion(self,f):return f.take('D','motion')
 def settle(self,f,cmd):return f.done(cmd,dict(action=cmd['payload']['action'],executed=True,settled=True))
 def test_combined_opening(self):
  f=self.first_question(person='combined',caps=[CAP_PERSON])
  cmd=self.motion(f);cid=cmd['command_id']
  self.assertEqual(cmd['payload']['action'],'think')
  self.assertEqual(cmd['timeout_ms'],33000)
  self.assertEqual(f.c.lookup('D',cid)['opening_speech'],'queued')
  self.assertNotIn('opening_speech',f.c.lookup('C',cid))
  self.now+=1.8
  self.assertIsNone(f.c.next('A','A','main')['command'])
  self.now+=0.2
  speech=f.prompt()
  self.assertEqual(speech['payload']['sync_group_id'],cmd['payload']['sync_group_id'])
  result=f.c.lookup('D',cid)
  self.assertEqual(result['opening_speech'],'succeeded')
  self.assertNotIn(speech['payload']['text'],str(result))
  self.assertIsNone(f.c.next('A','A','main')['command'])
  f.done(cmd,dict(action='think',executed=True))
  self.assertEqual(f.prompt()['payload']['purpose'],'question')
 def test_combined_without_gaze_capability(self):
  f=self.first_question(person='combined')
  cmd=self.motion(f)
  self.assertEqual(cmd['payload']['action'],'think')
  self.assertNotIn('opening_speech',f.c.lookup('D',cmd['command_id']))
 def test_default_keeps_think(self):
  f=self.first_question(caps=[CAP_PERSON]);self.assertEqual(self.motion(f)['payload']['action'],'think')
 def test_person_gaze_requires_advertised_capability_otherwise_think(self):
  f=self.first_question(person=True);self.assertEqual(self.motion(f)['payload']['action'],'think')
 def test_person_gaze_waits_for_settled_before_first_question(self):
  f=self.first_question(person=True,caps=[CAP_PERSON]);cmd=self.motion(f);self.assertEqual(cmd['payload']['action'],'look_at_person')
  self.now+=2;f.prompt();self.assertIsNone(f.c.next('A','A','main')['command'])
  self.settle(f,cmd);question=f.prompt();self.assertEqual(question['payload']['purpose'],'question')
 def test_unsettled_success_rejected(self):
  f=self.first_question(person=True,caps=[CAP_PERSON]);cmd=self.motion(f)
  with self.assertRaises(ProtocolError):f.done(cmd,dict(action='look_at_person',executed=True,settled=False))
  self.assertEqual(f.c.tasks[cmd['command_id']]['status'],'running')
 def test_known_no_face_stopped_falls_back_to_think(self):
  f=self.first_question(person=True,caps=[CAP_PERSON]);cmd=self.motion(f)
  f.send('D','task.result',dict(status='failed',result=None,error=dict(code='NO_FACE',message='synthetic',settled=True)),cmd)
  replacement=self.motion(f);self.assertEqual(replacement['payload']['action'],'think')
  self.assertTrue(any(t.get('_after_motion')==replacement['command_id'] for t in f.c.tasks.values()))
 def test_unknown_failure_pauses_and_keeps_executor_unknown(self):
  f=self.first_question(person=True,caps=[CAP_PERSON]);cmd=self.motion(f)
  f.send('D','task.result',dict(status='failed',result=None,error=dict(code='EXECUTOR_STATE_UNKNOWN',message='synthetic',settled=False)),cmd)
  self.assertTrue(f.c.state['paused']);self.assertEqual(f.c.tasks[cmd['command_id']]['executor_state'],'unknown')
 def test_registration_search_precedes_b_capture_and_contains_no_card_value(self):
  f=self.build(mode='robot_hides',search=True,caps=[CAP_SEARCH]);self.assertIsNone(f.c.next('B','B','main')['command'])
  cmd=self.motion(f);self.assertEqual(cmd['payload']['action'],'search_card');self.assertEqual(cmd['payload']['phase'],'registration_capture')
  for field in ('value','secret','marker_id','evidence_id'):self.assertNotIn(field,cmd['payload'])
  self.settle(f,cmd);self.assertEqual(f.c.next('B','B','main')['command']['command_type'],'vision.capture')
 def test_reveal_search_only_after_final_guess_locked(self):
  f=self.build(search=True,caps=[CAP_SEARCH]);f.register();f.strategy('final_submit',7);f.prompt();f.utter('confirm')
  self.assertEqual(f.c.state['final_submission'],7);cmd=self.motion(f);self.assertEqual(cmd['payload']['phase'],'reveal_capture')
  self.assertIsNone(f.c.next('B','B','main')['command']);self.settle(f,cmd)
  self.assertEqual(f.c.next('B','B','main')['command']['payload']['purpose'],'reveal')
 def test_missing_search_capability_keeps_original_capture(self):
  f=self.build(mode='robot_hides',search=True);self.assertEqual(f.c.next('B','B','main')['command']['command_type'],'vision.capture')
 def test_pause_prevents_late_search_result_from_starting_b(self):
  f=self.build(mode='robot_hides',search=True,caps=[CAP_SEARCH]);cmd=self.motion(f);f.c.control('pause');self.settle(f,cmd)
  self.assertTrue(f.c.state['paused']);self.assertIsNone(f.c.next('B','B','main')['command'])
 def test_late_unsettled_success_still_cannot_release_executor(self):
  f=self.build(mode='robot_hides',search=True,caps=[CAP_SEARCH]);cmd=self.motion(f);f.c.control('pause')
  with self.assertRaises(ProtocolError):f.done(cmd,dict(action='search_card',executed=True,settled=False))
  self.assertEqual(f.c.tasks[cmd['command_id']]['executor_state'],'busy')
 def test_known_settled_search_failure_can_fall_back_to_static_capture(self):
  f=self.build(mode='robot_hides',search=True,caps=[CAP_SEARCH]);cmd=self.motion(f)
  f.send('D','task.result',dict(status='failed',result=None,error=dict(code='NO_TARGET',message='synthetic',settled=True)),cmd)
  self.assertFalse(f.c.state['paused']);self.assertEqual(f.c.next('B','B','main')['command']['command_type'],'vision.capture')
 def test_motion_not_dispatched_while_b_is_capturing(self):
  f=self.build(mode='robot_hides');b=f.take('B')
  f.c.command('motion.execute',dict(action='nod',reason='spoken_answer',answer_id=None,sync_group_id=None))
  self.assertIsNone(f.c.next('D','D','motion')['command'])
 def test_optional_marker_center_accepted_without_leaking_to_public_state(self):
  from uuid import uuid4
  f=self.build(mode='robot_hides');cmd=f.take('B')
  e,_=f.c.upload_evidence('B',dict(protocol_version='1.0',game_id=cmd['game_id'],command_id=cmd['command_id'],input_epoch=cmd['input_epoch'],mime_type='image/jpeg',image_base64=base64.b64encode(f.jpeg).decode()),uuid4().hex)
  f.done(cmd,dict(purpose='registration',value=7,marker_id=6,consistent_frames=3,frame_seq=1,captured_at='2026-12-10T09:00:00+08:00',evidence_id=e['evidence_id'],marker_center_px=[320,240]))
  self.assertEqual(f.c.candidate['marker_center_px'],[320,240]);self.assertNotIn('marker_center_px',json.dumps(f.c.public()))
 def test_phase_policy_is_exact(self):
  for phase in ('waiting_answer','waiting_strategy','registration_confirm','reveal_confirm','finished'):
   self.assertFalse(search_allowed(dict(phase=phase,mode='player_hides',final_submission=7)))
  self.assertFalse(search_allowed(dict(phase='registration_capture',mode='player_hides')))
  self.assertFalse(search_allowed(dict(phase='reveal_capture',mode='player_hides',final_submission=None)))
  self.assertFalse(search_allowed(dict(phase='reveal_capture',mode='player_hides',final_submission=True)))
  self.assertFalse(search_allowed(dict(phase='reveal_capture',mode='player_hides',final_submission=7,paused=True)))
  self.assertTrue(search_allowed(dict(phase='registration_capture',mode='robot_hides')))
 def test_bad_pixels_rejected_and_legacy_optional_omission_works(self):
  self.assertIsNone(marker_center({}))
  for value in (None,[640,0],[-1,0],[0,480],[True,20],[float('nan'),20],[1,2,3]):
   with self.subTest(value=value),self.assertRaises(ProtocolError):marker_center({'marker_center_px':value})

 def test_search_payload_cannot_smuggle_card_value(self):
  f=self.build(mode='robot_hides',search=True,caps=[CAP_SEARCH]);count=len(f.c.tasks)
  with self.assertRaises(ProtocolError):f.c.command('motion.execute',dict(action='search_card',reason='card_search',answer_id=None,sync_group_id='a'*32,phase='registration_capture',purpose='registration',value=7))
  self.assertEqual(len(f.c.tasks),count)
 def test_search_payload_phase_must_match_authorized_state(self):
  f=self.build(mode='robot_hides',search=True,caps=[CAP_SEARCH]);count=len(f.c.tasks)
  with self.assertRaises(ProtocolError):f.c.command('motion.execute',dict(action='search_card',reason='card_search',answer_id=None,sync_group_id='a'*32,phase='reveal_capture',purpose='reveal'))
  self.assertEqual(len(f.c.tasks),count)

if __name__=='__main__':unittest.main()
