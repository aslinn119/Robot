import io
import time
import unittest
import wave
from types import SimpleNamespace
from unittest.mock import Mock
from asr_session import ASRSession
import test_speech_contract


class ASRSessionTests(unittest.TestCase):
    def test_negative_result_and_expired_task(self):
        engine = ASRSession.__new__(ASRSession)
        engine.model = Mock()
        engine.model.transcribe.return_value = [SimpleNamespace(text='不是。')]
        audio = io.BytesIO()
        with wave.open(audio, 'wb') as wav:
            wav.setnchannels(1)
            wav.setsampwidth(2)
            wav.setframerate(16000)
            wav.writeframes(b'\x64\x00' * 64000)
        command = test_speech_contract.ContractTests().command(['answer'])
        result = engine.recognize(audio.getvalue(), command)
        self.assertIs(result['answer'], False)
        engine.model.reset_mock()
        with self.assertRaises(TimeoutError):
            engine.recognize(audio.getvalue(), command, deadline=time.monotonic() - 1)
        engine.model.transcribe.assert_not_called()


if __name__ == '__main__':
    unittest.main()
