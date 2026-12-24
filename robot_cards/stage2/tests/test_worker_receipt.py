import io
from pathlib import Path
import sys
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from worker import Worker
from http_client import ProtocolError


class ReceiptTests(unittest.TestCase):
    def test_failed_receipt_retries_original_result_and_id(self):
        client = Mock()
        service = Mock()
        worker = Worker(client, service, 'robot')
        command = dict(command_id='test', command_type='registration.confirm')
        terminal = dict(status='success', result=dict(confirmed=False), error=None)
        client.event.side_effect = [ProtocolError('SERVICE_UNAVAILABLE'), dict(disposition='applied')]
        with patch('sys.stdout', io.StringIO()):
            with self.assertRaises(ProtocolError):
                worker.send_result(command, terminal)
            self.assertIn('test', worker.pending_results)
            worker.send_result(command, terminal)
        calls = client.event.call_args_list
        self.assertEqual(calls[0], calls[1])
        self.assertFalse(worker.pending_results)
        service.handle_confirm.assert_not_called()

    def test_ignored_receipt_is_not_reported_as_registration_success(self):
        client = Mock()
        client.event.return_value = dict(disposition='ignored_for_game')
        target = io.StringIO()
        with patch('sys.stdout', target):
            Worker(client, Mock(), 'robot').send_result(
                dict(command_id='test', command_type='registration.confirm'),
                dict(status='success', result=dict(confirmed=True), error=None))
        self.assertIn('ignored_for_game', target.getvalue())
        self.assertNotIn('登记成功', target.getvalue())


if __name__ == '__main__':
    unittest.main()
