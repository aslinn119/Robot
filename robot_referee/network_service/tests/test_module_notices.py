import json,unittest,os,subprocess,sys
from pathlib import Path
from urllib.error import HTTPError
import test_console as fixtures

class ModuleNoticeTests(unittest.TestCase):
 def setUp(self):
  self.f=fixtures.ConsoleTests('runTest');self.f.setUp();self.addCleanup(self.f.doCleanups)
 def test_only_owner_or_c_can_read(self):
  for role,status in [(None,401),('B',403),('D',403)]:
   with self.assertRaises(HTTPError) as e:self.f.request('/api/v1/modules/A/notices',role=role)
   self.assertEqual(e.exception.code,status)
  for role in ('A','C'):
   with self.f.request('/api/v1/modules/A/notices',role=role) as r:self.assertEqual(json.load(r)['data']['module'],'A')
 def test_routing_and_private_payload_exclusion(self):
  c=self.f.c
  c.diagnostic('paused',reason='TASK_FAILED',module='A',command_id='a'*32,command_type='speech.listen',code='ASR_FAILED',private_payload='NEVER_EXPORT_THIS')
  c.diagnostic('paused',reason='TASK_TIMEOUT',module='B',command_id='b'*32,command_type='vision.capture')
  c.diagnostic('paused',reason='MODULE_OFFLINE',modules=['B','D'])
  for role,count in [('A',1),('B',2),('D',1)]:
   rows=c.module_notices(role,role)['notices'];self.assertEqual(len(rows),count);self.assertNotIn('NEVER_EXPORT_THIS',json.dumps(rows));self.assertTrue(all(r['module']==role for r in rows))
 def test_stable_notice_ids_and_current_game_only(self):
  c=self.f.c;c.diagnostic('connection_rejected',module='D',code='INSTANCE_RETIRED')
  first=c.module_notices('D','D')['notices'];self.assertEqual(first,c.module_notices('D','D')['notices'])
  c.state={'game_id':'new'};self.assertEqual(c.module_notices('D','D')['notices'],[])
 def test_terminal_watcher_receives_only_own_notice(self):
  self.f.c.diagnostic('paused',reason='TASK_FAILED',module='A',code='ASR_FAILED')
  self.f.c.diagnostic('paused',reason='TASK_FAILED',module='B',code='B_ONLY_FAILURE')
  tool=Path(__file__).resolve().parents[1]/'tools/watch_module_notices.py'
  env=dict(os.environ,ROBAN_TOKEN_A='secret-console-A')
  result=subprocess.run([sys.executable,str(tool),'--module','A','--server',self.f.base,'--once'],env=env,capture_output=True,timeout=8)
  text=result.stdout.decode('utf-8',errors='replace')
  self.assertEqual(result.returncode,0);self.assertIn('ASR_FAILED',text);self.assertNotIn('B_ONLY_FAILURE',text);self.assertNotIn('secret-console-A',text)

 def test_differences_available_only_for_target_module(self):
  c=self.f.c;c.diagnostic('result_rejected',module='A',code='STALE_INPUT',differences=[dict(field='result.question_id',expected='a'*32,actual=None)])
  self.assertEqual(c.module_notices('A','A')['notices'][0]['differences'][0]['actual'],None)
  self.assertEqual(c.module_notices('B','B')['notices'],[])

if __name__=='__main__':unittest.main()
