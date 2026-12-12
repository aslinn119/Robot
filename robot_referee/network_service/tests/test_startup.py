"""Startup checks must be read-only and never kill an occupied service."""
import contextlib
import hashlib
import importlib.util
import io
import json
import os
from pathlib import Path
import socket
import subprocess
import shlex
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('c_start_referee', ROOT / 'tools/start_referee.py')
launcher = importlib.util.module_from_spec(spec)
spec.loader.exec_module(launcher)
TOKENS = {'ROBAN_TOKEN_' + r: 'startup-test-' + r for r in 'ABCD'}


class StartupTests(unittest.TestCase):
    def args(self, *argv):
        return launcher.parser().parse_args(list(argv))

    def test_profiles_preserve_existing_feature_defaults(self):
        with tempfile.TemporaryDirectory() as temp:
            base = Path(temp) / 'missing'
            for profile in launcher.PROFILES:
                with self.subTest(profile=profile):
                    journal, command = launcher.settings(self.args('--profile', profile), ROOT, base)
                    self.assertEqual('--enable-robot' in command, profile != 'mock')
                    self.assertEqual('--enable-motion' in command, profile == 'robot-motion')
                    self.assertNotIn('--enable-card-search', command)
                    self.assertEqual(journal, (ROOT / 'runtime/network_private').resolve())

    def test_shared_journal_and_explicit_override(self):
        with tempfile.TemporaryDirectory() as temp:
            base = Path(temp)
            journal, _ = launcher.settings(self.args(), ROOT, base)
            self.assertEqual(journal, (base / 'runtime/network_private').resolve())
            custom = base / 'custom'
            journal, _ = launcher.settings(self.args('--journal-dir', str(custom)), ROOT, base)
            self.assertEqual(journal, custom.resolve())

    def test_attention_requires_motion_and_ranges_rejected(self):
        for argv in [('--profile','robot','--thinking-action','look_at_person'), ('--profile','mock','--enable-card-search'), ('--listen-seconds','4'), ('--port','0')]:
            with self.subTest(argv=argv), self.assertRaises(ValueError):
                launcher.settings(self.args(*argv))

    def test_existing_server_is_not_stopped_or_replaced(self):
        with socket.socket() as server:
            server.bind(('127.0.0.1', 0))
            server.listen()
            port = server.getsockname()[1]
            with self.assertRaisesRegex(ValueError, 'unavailable'):
                launcher.check_port('127.0.0.1', port)
            with socket.create_connection(('127.0.0.1', port), timeout=1):
                pass

    def test_missing_or_duplicate_tokens_never_echo_values(self):
        for values in ({}, dict(TOKENS, ROBAN_TOKEN_D=TOKENS['ROBAN_TOKEN_A'])):
            with self.subTest(values=bool(values)), patch.dict(os.environ, values, clear=True):
                with self.assertRaises(ValueError) as error:
                    launcher.preflight(self.args())
                for secret in TOKENS.values():
                    self.assertNotIn(secret, str(error.exception))

    def test_check_only_never_executes_or_writes_private_journal(self):
        with tempfile.TemporaryDirectory() as temp, patch.dict(os.environ, TOKENS, clear=True):
            journal = Path(temp) / 'journal'
            journal.mkdir()
            original = b'{"private_test": "keep-this-original"}'
            (journal / 'network_private.json').write_bytes(original)
            with socket.socket() as free:
                free.bind(('127.0.0.1', 0))
                port = free.getsockname()[1]
            out = io.StringIO()
            with patch.object(launcher.os, 'execv') as execute, contextlib.redirect_stdout(out):
                result = launcher.main(['--check','--host','127.0.0.1','--port',str(port),'--journal-dir',str(journal)])
            self.assertEqual(result, 0)
            execute.assert_not_called()
            self.assertEqual((journal / 'network_private.json').read_bytes(), original)
            self.assertEqual(list(journal.iterdir()), [journal / 'network_private.json'])
            for secret in list(TOKENS.values()) + ['keep-this-original']:
                self.assertNotIn(secret, out.getvalue())

    def test_invalid_journal_is_preserved_and_not_dumped(self):
        with tempfile.TemporaryDirectory() as temp:
            journal = Path(temp)
            private = b'not-json-private-card'
            path = journal / 'network_private.json'
            path.write_bytes(private)
            with self.assertRaises(ValueError) as error:
                launcher.check_journal(journal)
            self.assertNotIn('private-card', str(error.exception))
            self.assertEqual(path.read_bytes(), private)

    def test_source_fingerprint_changes_with_executed_source(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            for name in ('src/network_v1/managed.py','tools/run_referee_server.py','tools/start_referee.py','start_referee.sh'):
                p=root/name;p.parent.mkdir(parents=True,exist_ok=True);p.write_bytes(b'original\n')
            before = launcher.fingerprint(root)
            (root/'src/network_v1/managed.py').write_bytes(b'updated\n')
            self.assertNotEqual(before, launcher.fingerprint(root))

    def test_actual_start_backups_then_executes_selected_profile(self):
        with tempfile.TemporaryDirectory() as temp, patch.dict(os.environ, TOKENS, clear=True):
            journal = Path(temp)
            original = b'{"private": 8}'
            (journal/'network_private.json').write_bytes(original)
            with patch.object(launcher, 'check_port'), patch.object(launcher.os, 'execv') as execute, contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(launcher.main(['--profile','robot','--journal-dir',str(journal)]), 0)
            executable, command = execute.call_args.args
            self.assertIn('--enable-robot', command)
            self.assertNotIn('--enable-motion', command)
            self.assertEqual(len(list((journal/'startup_backups').glob('*.json'))), 1)
            self.assertEqual(next((journal/'startup_backups').glob('*.json')).read_bytes(), original)
            self.assertEqual((journal/'network_private.json').read_bytes(), original)
            self.assertFalse(any(value in ' '.join(command) for value in TOKENS.values()))

    @unittest.skipUnless(os.environ.get('ROBAN_TEST_BASH'), 'Set ROBAN_TEST_BASH to test shell wrapper')
    def test_shell_loads_tokens_once_from_any_directory_without_printing_them(self):
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp)
            token_file = folder / 'team_tokens.sh'
            marker = folder / 'source_count.txt'
            commands = ['printf x >> ' + shlex.quote(marker.as_posix()), 'echo hidden-token-file-output']
            commands += ['export %s=%s' % (key, shlex.quote(value)) for key, value in TOKENS.items()]
            token_file.write_bytes(('\n'.join(commands) + '\n').encode())
            env = dict(os.environ, ROBAN_TOKEN_FILE=token_file.as_posix(), ROBAN_PYTHON=Path(sys.executable).as_posix())
            with socket.socket() as free:
                free.bind(('127.0.0.1', 0))
                port = free.getsockname()[1]
            result = subprocess.run([env['ROBAN_TEST_BASH'], (ROOT/'start_referee.sh').as_posix(), '--check','--host','127.0.0.1','--port',str(port),'--journal-dir',(folder/'private').as_posix()], cwd=str(folder), env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=15)
            output = (result.stdout + result.stderr).decode('utf-8', errors='replace')
            self.assertEqual(result.returncode, 0, output)
            self.assertEqual(marker.read_text(), 'x')
            self.assertFalse((folder/'private').exists())
            for secret in list(TOKENS.values()) + ['hidden-token-file-output']:
                self.assertNotIn(secret, output)

    def test_v2_flags_forwarded_only_with_isolated_port_and_journal(self):
        with tempfile.TemporaryDirectory() as temp:
            base=Path(temp)/'stable';base.mkdir()
            journal=Path(temp)/'candidate'
            args=self.args('--profile','robot','--port','18781','--journal-dir',str(journal),'--enable-configurable-rules','--enable-v2-session')
            selected,command=launcher.settings(args,ROOT,base)
            self.assertEqual(selected,journal.resolve())
            self.assertIn('--enable-configurable-rules',command);self.assertIn('--enable-v2-session',command)
            self.assertNotIn('--enable-motion',command)
            for options in [('--enable-v2-session',),('--enable-configurable-rules',),('--enable-configurable-rules','--port','18781'),('--enable-configurable-rules','--port','18781','--journal-dir',str(base/'runtime/network_private'))]:
                with self.subTest(options=options),self.assertRaises(ValueError):
                    launcher.settings(self.args(*options),ROOT,base)

if __name__ == '__main__':
    unittest.main()
