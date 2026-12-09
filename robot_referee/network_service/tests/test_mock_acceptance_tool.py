import contextlib,importlib.util,io,json,sys,tempfile,unittest
from pathlib import Path
from unittest.mock import patch

class MockAcceptanceToolTests(unittest.TestCase):
 def run_report(self,passed):
  tool=Path(__file__).resolve().parents[1]/'tools/run_mock_acceptance.py'
  spec=importlib.util.spec_from_file_location('independent_acceptance_tool',tool);m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)
  tokens=[];original=m.Lab
  def lab():
   obj=original();tokens.extend(obj.tokens.values());self.assertTrue(obj.base.startswith('http://127.0.0.1:'));self.assertNotEqual(obj.server.server_port,8780);return obj
  def scenario(l):l.check(passed,'synthetic expected condition')
  with tempfile.TemporaryDirectory() as out:
   with patch.object(m,'Lab',lab),patch.object(m,'CASES',[('fixture','Fixture case',scenario)]),patch.object(sys,'argv',['run_mock_acceptance.py','--output',out]),contextlib.redirect_stdout(io.StringIO()):code=m.main()
   raw=(Path(out)/'report.json').read_text(encoding='utf-8');report=json.loads(raw)
   self.assertTrue((Path(out)/'report.md').exists())
   for token in tokens:self.assertNotIn(token,raw)
  self.assertFalse(report['hardware_verified']);self.assertFalse(report['asr_verified']);self.assertEqual(report['validation'],'SIMULATED_SOFTWARE_ONLY')
  self.assertEqual(len(report['revision']['source_sha256']),64)
  self.assertEqual(report['cases'][0]['check_results'][0]['actual'],passed)
  return code,report
 def test_passing_report_is_explicitly_simulated(self):
  code,r=self.run_report(True);self.assertEqual(code,0);self.assertEqual(r['summary']['passed'],1)
 def test_failed_check_still_writes_reports_and_returns_failure(self):
  code,r=self.run_report(False);self.assertEqual(code,1);self.assertEqual(r['summary']['failed'],1);self.assertIn('AssertionError',r['cases'][0]['error'])

if __name__=='__main__':unittest.main()
