import io
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
import uuid
import threading

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from configuration import load_config
from http_client import HttpClient, ProtocolError
from worker import Worker


class ReadinessTests(unittest.TestCase):
    def test_config_validation(self):
        self.assertEqual(load_config()['min_consistent_frames'], 3)
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder)/'interface.local.json'
            path.write_text(json.dumps({'camera_topic': '/chin_camera/image'}))
            self.assertEqual(load_config(path)['camera_topic'], '/chin_camera/image')
            path.write_text(json.dumps({'min_consistent_frames': True}))
            with self.assertRaises(ValueError): load_config(path)

    def test_retry_identity_and_timeouts(self):
        from unittest.mock import MagicMock
        connection = MagicMock()
        response = connection.getresponse.return_value
        response.status = 200
        response.read.side_effect = [b'{', b'{"ok":true,"data":{}}']
        with patch('http_client.http.client.HTTPConnection', return_value=connection) as factory, patch('http_client.time.sleep'):
            client = HttpClient('http://localhost:8780', 'test-only')
            client.event('module.heartbeat', {})
        self.assertEqual(connection.request.call_count, 2)
        self.assertEqual(connection.request.call_args_list[0], connection.request.call_args_list[1])
        self.assertEqual(factory.call_args.kwargs['timeout'], 2.0)
        connection.sock.settimeout.assert_called_with(5.0)

    def test_forbidden_no_retry(self):
        from unittest.mock import MagicMock
        conn = MagicMock()
        conn.getresponse.return_value.status = 403
        conn.getresponse.return_value.read.return_value = b'{"ok":false,"code":"FORBIDDEN"}'
        with patch('http_client.http.client.HTTPConnection', return_value=conn):
            with self.assertRaises(ProtocolError) as error:
                HttpClient('http://localhost', 'test-only').health()
        self.assertEqual(error.exception.code, 'FORBIDDEN')
        self.assertEqual(conn.request.call_count, 1)

    def test_rate_limit_retry(self):
        from unittest.mock import MagicMock
        conn = MagicMock()
        first, second = MagicMock(), MagicMock()
        first.status = 429
        first.getheader.return_value = '1'
        second.status = 200
        second.read.return_value = b'{"ok":true,"data":{}}'
        conn.getresponse.side_effect = [first, second]
        with patch('http_client.http.client.HTTPConnection', return_value=conn), patch('http_client.time.sleep') as sleep:
            HttpClient('http://localhost', 'test-only').health()
        sleep.assert_called_once_with(1.0)

    def test_result_outbox(self):
        from unittest.mock import Mock
        client = Mock()
        client.event.side_effect = [ProtocolError('SERVICE_UNAVAILABLE'), {}]
        worker = Worker(client, None, 'mock')
        command = {'command_id': uuid.uuid4().hex}
        terminal = {'status': 'success', 'result': {}, 'error': None}
        with self.assertRaises(ProtocolError): worker.send_result(command, terminal)
        self.assertEqual(len(worker.pending_results), 1)
        worker.send_result(command, terminal)
        self.assertFalse(worker.pending_results)
        self.assertEqual(client.event.call_args_list[0], client.event.call_args_list[1])


if __name__ == '__main__': unittest.main()
