import io
import json
import threading
import unittest
import wave
from http.client import HTTPConnection
from http.server import ThreadingHTTPServer
from types import SimpleNamespace
from unittest.mock import Mock

from qwen_asr_server import make_handler


class LocalServiceTests(unittest.TestCase):
    def test_health_and_request_binding(self):
        model = Mock()
        model.transcribe.return_value = [SimpleNamespace(text="不是")]
        with ThreadingHTTPServer(("127.0.0.1", 0), make_handler(model)) as server:
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            conn = HTTPConnection(*server.server_address, timeout=5)
            try:
                conn.request("GET", "/health")
                self.assertEqual(json.loads(conn.getresponse().read()), {"ready": True})
                audio = io.BytesIO()
                with wave.open(audio, "wb") as wav:
                    wav.setparams((1, 2, 16000, 0, "NONE", "NONE"))
                    wav.writeframes(bytes([100, 0]) * 16000)
                key = "a" * 32
                conn.request("POST", "/transcribe", audio.getvalue(), {"X-ASR-Request": key})
                reply = conn.getresponse()
                self.assertEqual(reply.status, 200)
                self.assertEqual(json.loads(reply.read()), {"request_id": key, "text": "不是"})
                model.transcribe.assert_called_once()
            finally:
                conn.close()
                server.shutdown()
                thread.join(2)
