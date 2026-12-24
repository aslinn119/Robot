import io
import json
import queue
import os
import threading
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from robot_speech import Utterance, WindowAttribution
from qwen_ros_input import QwenRosInput, RECORD_SECONDS, valid_pcm_length, SpeechEndpoint, asr_port

from robot_speech import speech_commands as commands

class IntegrationTests(unittest.TestCase):
    def failing_source(self):
        source = QwenRosInput.__new__(QwenRosInput)
        source._lock = threading.Lock()
        source._sub = Mock()
        source._sub.get_num_connections.return_value = 1
        source._diagnose = Mock()
        source._publish = Mock()
        source._port = 18781
        source._input_error = RuntimeError
        source._diag = Mock()
        state = dict(key='a' * 32, start=0, end=7, first=0, last=7, gap=0, chunks=[], error=None,
                     stop=threading.Event(), done=threading.Event(),
                     vad=SimpleNamespace(speech_started=True), closed=False)
        state['done'].set()
        return source, state

    def test_capture_failure_keeps_stage_and_traceback(self):
        source, state = self.failing_source()
        with patch('qwen_ros_input.time.monotonic', return_value=7):
            source._recognize(state)
        details = source._diagnose.call_args.kwargs
        self.assertEqual(details['stage'], 'capture')
        self.assertIn('bytes=0', details['detail'])
        self.assertIn('_recognize', details['traceback'])
        self.assertIn('bytes=0', str(source._publish.call_args.args[1]))

    def test_http_failure_keeps_status_in_local_diagnostics(self):
        source, state = self.failing_source()
        state['chunks'] = [b'\x01\x00' * 112000]
        with patch('qwen_ros_input.time.monotonic', return_value=7), \
             patch('qwen_ros_input.http.client.HTTPConnection') as connection:
            connection.return_value.getresponse.return_value.status = 503
            source._recognize(state)
        self.assertEqual(source._diagnose.call_args.kwargs['stage'], 'http_request')
        self.assertIn('503', source._diagnose.call_args.kwargs['detail'])
        connection.return_value.close.assert_called_once()

    def test_robot_tunnel_port_can_change_without_changing_pc_port(self):
        with patch.dict(os.environ, {'ROBAN_ASR_PORT': '18782'}):
            self.assertEqual(asr_port(), 18782)
        with patch.dict(os.environ, {'ROBAN_ASR_PORT': '0'}):
            with self.assertRaises(ValueError):
                asr_port()

    def test_short_answer_ends_after_silence(self):
        detector = SpeechEndpoint()
        voice = (1000).to_bytes(2, 'little', signed=True) * 320
        quiet = bytes(640)
        for _ in range(5):
            self.assertFalse(detector.feed(voice))
        for _ in range(29):
            self.assertFalse(detector.feed(quiet))
        self.assertTrue(detector.feed(quiet))
        self.assertTrue(valid_pcm_length(22400, seconds=0.7))

    def test_silence_and_click_are_not_answers(self):
        detector = SpeechEndpoint()
        self.assertFalse(detector.feed(bytes(640 * 350)))
        self.assertFalse(detector.speech_started)
        detector.feed((1000).to_bytes(2, 'little', signed=True) * 320)
        self.assertFalse(detector.feed(bytes(640 * 40)))
        self.assertFalse(detector.speech_started)

    def test_brief_pause_and_split_pcm_do_not_end_early(self):
        detector = SpeechEndpoint()
        voice = (1000).to_bytes(2, 'little', signed=True) * 320 * 5
        self.assertFalse(detector.feed(voice[:17]))
        self.assertFalse(detector.feed(voice[17:]))
        self.assertTrue(detector.speech_started)
        self.assertFalse(detector.feed(bytes(640 * 15)))
        self.assertFalse(detector.feed(voice))
        self.assertFalse(detector.feed(bytes(640 * 29)))
        self.assertTrue(detector.feed(bytes(640)))

    def test_seven_second_audio_length(self):
        self.assertEqual(RECORD_SECONDS, 7)
        self.assertTrue(valid_pcm_length(224000))
        self.assertFalse(valid_pcm_length(128000))
        self.assertFalse(valid_pcm_length(224001))

    def context(self, allowed):
        return SimpleNamespace(payload=dict(max_listen_ms=15000, allowed_intents=allowed,
            pending_id='p', pending_version=1, question_id='q'), deadline=100,
            command_id='c', should_stop=lambda **kw: False, cancelled=False,
            cancel_state=lambda: 'running')

    def test_original_parser_keeps_negative_and_confirmation(self):
        source = Mock(drain_before_listen=False)
        source.start_listening.return_value = True
        source.stop_listening.return_value = True
        source.poll.return_value = Utterance('不是。', captured_at=0)
        handler = commands.SpeechListenHandler(source, clock=lambda: 0)
        result = handler(self.context(['answer']))
        self.assertEqual(result.status, 'success')
        self.assertIs(result.result['answer'], False)
        self.assertEqual(result.result['question_id'], 'q')
        source.poll.return_value = Utterance('是。', captured_at=0)
        result = handler(self.context(['confirm', 'cancel']))
        self.assertEqual(result.result['intent'], 'confirm')
        self.assertIsNone(result.result['answer'])
        source.poll.return_value = Utterance('大于五吗', captured_at=0)
        result = handler(self.context(['question']))
        self.assertEqual((result.result['comparison'], result.result['number']), ('gt', 5))
        source.poll.return_value = Utterance('暂停', captured_at=0)
        self.assertEqual(handler(self.context(['pause'])).result['intent'], 'pause')

    def test_input_failure_reports_asr_failed_and_stops(self):
        source = Mock(drain_before_listen=False)
        source.start_listening.return_value = True
        source.poll.side_effect = RuntimeError('ASR down')
        result = commands.SpeechListenHandler(source, clock=lambda: 0)(self.context(['answer']))
        self.assertEqual(result.error['code'], 'ASR_FAILED')
        source.stop_listening.assert_called_once()

    def test_result_after_listen_deadline_is_discarded(self):
        now = [0]
        source = Mock(drain_before_listen=False)
        source.start_listening.return_value = True
        def late(wait):
            now[0] = 20
            return Utterance('是', captured_at=0)
        source.poll.side_effect = late
        result = commands.SpeechListenHandler(source, clock=lambda: now[0])(self.context(['answer']))
        self.assertEqual(result.error['code'], 'TIMEOUT')

    def test_old_generation_cannot_publish_into_new_window(self):
        source = QwenRosInput.__new__(QwenRosInput)
        source._lock = threading.Lock()
        source._queue = queue.Queue()
        old = dict(stop=threading.Event())
        new = dict(stop=threading.Event())
        source._active = new
        source._publish(old, '是')
        self.assertTrue(source._queue.empty())
        source._publish(new, '不是')
        self.assertEqual(source._queue.get(), (new, '不是'))


if __name__ == '__main__':
    unittest.main()
