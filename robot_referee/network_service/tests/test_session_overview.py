import json,sys,unittest
from pathlib import Path
from uuid import uuid4
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'tools'))
from run_v2_boundary_acceptance import V2Lab


class SessionOverviewTests(unittest.TestCase):
 def build(self):
  lab=V2Lab();self.addCleanup(lab.close);return lab
 def finish(self,lab):
  lab.configured(0,0,enhanced=True);lab.prompt();lab.reveal_final();lab.prompt()
 def overview(self,lab):return lab.call('/api/v1/operator/modules')['data']['session_overview']
 def followup(self,lab,kind,payload):
  s=lab.state();event=dict(protocol_version='1.0',request_id=uuid4().hex,source='C',event_type='control.'+kind,game_id=s['game_id'],input_epoch=s['input_epoch'],command_id=None,payload=payload)
  return lab.call('/api/v1/events',body=event)['data']['command_id']
 def test_flags_and_ordinary_game_do_not_claim_enhanced_session(self):
  lab=self.build();operator=lab.call('/api/v1/operator/modules')['data']
  self.assertTrue(operator['configurable_rules_enabled']);self.assertTrue(operator['v2_session_enabled']);self.assertFalse(operator['motion_enabled'])
  self.assertEqual(operator['session_overview']['phase'],'no_game')
  lab.create();self.assertEqual(self.overview(lab)['phase'],'ordinary_game')
 def test_recap_and_next_confirm_transitions_preserve_final_result(self):
  lab=self.build();self.finish(lab);result=lab.state()['result']
  self.assertEqual(self.overview(lab)['phase'],'awaiting_operator')
  recap=self.followup(lab,'v2_recap',dict(text='PRIVATE_RECAP_SENTINEL'))
  self.assertEqual(self.overview(lab)['phase'],'recap_queued')
  command=lab.call('/api/v1/modules/A/commands/next','A')['data']['command']
  lab.event('A','task.accepted',{},command);self.assertEqual(self.overview(lab)['phase'],'recap_accepted')
  lab.event('A','task.started',{},command);self.assertEqual(self.overview(lab)['phase'],'recap_running')
  self.assertNotIn('PRIVATE_RECAP_SENTINEL',json.dumps(lab.call('/api/v1/operator/modules')['data']))
  lab.done(command,dict(spoken=True));self.assertEqual(self.overview(lab)['phase'],'recap_succeeded')
  self.followup(lab,'v2_next_confirm',dict(recap_command_id=recap));self.assertEqual(self.overview(lab)['phase'],'next_confirm_queued')
  listen=lab.take();self.assertEqual(self.overview(lab)['phase'],'next_confirm_running')
  p=listen['payload'];lab.done(listen,dict(intent='confirm',comparison=None,number=None,answer=None,pending_id=p['pending_id'],pending_version=p['pending_version'],question_id=p['question_id'],utterance='PRIVATE_VOICE_SENTINEL',parser='manual_mock',reason=None))
  view=self.overview(lab);self.assertEqual(view['phase'],'next_confirm_succeeded')
  self.assertNotIn('PRIVATE_VOICE_SENTINEL',json.dumps(view));self.assertNotIn('intent',view['task']);self.assertEqual(lab.state()['result'],result)
  lab.create();self.assertEqual(self.overview(lab)['phase'],'ordinary_game')
 def test_failed_and_unknown_task_do_not_look_finished_successfully(self):
  lab=self.build();self.finish(lab);self.followup(lab,'v2_recap',dict(text='synthetic recap'));command=lab.take()
  lab.event('A','task.result',dict(status='failed',result=None,error=dict(code='TTS_FAILED',message='PRIVATE_ERROR_SENTINEL')),command)
  self.assertEqual(self.overview(lab)['phase'],'recap_failed')
  self.assertNotIn('PRIVATE_ERROR_SENTINEL',json.dumps(self.overview(lab)))
  self.followup(lab,'v2_recap',dict(text='retry recap'));command=lab.take();lab.now=lab.c.deadlines[command['command_id']]+0.1;lab.c.tick()
  self.assertEqual(self.overview(lab)['phase'],'recap_unknown');self.assertEqual(lab.state()['phase'],'finished')

if __name__=='__main__':unittest.main()
