from contextlib import contextmanager
import io
from pathlib import Path
import sys
import threading
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import private_confirm as ui


class ConfirmTests(unittest.TestCase):
    candidate = dict(candidate_id='abc', candidate_version=3, value=7, evidence_id='xyz')

    def execute(self, keys, event=None, clock=None):
        iterator = iter(keys)
        @contextmanager
        def reader():
            yield lambda wait: next(iterator)
        with patch.object(ui.sys, 'stdin', Mock(isatty=lambda: True)), \
             patch.object(ui.sys, 'stdout', io.StringIO()), \
             patch.object(ui, 'single_key_input', reader):
            if clock is None:
                return ui.private_confirm(self.candidate, cancel_event=event)
            with patch.object(ui.time, 'monotonic', side_effect=clock):
                return ui.private_confirm(self.candidate, cancel_event=event)

    def test_single_key_confirm_preserves_binding(self):
        self.assertEqual(self.execute(['Y']), dict(candidate_id='abc', candidate_version=3, confirmed=True))

    def test_reject_is_successful_negative_not_error(self):
        self.assertIs(self.execute(['n'])['confirmed'], False)

    def test_empty_enter_and_invalid_key_do_not_confirm(self):
        self.assertIs(self.execute(['\r', 'x', '', 'y'])['confirmed'], True)

    def test_cancellation(self):
        event = threading.Event()
        event.set()
        with self.assertRaises(InterruptedError):
            self.execute(['y'], event=event)

    def test_key_after_deadline_rejected(self):
        with self.assertRaises(TimeoutError):
            self.execute(['y'], clock=[0, 1, 31])

    def test_not_tty_does_not_expose_value(self):
        target = io.StringIO()
        with patch.object(ui.sys, 'stdin', Mock(isatty=lambda: False)), \
             patch.object(ui.sys, 'stdout', target), self.assertRaises(RuntimeError):
            ui.private_confirm(self.candidate)
        self.assertEqual(target.getvalue(), '')


if __name__ == '__main__':
    unittest.main()
