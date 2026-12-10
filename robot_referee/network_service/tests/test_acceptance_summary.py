import copy,json,unittest
from uuid import uuid4
import test_motion_degradation as motion
import test_listen_recovery as listen
from test_reports import fixture
from network_v1.reports import build_report,export_report


class AcceptanceSummaryTests(unittest.TestCase):
    def test_pause_counter_and_old_terminal_do_not_count_twice(self):
        f=listen.ListenRecoveryTests('runTest');f.setUp();self.addCleanup(f.doCleanups)
        f.c.control('pause');f.fail(f.listen,'CANCELLED');f.c.control('resume')
        self.assertEqual(f.c.public()['acceptance']['pause_count'],1)
        f.c.control('pause')
        self.assertEqual(f.c.public()['acceptance']['pause_count'],2)

    def test_finished_pending_motion_updates_archive_after_failed_terminal(self):
        t=motion.MotionDegradationTests('runTest');f=t.build();self.addCleanup(t.doCleanups)
        # First thinking motion has not run yet; finish cancels it and queues the result action.
        f.c.finish('guesser_win','CORRECT_GUESS',7)
        self.assertEqual(f.c.public()['acceptance']['motion_status'],'pending')
        command=f.take('D','motion')
        payload=dict(status='failed',result=None,error=dict(code='ACTION_FAILED',message='synthetic'))
        f.send('D','task.result',payload,command)
        current=f.c.public()['acceptance']
        self.assertEqual(current['motion_failed_count'],1)
        self.assertTrue(current['motion_ever_degraded'])
        self.assertEqual(f.c.archives[f.c.state['game_id']]['acceptance'],current)
        f.send('D','task.result',payload,command)
        self.assertEqual(f.c.public()['acceptance']['motion_failed_count'],1)

    def test_old_records_not_filled_with_success_or_zero(self):
        state=fixture();self.assertIsNone(build_report(state)['summary']['acceptance'])

    def test_report_summary_is_whitelisted(self):
        state=fixture();state['acceptance']=dict(version=1,pause_count=2,motion_status='degraded',motion_failed_count=1,motion_success_count=0,motion_unknown_count=0,motion_pending_count=0,motion_cancelled_count=0,motion_ever_degraded=True,token='NEVER_EXPORT',private_value='NEVER_EXPORT')
        self.assertEqual(build_report(state)['summary']['acceptance']['pause_count'],2)
        for format in ('json','md','csv'):
            raw,_=export_report(state,format);self.assertNotIn('NEVER_EXPORT',raw.decode('utf-8-sig'))

if __name__=='__main__':unittest.main()
