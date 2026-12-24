"""无 ROS 的独立回归；所有证据仅写入临时目录。"""
import base64
import hashlib
import io
import json
from pathlib import Path
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import uuid

import cv2
import numpy as np

STAGE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(STAGE))
from stable_detector import StableDetector
from mock_camera import MockCamera
from vision_service import VisionService
from http_client import HttpClient, ProtocolError
from worker import Worker


def command(kind='vision.capture'):
    return dict(protocol_version='1.0', command_id=uuid.uuid4().hex,
                game_id=uuid.uuid4().hex, input_epoch=0, target='B',
                command_type=kind, timeout_ms=5000,
                payload=dict(purpose='registration', camera_topic='/camera/color/image_raw',
                             dictionary='DICT_4X4_50', min_consistent_frames=3,
                             min_marker_side_px=25, attempt=1))


class Stage2Tests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def camera(self):
        # 构造时也不在仓库创建证据目录。
        with patch('mock_camera.os.makedirs'), patch('mock_camera.os.chmod'):
            camera = MockCamera()
        camera.evidence_dir = self.tmp.name
        return camera

    def test_all_ten_cards(self):
        for number in range(1, 11):
            p = STAGE.parent / 'cards' / ('card_%02d.png' % number)
            image = cv2.imdecode(np.frombuffer(p.read_bytes(), np.uint8), cv2.IMREAD_COLOR)
            detector = StableDetector()
            self.assertFalse(detector.detect(image)['valid'])
            self.assertFalse(detector.detect(image)['valid'])
            result = detector.detect(image)
            self.assertTrue(result['valid'])
            self.assertEqual(result['number'], number)

    def test_invalid_and_reset(self):
        detector = StableDetector()
        for ids, reason in [([], 'no_card'), ([0, 0], 'multiple_cards'), ([10], 'unknown_id')]:
            detector.update_ids([0])
            self.assertEqual(detector.update_ids(ids)['reason'], reason)
            self.assertEqual(detector.count, 0)
        self.assertEqual(detector.detect(None)['reason'], 'invalid_frame')
        self.assertEqual(detector.detect(np.full((100, 100, 3), 255, np.uint8))['reason'], 'no_card')

    def test_geometry_rejection(self):
        detector = StableDetector()
        corners = [np.array([[[0, 0], [10, 0], [10, 10], [0, 10]]], np.float32)]
        with patch.object(detector, '_detect_markers', return_value=(corners, np.array([[0]]), [])):
            self.assertEqual(detector.detect(np.ones((30, 30), np.uint8))['reason'], 'marker_too_small')

    def test_mock_paths_independent_of_cwd(self):
        camera = self.camera()
        # base_dir 是绝对脚本路径，调用位置不参与 cards 路径解析。
        for number in range(1, 11):
            camera.number = number
            result = camera.capture(uuid.uuid4().hex, uuid.uuid4().hex)
            self.assertTrue(result['valid'])
            self.assertEqual(result['number'], number)
            self.assertTrue(Path(result['evidence_path']).read_bytes().startswith(b'\xff\xd8'))

    def test_mock_cancel_timeout_missing(self):
        camera = self.camera()
        cancel = threading.Event()
        cancel.set()
        self.assertEqual(camera.capture('g', 'c', cancel_event=cancel)['reason'], 'cancelled')
        self.assertEqual(camera.capture('g', 'c', timeout=0)['reason'], 'unstable')
        camera.number = 99
        self.assertEqual(camera.capture('g', 'c')['reason'], 'no_card')

    def test_service_registration_reveal(self):
        camera = self.camera()
        evidence = []
        def upload(*args):
            self.assertTrue(Path(args[3]).is_file())
            evidence.append(uuid.uuid4().hex)
            return evidence[-1]
        service = VisionService(camera, upload)
        for purpose in ('registration', 'reveal'):
            result = service.handle_capture('g', 'c', 0, {'purpose': purpose})
            self.assertTrue(result['ok'])
            self.assertEqual(result['result']['purpose'], purpose)
            self.assertNotIn('evidence_path', result['result'])
            self.assertEqual(result['result']['value'], result['result']['marker_id'] + 1)
        self.assertNotEqual(*evidence)

    def test_private_confirmation_branches(self):
        service = VisionService(None, None)
        candidate = dict(candidate_id=uuid.uuid4().hex, candidate_version=1,
                         value=7, evidence_id=uuid.uuid4().hex)
        for confirmed in (True, False):
            result = {k: candidate[k] for k in ('candidate_id', 'candidate_version')}
            result['confirmed'] = confirmed
            with patch('vision_service.private_confirm', return_value=result):
                self.assertEqual(service.handle_confirm(candidate)['result'], result)
        for error, reason in [(TimeoutError(), 'confirmation_timeout'),
                              (InterruptedError(), 'cancelled'),
                              (RuntimeError(), 'confirmation_unavailable')]:
            with patch('vision_service.private_confirm', side_effect=error):
                self.assertEqual(service.handle_confirm(candidate)['reason'], reason)

    def test_worker_dedup_and_failures(self):
        class Client:
            def __init__(self): self.events = []
            def event(self, kind, payload, cmd, **kwargs): self.events.append((kind, payload))
            def command_status(self, cid):
                return dict(cancel_requested=False, remaining_ms=5000, status='accepted')
        from unittest.mock import Mock
        client = Client()
        service = Mock()
        service.camera = self.camera()
        service.handle_capture.return_value = {'ok': False, 'reason': 'no_card'}
        worker = Worker(client, service, 'mock')
        cmd = command()
        with patch('builtins.print'):
            worker.execute(cmd)
            worker.execute(cmd)
        self.assertEqual(service.handle_capture.call_count, 1)
        self.assertEqual(client.events[-1][1]['error']['code'], 'NO_CARD')
        service.handle_capture.side_effect = ProtocolError('SERVICE_UNAVAILABLE')
        self.assertEqual(worker.run_task(command(), 5, threading.Event())['error']['code'], 'EVIDENCE_FAILED')

    def test_http_local_mock(self):
        requests = []
        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args): pass
            def do_GET(self):
                self.respond({'protocol_version': '1.0', 'server_instance_id': 'a'*32})
            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
                requests.append((self.path, body, dict(self.headers)))
                if self.path.endswith('/evidence'):
                    raw = base64.b64decode(body['image_base64'])
                    self.respond(dict(evidence_id='e'*32, sha256=hashlib.sha256(raw).hexdigest()))
                else:
                    self.respond(dict(disposition='recorded', command_status=None))
            def respond(self, data):
                raw = json.dumps(dict(ok=True, code='OK', data=data)).encode()
                self.send_response(200)
                self.send_header('Content-Type', 'application/json')
                self.end_headers()
                self.wfile.write(raw)
        server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            client = HttpClient('http://127.0.0.1:%s' % server.server_port, 'test-only-not-a-real-token')
            self.assertEqual(client.health()['protocol_version'], '1.0')
            client.heartbeat(runtime_mode='mock')
            event = requests[-1][1]
            self.assertEqual(len(event), 8)
            self.assertEqual(event['source'], 'B')
            self.assertEqual(event['payload']['runtime_mode'], 'mock')
            result = self.camera().capture('g', 'c')
            self.assertEqual(client.upload_evidence('a'*32, 'b'*32, 0, result['evidence_path']), 'e'*32)
            self.assertEqual(requests[-1][0], '/api/v1/evidence')
        finally:
            server.shutdown()
            server.server_close()
            thread.join()


if __name__ == '__main__':
    unittest.main()
