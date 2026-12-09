import importlib.util,json,unittest
from pathlib import Path
spec=importlib.util.spec_from_file_location('real_acceptance',Path(__file__).resolve().parents[1]/'tools/export_real_acceptance.py');m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)

def state(gid,mode='robot',phase='finished',outcome='guesser_win'):
 return dict(game_id=gid,mode='player_hides',runtime_mode=mode,phase=phase,history=[dict(answer=True)],started_at='2026-12-05T12:00:00+08:00',ended_at='2026-12-05T12:01:00+08:00',secret='PRIVATE_SECRET',result=dict(outcome=outcome,reason_code='CORRECT_GUESS',lie_count=0,utterance='PRIVATE_UTTERANCE'))
class RealAcceptanceTests(unittest.TestCase):
 def test_mock_active_exited_do_not_become_real_normal_completions(self):
  d=dict(archives={'real':state('real'),'mock':state('mock','mock'),'exit':state('exit',outcome='exited')},current={'state':state('active',phase='waiting_answer')})
  r=m.summarize(d);self.assertEqual(r['summary']['robot_normal_completions'],1);self.assertEqual(r['summary']['mock_records'],1)
  active=next(x for x in r['games'] if x['game_id']=='active');self.assertIsNone(active['outcome']);self.assertIsNone(active['ended_at'])
  self.assertNotIn('PRIVATE_SECRET',json.dumps(r));self.assertNotIn('PRIVATE_UTTERANCE',json.dumps(r))
 def test_old_epoch_motion_not_counted_as_applied(self):
  events=[dict(game_id='g',kind='task.result',command_type='motion.execute',command_id='one',status='succeeded',disposition='ignored_for_game')]*2
  r=m.summarize(dict(archives={'g':state('g')},diagnostic_events=events))['games'][0]
  self.assertEqual(r['motion_success_applied'],0);self.assertEqual(r['motion_success_ignored'],1);self.assertFalse(r['physical_motion_verified'])
 def test_missing_diagnostics_and_invalid_duration_remain_unknown(self):
  s=state('g');s['ended_at']='invalid';r=m.summarize(dict(archives={'g':s}))['games'][0]
  self.assertIsNone(r['pauses']);self.assertIsNone(r['duration_seconds'])
if __name__=='__main__':unittest.main()
