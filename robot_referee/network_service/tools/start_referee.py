"""Preflight + exec for C only. --check never constructs a coordinator or edits a journal."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import socket
import sys
import tempfile
import shutil
from datetime import datetime

ROOT = Path(__file__).resolve().parents[1]
BASE = Path.home() / 'roban_integration_20261203/Robot/robot_referee/network_service'
PROFILES = ('robot-motion', 'robot', 'mock')


def parser():
    p = argparse.ArgumentParser(description='Unified C referee launcher; existing services are never stopped.')
    p.add_argument('--profile', choices=PROFILES, default='robot-motion')
    p.add_argument('--check', action='store_true', help='Read-only startup checks; do not start server or alter journal')
    p.add_argument('--host', default='0.0.0.0')
    p.add_argument('--port', type=int, default=8780)
    p.add_argument('--thinking-action', choices=('think', 'look_at_person'), default='think')
    p.add_argument('--enable-card-search', action='store_true')
    p.add_argument('--listen-seconds', type=int, default=30)
    p.add_argument('--journal-dir', type=Path)
    p.add_argument('--enable-configurable-rules', action='store_true')
    p.add_argument('--enable-v2-session', action='store_true')
    return p


def settings(args, root=ROOT, base=BASE):
    if args.enable_v2_session and not args.enable_configurable_rules:
        raise ValueError('V2 session requires --enable-configurable-rules.')
    if args.enable_configurable_rules and (args.port == 8780 or args.journal_dir is None):
        raise ValueError('V2 candidate requires a separate port (e.g. --port 18781) and explicit --journal-dir.')
    if not 1 <= args.port <= 65535:
        raise ValueError('Port must be 1..65535.')
    if not 5 <= args.listen_seconds <= 120:
        raise ValueError('Listening window must be 5..120 seconds.')
    if args.profile != 'robot-motion' and (args.thinking_action != 'think' or args.enable_card_search):
        raise ValueError('Visual attention requires profile robot-motion.')
    journal = args.journal_dir or Path(os.environ.get('ROBAN_JOURNAL_DIR') or ((base if base.is_dir() else root) / 'runtime/network_private'))
    journal = journal.expanduser().resolve()
    if args.enable_configurable_rules:
        for stable in ((base/'runtime/network_private').resolve(), (root/'runtime/network_private').resolve()):
            if journal == stable or stable in journal.parents:
                raise ValueError('V2 candidate must not reuse the V1 journal directory.')
    command = [sys.executable, '-u', str(root / 'tools/run_referee_server.py'), '--host', args.host,
               '--port', str(args.port), '--journal-dir', str(journal), '--listen-seconds', str(args.listen_seconds)]
    if args.profile != 'mock':
        command.append('--enable-robot')
    if args.profile == 'robot-motion':
        command.extend(['--enable-motion', '--thinking-action', args.thinking_action])
    if args.enable_card_search:
        command.append('--enable-card-search')
    if args.enable_configurable_rules:command.append('--enable-configurable-rules')
    if args.enable_v2_session:command.append('--enable-v2-session')
    return journal, command


def check_port(host, port):
    # Probe all matching address families. No HTTP requests, task mutation, or process killing.
    addresses = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM, flags=socket.AI_PASSIVE)
    for family, kind, protocol, _, address in addresses:
        try:
            with socket.socket(family, kind, protocol) as probe:
                if os.name == 'nt':
                    probe.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
                probe.bind(address)
        except OSError:
            raise ValueError('Port %s is unavailable. Keep the current service running, or end the game and stop it yourself; this launcher never stops it.' % port) from None


def check_journal(journal):
    if journal.exists() and not journal.is_dir():
        raise ValueError('Journal path must be a directory.')
    existing = journal
    while not existing.exists():
        existing = existing.parent
    if not os.access(str(existing), os.W_OK):
        raise ValueError('Journal parent is not writable.')
    path = journal / 'network_private.json'
    if path.exists():
        try:
            with path.open(encoding='utf-8') as stream:
                data = json.load(stream)
            if not isinstance(data, dict):
                raise ValueError()
        except (OSError, ValueError):
            raise ValueError('Journal cannot be read as JSON. Original data has not been changed.') from None
        if not os.access(str(path), os.W_OK):
            raise ValueError('Journal file is not writable.')


def fingerprint(root):
    files = sorted((root / 'src/network_v1').glob('*.py'))
    files += [root / 'tools/run_referee_server.py', root / 'tools/start_referee.py', root / 'start_referee.sh']
    if not files or not (root / 'src/network_v1/managed.py').is_file():
        raise ValueError('C source directory is incomplete.')
    digest = hashlib.sha256()
    for path in files:
        if not path.is_file():
            raise ValueError('C startup files are missing.')
        digest.update(str(path.relative_to(root)).replace('\\', '/').encode())
        digest.update(path.read_bytes().replace(b'\r\n', b'\n'))
    return digest.hexdigest()[:12]


def preflight(args, root=ROOT, base=BASE):
    journal, command = settings(args, root, base)
    tokens = [os.environ.get('ROBAN_TOKEN_' + role, '') for role in 'ABCD']
    if not all(tokens) or len(set(tokens)) != 4:
        raise ValueError('Load four nonempty, distinct ROBAN_TOKEN_A/B/C/D values. Token values are never printed.')
    if sys.version_info < (3, 8):
        raise ValueError('Python 3.8 or later is required.')
    try:
        from PIL import Image  # noqa: F401
    except ImportError:
        raise ValueError('Pillow is missing in the selected virtual environment.') from None
    build = fingerprint(root)
    check_journal(journal)
    check_port(args.host, args.port)
    return dict(journal=journal, command=command, build=build)


def backup_journal(journal):
    source = journal / 'network_private.json'
    if not source.is_file():
        return None
    folder = journal / 'startup_backups'
    folder.mkdir(mode=0o700, exist_ok=True)
    descriptor, name = tempfile.mkstemp(prefix='journal-' + datetime.now().strftime('%Y%m%d-%H%M%S-'), suffix='.json', dir=str(folder))
    path = Path(name)
    try:
        with os.fdopen(descriptor, 'wb') as target, source.open('rb') as origin:
            shutil.copyfileobj(origin, target)
        return path
    except OSError:
        path.unlink()
        raise


def main(argv=None):
    p = parser()
    args = p.parse_args(argv)
    try:
        result = preflight(args)
    except (ValueError, OSError) as error:
        # Validation messages contain no token or journal contents.
        print('C start refused: ' + (str(error) if isinstance(error, ValueError) else 'Cannot inspect startup files or network binding.'), file=sys.stderr)
        return 2
    print('C directory:', ROOT)
    print('C version (source fingerprint):', result['build'])
    print('Python:', sys.executable)
    print('Token source:', os.environ.get('ROBAN_START_TOKEN_SOURCE', 'terminal environment'), '(values hidden)')
    print('Profile:', args.profile, '| thinking:', args.thinking_action, '| card search:', args.enable_card_search)
    print('Configurable rules:', args.enable_configurable_rules, '| V2 session:', args.enable_v2_session)
    print('Journal:', result['journal'])
    print('Console: http://<robot-IP>:%s/console/' % args.port)
    print('Startup checks passed; A/B/D readiness and device quality are checked separately.')
    if args.check:
        print('CHECK ONLY: no server started, no journal changed.')
        return 0
    try:
        saved = backup_journal(result['journal'])
    except OSError:
        print('C start refused: cannot back up the existing journal; original data is preserved.', file=sys.stderr)
        return 2
    if saved:
        print('Journal backup:', saved)
    print('Starting C; A/B/D must reconnect with new instance IDs. Ctrl+C stops only this C process.', flush=True)
    os.execv(sys.executable, result['command'])
    return 0


if __name__ == '__main__':
    sys.exit(main())
