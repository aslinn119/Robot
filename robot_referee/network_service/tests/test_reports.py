import copy,csv,io,json,sys,tempfile,unittest
from pathlib import Path
from threading import Thread
from urllib.request import Request,urlopen
from urllib.error import HTTPError
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'src'))
from network_v1.reports import build_report,export_report,export_summary,csv_cell
from network_v1.managed import ManagedCoordinator
from network_v1.transport import create_server


def fixture(phase='finished',runtime='mock',outcome='guesser_win'):
    return dict(game_id='a'*32,mode='player_hides',runtime_mode=runtime,phase=phase,paused=False,
                started_at='2026-12-03T09:00:00+08:00',ended_at='2026-12-03T09:00:10+08:00',
                remaining_questions=6,history=[dict(question_id='b'*32,comparison='gt',number=5,answer=True,private='NEVER_EXPORT')],
                final_submission=7,pending=dict(kind='register',number=7),secret=7,decision_seed=999,
                token='NEVER_EXPORT',image_base64='NEVER_EXPORT',evidence_id='NEVER_EXPORT',
                result=dict(outcome=outcome,reason_code='CORRECT_GUESS' if outcome=='guesser_win' else 'USER_EXIT',revealed_number=7,lie_count=0,lie_rounds=[],private='NEVER_EXPORT'))


class ReportTests(unittest.TestCase):
    def test_all_formats_whitelist_only(self):
        source=fixture();before=copy.deepcopy(source)
        for kind in ('json','csv','md'):
            raw,_=export_report(source,kind)
            text=raw.decode('utf-8-sig')
            self.assertNotIn('NEVER_EXPORT',text)
            for private in ('decision_seed','image_base64','evidence_id','"token"','"secret"'):
                self.assertNotIn(private,text)
        self.assertEqual(source,before)

    def test_before_end_hides_result_even_if_source_contains_it(self):
        report=build_report(fixture('waiting_answer'))
        self.assertIsNone(report['result'])
        self.assertIsNone(report['game']['ended_at'])
        self.assertIsNone(report['summary']['duration_seconds'])
        self.assertEqual(report['summary']['category'],'active')
        self.assertNotIn('pending',report)

    def test_duration_and_counts(self):
        report=build_report(fixture())
        self.assertEqual(report['summary']['duration_seconds'],10.)
        self.assertEqual(report['summary']['confirmed_question_count'],1)
        self.assertEqual(report['summary']['remaining_questions'],6)

    def test_invalid_timestamps_not_fabricated(self):
        state=fixture();state['started_at']='not recorded'
        self.assertIsNone(build_report(state)['summary']['duration_seconds'])
        state=fixture();state['ended_at']='2026-12-03T08:59:00+08:00'
        self.assertIsNone(build_report(state)['summary']['duration_seconds'])

    def test_robot_record_is_not_hardware_certification(self):
        report=build_report(fixture(runtime='robot'))
        self.assertEqual(report['game']['runtime_mode'],'robot')
        self.assertEqual(report['hardware_validation'],'not_assessed')
        self.assertIn('人工硬件验收',report['verification_notice'])

    def test_abnormal_categories_are_separate(self):
        for outcome in ('invalid','exited','interrupted'):
            self.assertEqual(build_report(fixture(outcome=outcome))['summary']['category'],outcome)

    def test_csv_works_with_excel_and_zero_questions(self):
        state=fixture();state['history']=[]
        raw,_=export_report(state,'csv')
        self.assertTrue(raw.startswith(b'\xef\xbb\xbf'))
        rows=list(csv.DictReader(io.StringIO(raw.decode('utf-8-sig'))))
        self.assertEqual(len(rows),1)
        self.assertEqual(rows[0]['已确认提问数'],'0')
        self.assertEqual(rows[0]['轮次'],'')

    def test_formula_guard(self):
        for value in ('=HYPERLINK("bad")',' +SUM(1,2)','-cmd','@cmd'):
            self.assertTrue(csv_cell(value).startswith("'"))
        self.assertEqual(csv_cell(7),7)

    def test_summary_keeps_mock_robot_and_exit_separate(self):
        raw,_=export_summary([fixture(),fixture(runtime='robot',outcome='exited')])
        rows=list(csv.DictReader(io.StringIO(raw.decode('utf-8-sig'))))
        self.assertEqual([r['运行模式'] for r in rows],['mock','robot'])
        self.assertEqual([r['结束分类'] for r in rows],['normal','exited'])


class ReportHttpTests(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory();self.addCleanup(temp.cleanup)
        self.c=ManagedCoordinator({r:'report-secret-'+r for r in 'ABCD'},temp.name)
        self.c.state=fixture('waiting_answer')
        self.server=create_server(self.c,0)
        self.thread=Thread(target=self.server.serve_forever,daemon=True);self.thread.start()
        self.addCleanup(self.shutdown)
        self.base='http://127.0.0.1:'+str(self.server.server_port)

    def shutdown(self):self.server.shutdown();self.server.server_close();self.thread.join()

    def test_download_public_formats(self):
        for kind in ('json','csv','md'):
            with urlopen(self.base+'/api/v1/games/'+'a'*32+'/export?format='+kind,timeout=3) as response:
                self.assertEqual(response.status,200)
                self.assertIn('attachment;',response.headers['Content-Disposition'])
                self.assertEqual(response.headers['Cache-Control'],'no-store')
                raw=response.read().decode('utf-8-sig')
                self.assertNotIn('NEVER_EXPORT',raw)
                if kind=='json':self.assertIsNone(json.loads(raw)['result'])

    def test_summary_download_and_empty_summary(self):
        with urlopen(self.base+'/api/v1/games/export?format=csv&limit=20',timeout=3) as response:
            rows=list(csv.DictReader(io.StringIO(response.read().decode('utf-8-sig'))))
            self.assertEqual(len(rows),1)
        self.c.state=None
        with urlopen(self.base+'/api/v1/games/export?format=csv',timeout=3) as response:
            self.assertEqual(len(list(csv.DictReader(io.StringIO(response.read().decode('utf-8-sig'))))),0)

    def test_bad_formats_limits_and_ids(self):
        for path,expected in [('/api/v1/games/'+'a'*32+'/export?format=pdf',400),('/api/v1/games/export?limit=101',400),('/api/v1/games/export?limit=NaN',400),('/api/v1/games/invalid/export',404),('/api/v1/games/'+'c'*32+'/export',404)]:
            with self.assertRaises(HTTPError) as caught:urlopen(self.base+path,timeout=3)
            self.assertEqual(caught.exception.code,expected)

if __name__=='__main__':unittest.main()
