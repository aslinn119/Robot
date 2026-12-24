import json
import queue
import threading
import time
import unittest
from unittest.mock import Mock, patch

import qwen_ros_input as candidate

class CandidateTests(unittest.TestCase):
    def source(self, duration=7, pcm=None):
        source = candidate.QwenRosInput.__new__(candidate.QwenRosInput)
        source._lock = threading.Lock()
        source._queue = queue.Queue()
        source._sub = Mock()
        source._sub.get_num_connections.return_value = 1
        source._input_error = RuntimeError
        source._diag = Mock()
        source._diagnose = Mock()
        source._port = 18781
        state = dict(key='a' * 32, start=0, end=7, closed=False, error=None,
                     stop=threading.Event(), done=threading.Event(),
                     first=0.02, last=duration, gap=0.04,
                     chunks=[b'\x64\x00' * int(duration * 16000)] if pcm is None else pcm,
                     vad=Mock(speech_started=True))
        state['done'].set()
        source._active = state
        return source, state

    def run_request(self, source, state, reply=None):
        if reply is None:
            reply = dict(request_id=state['key'], text='不是。')
        with patch.object(candidate.time, 'monotonic', return_value=8), \
             patch.object(candidate.http.client, 'HTTPConnection') as connection:
            response = connection.return_value.getresponse.return_value
            response.status = 200
            response.read.return_value = json.dumps(reply).encode()
            source._recognize(state)
            return connection

    def test_success_and_request_binding(self):
        source, state = self.source()
        connection = self.run_request(source, state)
        self.assertEqual(source._queue.get_nowait(), (state, '不是。'))
        headers = connection.return_value.request.call_args.kwargs['headers']
        self.assertEqual(headers['X-ASR-Request'], state['key'])
        connection.return_value.close.assert_called_once()

    def test_early_result_ignores_background_wakeup_delay(self):
        source, state = self.source(duration=0.8)
        self.run_request(source, state)
        self.assertEqual(source._queue.get_nowait()[1], '不是。')

    def test_missing_pcm_has_specific_error_and_no_http(self):
        source, state = self.source(pcm=[])
        state['first'] = state['last'] = None
        state['done'].clear()  # 没有音频时走7秒窗口到期，不会触发VAD提前结束。
        connection = self.run_request(source, state)
        connection.assert_not_called()
        self.assertIn('PCM_EMPTY', str(source._queue.get_nowait()[1]))

    def test_tail_dropout_not_hidden_by_last_frame(self):
        source, state = self.source(duration=3)
        state['done'].clear()
        connection = self.run_request(source, state)
        connection.assert_not_called()
        self.assertIn('PCM_RATE_INVALID', str(source._queue.get_nowait()[1]))

    def test_reply_from_another_request_is_rejected(self):
        source, state = self.source()
        self.run_request(source, state, dict(request_id='b' * 32, text='是'))
        self.assertIn('ASR_REPLY_ID_INVALID', str(source._queue.get_nowait()[1]))

    def test_cancelled_and_stale_workers_cannot_publish(self):
        source, state = self.source()
        state['stop'].set()
        connection = self.run_request(source, state)
        connection.assert_not_called()
        self.assertTrue(source._queue.empty())
        state['stop'].clear()
        source._active = object()
        source._publish(state, '是')
        self.assertTrue(source._queue.empty())

    def test_cancel_wakes_worker_without_waiting_seven_seconds(self):
        source, state = self.source()
        state['start'] = time.monotonic()
        state['end'] = state['start'] + 7
        state['done'].clear()
        source._thread = threading.Thread(target=source._recognize, args=(state,), daemon=True)
        source._thread.start()
        self.assertTrue(source.stop_listening())
        source._thread.join(0.5)
        self.assertFalse(source._thread.is_alive())
        self.assertTrue(source._queue.empty())


if __name__ == '__main__':
    unittest.main()
