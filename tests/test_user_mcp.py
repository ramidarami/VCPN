"""No developer profiles, running clients or model calls are used here."""
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from vcpn import core, user_mcp as user, workspace as ws


class UserMCPTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name).resolve()
        self.home = self.base / 'sample home'
        self.home.mkdir()
        self.root = self.base / 'registered'
        self.root.mkdir()
        for overlay in (patch.object(Path, 'home', return_value=self.home),
                        patch('vcpn.user_mcp.shutil.which', return_value='host'),
                        patch.dict(os.environ, {'VCPN_HOME': str(self.home / 'private')})):
            overlay.start()
            self.addCleanup(overlay.stop)
        for key in ('CODEX_HOME', 'CURSOR_CONFIG_DIR', 'CLAUDE_CONFIG_DIR', 'OPENCODE_CONFIG',
                    'OPENCODE_CONFIG_DIR', 'OPENCODE_CONFIG_CONTENT', 'XDG_CONFIG_HOME'):
            os.environ.pop(key, None)

    def rows(self):
        return {row['id']: row for row in user.scan()}

    def connect(self, client):
        row = self.rows()[client]
        self.assertEqual(row['status'], 'available')
        self.assertTrue(user.connect(client, row['fingerprint']))

    def put(self, client, value):
        path = user._location(client)
        self.assertTrue(path.is_relative_to(self.home))
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(value)
        return path

    def test_detection_without_writes_or_disclosure(self):
        with patch('vcpn.user_mcp.shutil.which', return_value=None):
            self.assertEqual({r['status'] for r in user.scan()}, {'unavailable'})
            self.assertFalse(list(self.home.iterdir()))
            self.put('claude', b'{"other":"private value"}')
            rows = self.rows()
            self.assertTrue(rows['claude']['detected'])
            self.assertEqual(rows['claude']['status'], 'available')
            self.assertNotIn('private value', str(rows))
            self.assertNotIn(str(self.home), str(rows))
            self.assertFalse(ws.home().parent.exists())

    def test_absolute_interpreter_user_only_and_restore(self):
        for client in ('codex', 'opencode', 'cursor', 'claude'):
            with self.subTest(client=client):
                self.connect(client)
                self.assertEqual(user.registered(), [client])
                row = self.rows()[client]
                self.assertTrue(row['registered'])
                self.assertEqual(row['status'], 'registered')
                file = user._location(client)
                text = file.read_text(encoding='utf-8')
                self.assertNotIn('--workspace', text)
                self.assertNotIn('--share-task', text)
                expected = [sys.executable, '-I', '-B', '-m', 'vcpn', 'user-mcp', '--client', client]
                if client == 'opencode':
                    self.assertEqual(json.loads(text)['mcp']['servers']['vcpn']['command'], expected)
                elif client == 'codex':
                    self.assertIn(json.dumps(expected[0], ensure_ascii=False), text)
                    self.assertIn(json.dumps(expected[1:]), text)
                else:
                    entry = json.loads(text)['mcpServers']['vcpn']
                    self.assertEqual([entry['command'], *entry['args']], expected)
                self.assertTrue(user.disconnect(client))
                self.assertFalse(file.exists())
                self.assertFalse(user.disconnect(client))
                self.assertFalse(user.registered())
        self.assertEqual(list(self.home.iterdir()), [ws.home().parent])

    def test_byte_identical_and_changed_json(self):
        initial = b'\xef\xbb\xbf{\r\n"mcpServers": {"other":{"command":"local"}}, "private":"opaque"}\r\n'
        target = self.put('claude', initial)
        self.connect('claude')
        user.disconnect('claude')
        self.assertEqual(target.read_bytes(), initial)
        self.connect('claude')
        changed = target.read_bytes().replace(b'opaque', b'changed')
        target.write_bytes(changed)
        self.assertTrue(self.rows()['claude']['registered'])
        user.disconnect('claude')
        self.assertEqual(target.read_bytes(), initial.replace(b'opaque', b'changed'))

    def test_unregistered_or_shadowed_cwd_handshakes_without_tools(self):
        self.connect('cursor')
        with patch.object(Path, 'cwd', return_value=self.root):
            for blocked in ('unregistered', 'shadowed'):
                with self.subTest(case=blocked):
                    if blocked == 'shadowed':
                        folder = ws.open_store(self.root, create=True)
                        ws.settings(self.root, folder, create=True)
                        sub = self.root / '.cursor'
                        sub.mkdir()
                        (sub / 'mcp.json').write_bytes(b'{"mcpServers":{"vcpn":{}}}')
                    session = user.UserSession('cursor')
                    msg = dict(jsonrpc='2.0')
                    init = session.rpc(dict(msg, method='initialize', id=0, params={'protocolVersion':'2025-06-18'}))
                    self.assertIn('result', init)
                    self.assertIsNone(session.rpc(dict(msg, method='notifications/initialized')))
                    result = session.rpc(dict(msg, method='tools/list', id=1))
                    self.assertEqual(result['result']['tools'], [])
                    reply = session.rpc(dict(msg, id=2, method='tools/call', params={'name':'vcpn_progress'}))
                    self.assertEqual(reply['error']['code'], -32602)
                    self.assertNotIn(str(self.root), str(reply))
                    self.assertIsNone(self.rows()['cursor']['seen'])

    def test_custom_profile_is_pinned_and_bad_receipt_blocks_restore(self):
        default = self.put('codex', b'# preserve')
        custom = self.home / 'alternate profile'
        with patch.dict(os.environ, {'CODEX_HOME': str(custom)}):
            self.connect('codex')
            active = (custom/'config.toml').read_bytes()
        self.assertEqual(default.read_bytes(), b'# preserve')
        with self.assertRaises(ValueError):
            user.disconnect('codex')
        with patch.dict(os.environ, {'CODEX_HOME': str(custom)}):
            file = user._receipt('codex')
            receipt = file.read_bytes()
            file.write_bytes(b'null')
            self.assertEqual(self.rows()['codex']['status'], 'conflict')
            with self.assertRaises(ValueError):
                user.disconnect('codex')
            self.assertEqual((custom/'config.toml').read_bytes(), active)
            file.write_bytes(receipt)
            user.disconnect('codex')
            self.assertFalse(custom.exists())
        with patch.dict(os.environ, {'CODEX_HOME': 'relative/path'}):
            self.assertEqual(self.rows()['codex']['status'], 'conflict')
        self.assertEqual(default.read_bytes(), b'# preserve')

    @unittest.skipIf(user.formats.tomllib is None, 'Reading existing TOML needs tomli on Python 3.10')
    def test_toml_preserves_other_settings_and_edits(self):
        initial = b'# comments\r\n[mcp_servers.other]\r\ncommand = "different"\r\n[local]\r\nenabled = true'
        target = self.put('codex', initial)
        self.connect('codex')
        self.assertTrue(target.read_bytes().startswith(initial))
        user.disconnect('codex')
        self.assertEqual(target.read_bytes(), initial)
        self.connect('codex')
        target.write_bytes(target.read_bytes() + b'[later]\nretained = true\n')
        user.disconnect('codex')
        self.assertEqual(target.read_bytes(), initial + b'\n[later]\nretained = true\n')
        existing = b'[mcp_servers.vcpn]\ncommand = "already-owned"\n'
        target.write_bytes(existing)
        self.assertEqual(self.rows()['codex']['status'], 'conflict')
        with self.assertRaises(ValueError):
            user.connect('codex', '')
        self.assertEqual(target.read_bytes(), existing)

    def test_conflicts_stale_scan_and_modified_entry_are_not_overwritten(self):
        before = b'{"mcpServers":{"VCPN":{"command":"other"}}}'
        target = self.put('cursor', before)
        self.assertEqual(self.rows()['cursor']['status'], 'conflict')
        with self.assertRaises(ValueError):
            user.connect('cursor', '')
        self.assertEqual(target.read_bytes(), before)
        target.write_bytes(b'{}')
        stamp = self.rows()['cursor']['fingerprint']
        target.write_bytes(b'{ }')
        with self.assertRaises(ValueError):
            user.connect('cursor', stamp)
        self.assertEqual(target.read_bytes(), b'{ }')
        self.connect('cursor')
        ours = target.read_bytes()
        changed = ours.replace(b'user-mcp', b'other')
        target.write_bytes(changed)
        self.assertEqual(self.rows()['cursor']['status'], 'conflict')
        with self.assertRaises(ValueError):
            user.disconnect('cursor')
        self.assertEqual(target.read_bytes(), changed)
        self.assertEqual(user.registered(), ['cursor'])
        target.write_bytes(ours)
        user.disconnect('cursor')
        self.assertEqual(target.read_bytes(), b'{ }')

    def test_ambiguous_profiles_and_link_conflict(self):
        target = self.put('opencode', b'{}')
        target.with_suffix('.jsonc').write_bytes(b'{}')
        self.assertEqual(self.rows()['opencode']['status'], 'conflict')
        with patch.dict(os.environ, {'CLAUDE_CONFIG_DIR': str(self.home / 'different')}):
            self.assertEqual(self.rows()['claude']['status'], 'conflict')
        path = self.put('cursor', b'{}')
        try:
            os.link(path, path.with_suffix('.other'))
        except OSError:
            self.skipTest('No hard link support')
        self.assertEqual(self.rows()['cursor']['status'], 'conflict')

    def test_interrupted_connect_retains_recoverable_receipt(self):
        path = self.put('claude', b'{}')
        replace = user._replace

        def fail_on_profile(file, before, after):
            if file == path:
                raise OSError
            replace(file, before, after)

        with patch.object(user, '_replace', side_effect=fail_on_profile):
            with self.assertRaises(ValueError):
                self.connect('claude')
        self.assertEqual(path.read_bytes(), b'{}')
        self.assertEqual(user.registered(), ['claude'])
        self.assertTrue(user.disconnect('claude'))
        self.assertFalse(user.registered())

    def test_exact_bound_cwd_read_only_counts_no_duplicate_project_server(self):
        self.connect('claude')
        with patch.object(Path, 'cwd', return_value=self.root):
            self.assertEqual(user.UserSession('claude').tools, [])
            folder = ws.open_store(self.root, create=True)
            config = ws.settings(self.root, folder, create=True)
            config.update(goal='private words')
            ws.save(folder / 'settings.json', config)
            session = user.UserSession('claude')
            self.assertEqual([x['name'] for x in session.tools], ['vcpn_progress'])
            guard = dict(revision=core.revision({}), state='passed', passed=2, total=2, lost=0,
                         trace='private words')
            with patch('vcpn.console.signal', return_value=guard):
                report = session.call()
                self.assertFalse(report['isError'])
                self.assertNotIn('private words', str(report))
                self.assertEqual(json.loads(report['content'][0]['text'])['passed'], 2)
                self.assertEqual(self.rows()['claude']['seen']['stage'], 'requested')
            (self.root / '.mcp.json').write_text('{"mcpServers":{"vcpn":{}}}')
            self.assertEqual(user.UserSession('claude').tools, [])
            self.assertTrue(session.call()['isError'])
            (self.root / '.mcp.json').unlink()
            user.disconnect('claude')
            self.assertTrue(session.call()['isError'])
