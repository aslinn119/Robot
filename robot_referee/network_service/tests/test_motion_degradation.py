import unittest
from uuid import uuid4
import test_visual_attention as visual
from network_v1.transport import ProtocolError


class MotionDegradationTests(unittest.TestCase):
    def build(self):
        fixture=visual.AttentionTests('runTest');f=fixture.first_question();self.addCleanup(fixture.doCleanups)
        return f

    def fail_motion(self,f,code='ACTION_FAILED',settled=None):
        command=f.take('D','motion')
        error=dict(code=code,message='synthetic')
        if settled is not None:error['settled']=settled
        f.send('D','task.result',dict(status='failed',result=None,error=error),command)
        return command

    def reenable(self,f,**changes):
        event=dict(protocol_version='1.0',request_id=uuid4().hex,source='C',event_type='control.motion_reenable',game_id=f.c.state['game_id'],input_epoch=f.c.state['input_epoch'],command_id=None,payload=dict(module_instance_id=f.instances['D'],failed_command_id=f.c.state['motion_degraded']['command_id'],confirmed_idle=True))
        event['payload'].update(changes)
        return event

    def test_known_failure_breaks_circuit_but_question_and_strategy_continue(self):
        f=self.build();cmd=self.fail_motion(f)
        self.assertFalse(f.c.state['paused'])
        self.assertEqual(f.c.operator_modules('C')['motion_status'],'degraded')
        self.assertEqual(f.c.tasks[cmd['command_id']]['executor_state'],'idle')
        f.prompt();f.prompt();f.utter('answer',True)
        f.strategy();f.prompt()
        before=sum(t['command']['command_type']=='motion.execute' for t in f.c.tasks.values())
        f.c.say('是。','answer','listen',uuid4().hex)
        f.c.finish('guesser_win','CORRECT_GUESS',7)
        after=sum(t['command']['command_type']=='motion.execute' for t in f.c.tasks.values())
        self.assertEqual(before,after)
        self.assertEqual(f.c.state['remaining_questions'],6)

    def test_unknown_or_unsettled_failure_pauses_and_never_claims_idle(self):
        for code,settled in [('EXECUTOR_STATE_UNKNOWN',None),('ACTION_FAILED',False)]:
            with self.subTest(code=code,settled=settled):
                f=self.build();cmd=self.fail_motion(f,code,settled)
                self.assertTrue(f.c.state['paused'])
                self.assertEqual(f.c.tasks[cmd['command_id']]['executor_state'],'unknown')
                with self.assertRaises(ProtocolError):f.c.control('resume')

    def test_reenable_requires_explicit_idle_and_pause_without_replaying_failure(self):
        f=self.build();cmd=self.fail_motion(f)
        event=self.reenable(f)
        with self.assertRaises(ProtocolError):f.c.event('C',event,'')
        f.c.control('pause')
        event=self.reenable(f,confirmed_idle=False)
        with self.assertRaises(ProtocolError):f.c.event('C',event,'')
        event=self.reenable(f)
        result,replay=f.c.event('C',event,'')
        self.assertFalse(replay);self.assertTrue(f.c.state['paused'])
        self.assertEqual(f.c.operator_modules('C')['motion_status'],'enabled')
        self.assertTrue(f.c.event('C',event,'')[1])
        self.assertFalse(any(t['status']=='queued' and t['command']['command_type']=='motion.execute' for t in f.c.tasks.values()))
        self.assertEqual(f.c.tasks[cmd['command_id']]['status'],'failed')

    def test_reenable_rejects_d_identity_busy_and_wrong_instance(self):
        f=self.build();self.fail_motion(f);f.c.control('pause')
        event=self.reenable(f)
        with self.assertRaises(ProtocolError):f.c.event('D',event,f.instances['D'])
        with self.assertRaises(ProtocolError):f.c.event('C',self.reenable(f,module_instance_id='a'*32),'')
        f.c.modules['D']['active_command_ids']=['a'*32]
        with self.assertRaises(ProtocolError):f.c.event('C',event,'')

    def test_journal_failure_rolls_back_degradation_and_terminal(self):
        from unittest.mock import patch
        f=self.build();cmd=f.take('D','motion')
        with patch.object(f.c,'_save',side_effect=OSError('synthetic')):
            with self.assertRaises(ProtocolError):f.send('D','task.result',dict(status='failed',result=None,error=dict(code='ACTION_FAILED',message='synthetic')),cmd)
        self.assertFalse(f.c.state.get('motion_degraded'))
        self.assertEqual(f.c.tasks[cmd['command_id']]['status'],'running')

    def test_queued_card_search_falls_back_to_static_capture_when_motion_disabled(self):
        fixture=visual.AttentionTests('runTest');f=fixture.build(search=True,caps=['motion.search_card']);self.addCleanup(fixture.doCleanups)
        f.c.command('motion.execute',dict(action='nod',reason='spoken_answer',answer_id=None,sync_group_id=None))
        command=f.take('D','motion')
        f.c.state['final_submission']=7
        f.c.capture('reveal')
        f.send('D','task.result',dict(status='failed',result=None,error=dict(code='ACTION_FAILED',message='synthetic')),command)
        queued=[t['command'] for t in f.c.tasks.values() if t['status']=='queued']
        self.assertEqual(sum(c['command_type']=='vision.capture' for c in queued),1)
        self.assertFalse(any(c['command_type']=='motion.execute' for c in queued))

    def test_finished_game_action_failure_is_recorded_without_reopening_game(self):
        fixture=visual.AttentionTests('runTest');f=fixture.build();self.addCleanup(fixture.doCleanups)
        f.c.finish('guesser_win','CORRECT_GUESS',7)
        command=f.take('D','motion')
        f.send('D','task.result',dict(status='failed',result=None,error=dict(code='ACTION_FAILED',message='synthetic')),command)
        self.assertEqual(f.c.state['phase'],'finished')
        self.assertFalse(f.c.state['paused'])
        self.assertEqual(f.c.operator_modules('C')['motion_status'],'degraded')
        # Complete result speech before starting the next game.
        f.prompt()
        f.c.create_game('C',dict(protocol_version='1.0',mode='player_hides',runtime_mode='robot'),uuid4().hex)
        self.assertFalse(f.c.state.get('motion_degraded'))

if __name__=='__main__':unittest.main()
