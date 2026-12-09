"""Real HTTP checks for the operator console, without robot hardware."""
import json
import sys
import tempfile
import unittest
from pathlib import Path
from threading import Thread
from urllib.request import Request, urlopen
from urllib.error import HTTPError
from uuid import uuid4
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
from network_v1.managed import ManagedCoordinator
from network_v1.transport import create_server


class ConsoleTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.c = ManagedCoordinator({r:'secret-console-'+r for r in 'ABCD'}, self.temp.name)
        self.server = create_server(self.c, 0)
        self.thread = Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.base = 'http://127.0.0.1:' + str(self.server.server_port)
        self.addCleanup(self.shutdown)

    def shutdown(self):
        self.server.shutdown(); self.server.server_close(); self.thread.join()

    def request(self, path, body=None, role=None, key=None):
        headers = {'Content-Type':'application/json'}
        if role: headers['Authorization'] = 'Bearer secret-console-' + role
        if key: headers['Idempotency-Key'] = key
        return urlopen(Request(self.base+path, data=None if body is None else json.dumps(body).encode(), headers=headers), timeout=3)

    def test_public_console_and_assets_no_credentials(self):
        for path in ('/console/','/console/style.css','/console/app.mjs','/console/model.mjs'):
            with self.request(path) as response:
                self.assertEqual(response.status, 200)
                self.assertEqual(response.headers['Cache-Control'], 'no-store')
                self.assertIn("frame-ancestors 'none'", response.headers['Content-Security-Policy'])
                content = response.read().decode()
                self.assertNotIn('secret-console-', content)
                self.assertNotIn('localStorage', content)
                self.assertNotIn('sessionStorage', content)

    def test_root_redirects_to_console(self):
        with self.request('/') as response:
            self.assertTrue(response.url.endswith('/console/'))

    def test_runtime_and_path_traversal_not_served(self):
        for path in ('/console/runtime/network_private.json','/console/../runtime/team_tokens.sh','/console/%2e%2e/runtime/team_tokens.sh','/console/DEPLOYMENT_MANIFEST.json','/console/unknown.js'):
            with self.assertRaises(HTTPError) as caught: self.request(path)
            self.assertEqual(caught.exception.code, 404)

    def test_console_does_not_bypass_operator_auth(self):
        for role, expected in ((None,401),('A',403)):
            with self.assertRaises(HTTPError) as caught: self.request('/api/v1/operator/modules',role=role)
            self.assertEqual(caught.exception.code,expected)

    def test_create_pause_resume_exit_from_console_envelopes(self):
        key = uuid4().hex
        body = dict(protocol_version='1.0',mode='player_hides',runtime_mode='mock')
        with self.request('/api/v1/games',body,'C',key) as response:
            state=json.load(response)['data']['state']
        with self.request('/api/v1/games',body,'C',key) as response:
            self.assertTrue(json.load(response)['replayed'])
        for action in ('pause','resume','exit'):
            event=dict(protocol_version='1.0',request_id=uuid4().hex,game_id=state['game_id'],input_epoch=state['input_epoch'],source='C',command_id=None,event_type='control.'+action,payload={'confirmed':True} if action=='exit' else {})
            with self.request('/api/v1/events',event,'C') as response:self.assertTrue(json.load(response)['ok'])
            with self.request('/api/v1/state/public') as response:state=json.load(response)['data']['state']
        self.assertEqual(state['phase'],'finished')
        self.assertEqual(state['remaining_questions'],7)

    def test_public_view_does_not_expose_robot_card(self):
        body=dict(protocol_version='1.0',mode='robot_hides',runtime_mode='mock')
        with self.request('/api/v1/games',body,'C',uuid4().hex): pass
        self.c.secret=9
        with self.request('/api/v1/state/public') as response:
            state=json.load(response)['data']['state']
        self.assertNotIn('secret',state)
        self.assertIsNone(state['result'])
        self.assertIsNone(state['pending'])

if __name__=='__main__':unittest.main()
