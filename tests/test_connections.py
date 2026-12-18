"""Private temporary projects, no client processes or operator settings."""
from __future__ import annotations

import json
from pathlib import Path
import os
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from vcpn.connections import Connections
from vcpn import connections_config as cfg, core


class TestConnections(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        home = Path(temp.name).resolve()
        self.root = home / 'small project'
        self.root.mkdir()
        self.store = home / 'settings' / 'test_id'
        self.connections = Connections(self.root, self.store)
        finder = patch('vcpn.connections.shutil.which',
                       side_effect=lambda cli: 'example' if cli == 'claude' else None)
        finder.start()
        self.addCleanup(finder.stop)

    def write(self, name, data):
        path = self.root / name
        path.parent.mkdir(exist_ok=True, parents=True)
        path.write_bytes(data)
        return path

    def rows(self):
        return {r['id']: r for r in self.connections.scan()}

    def test_scan_only_and_discovery(self):
        rows = self.rows()
        self.assertEqual(set(rows), {'codex', 'claude', 'cursor', 'opencode'})
        self.assertTrue(rows['claude']['detected'])
        self.assertFalse(rows['cursor']['detected'])
        self.assertFalse(self.store.exists())
        self.assertFalse(any(self.root.iterdir()))
        self.write('.cursor/mcp.json', b'{"note":"private example"}')
        rows = self.rows()
        self.assertTrue(rows['cursor']['detected'])
        self.assertNotIn('private example', str(rows))
        self.assertFalse(self.store.exists())

    def test_default_fresh_ownership_then_complete_disconnect(self):
        self.write('main.py', b'pass\n')
        before = core.revision(core.sources(self.root))
        for tool, row in self.rows().items():
            with self.subTest(client=tool):
                self.assertTrue(self.connections.connect(tool))
                self.assertFalse(self.connections.connect(tool))
                active = self.rows()[tool]
                self.assertEqual(active['status'], 'registered')
                self.assertTrue(active['registered'])
                self.assertFalse(active['share_task'])
                text = (self.root / row['path']).read_text(encoding='utf-8')
                self.assertNotIn(str(self.root), text)
                self.assertNotIn('share-task', text)
                self.assertIn('"--workspace", "test_id", "mcp", "--client", "' + tool + '"', text)
                if tool == 'opencode':
                    entry = json.loads(text)['mcp']['servers']['vcpn']
                    self.assertEqual(set(entry), {'type', 'command'})
                    self.assertEqual(entry['command'][0], 'vcpn')
                    self.assertEqual(entry['type'], 'local')
                elif tool != 'codex':
                    entry = json.loads(text)['mcpServers']['vcpn']
                    self.assertEqual(entry['type'], 'stdio')
                    self.assertEqual(entry['command'], 'vcpn')
                self.assertEqual(core.revision(core.sources(self.root)), before)
        self.assertEqual(len(self.connections.registered()), 4)
        for tool in self.connections.registered():
            self.assertTrue(self.connections.disconnect(tool))
            self.assertFalse(self.connections.disconnect(tool))
        self.assertEqual(self.connections.registered(), [])
        self.assertEqual([p.name for p in self.root.iterdir()], ['main.py'])

    def test_fresh_codex_even_without_toml_parser(self):
        with patch.object(cfg, 'tomllib', None):
            self.connections.connect('codex')
            self.assertTrue(self.rows()['codex']['registered'])
            self.connections.disconnect('codex')
            path = self.write('.codex/config.toml', b'model = "local"')
            with self.assertRaises(ValueError):
                self.connections.connect('codex')
            self.assertEqual(path.read_bytes(), b'model = "local"')

    def test_explicit_sharing_never_overwrites_a_registered_policy(self):
        self.connections.connect('claude', True)
        path = self.root / '.mcp.json'
        before = path.read_bytes()
        self.assertIn(b'--share-task', before)
        self.assertTrue(self.rows()['claude']['share_task'])
        with self.assertRaises(ValueError):
            self.connections.connect('claude')
        self.assertEqual(path.read_bytes(), before)
        self.connections.disconnect('claude')
        self.assertFalse(path.exists())

    def test_existing_bytes_including_bom_and_newlines_restored(self):
        before = b'\xef\xbb\xbf{\r\n "mcpServers" : { "earlier": {"args": []} }, "other": true\r\n}\r\n'
        path = self.write('.mcp.json', before)
        self.connections.connect('claude')
        updated = json.loads(path.read_bytes())
        self.assertEqual(updated['mcpServers']['earlier'], {'args': []})
        self.assertTrue(updated['other'])
        self.connections.disconnect('claude')
        self.assertEqual(path.read_bytes(), before)

    def test_codex_preserves_changes_to_neighbouring_tables(self):
        if cfg.tomllib is None:
            with self.assertRaises(ValueError):
                self.write('.codex/config.toml', b'model="local"')
                self.connections.connect('codex')
            return
        original = b'# retained\n[mcp_servers.other]\ncommand="example"\n'
        path = self.write('.codex/config.toml', original)
        self.connections.connect('codex')
        self.assertEqual(set(cfg.tomllib.loads(path.read_text())['mcp_servers']), {'other', 'vcpn'})
        extra = b'[mcp_servers.new]\ncommand="other"\n'
        path.write_bytes(path.read_bytes() + extra)
        self.connections.disconnect('codex')
        self.assertEqual(path.read_bytes(), original + extra)

    def test_open_code_preserves_root_file_and_jsonc_comments(self):
        other = self.write('opencode.json', b'{"mcp":{"servers":{"other":{"type":"local","command":["demo"]}}}}')
        raw = other.read_bytes()
        origin = b'{\n// greeting\n"other":"xxx,]//", "mcp":{/* preserve */ "timeout":100,},\n}'
        path = self.write('.opencode/opencode.jsonc', origin)
        self.connections.connect('opencode')
        self.assertIn(b'/* preserve */', path.read_bytes())
        self.assertIn(b'xxx,]//', path.read_bytes())
        self.assertEqual(self.rows()['opencode']['path'], '.opencode/opencode.jsonc')
        self.connections.disconnect('opencode')
        self.assertEqual(other.read_bytes(), raw)
        self.assertEqual(path.read_bytes(), origin)

    def test_new_root_opencode_server_conflict_blocks_shadowing(self):
        path = self.write('opencode.jsonc', b'{"mcp":{"servers":{"vcpn":{"type":"local","command":["other"]}}}}')
        before = path.read_bytes()
        self.assertEqual(self.rows()['opencode']['status'], 'conflict')
        with self.assertRaises(ValueError):
            self.connections.connect('opencode')
        self.assertFalse((self.root / '.opencode').exists())
        self.assertEqual(path.read_bytes(), before)

    def test_preserve_unrelated_settings_when_host_reformats(self):
        self.connections.connect('cursor')
        path = self.root / '.cursor/mcp.json'
        entry = json.loads(path.read_bytes())['mcpServers']['vcpn']
        for keys in (['first', 'vcpn', 'last'], ['first', 'vcpn'], ['vcpn', 'last'], ['vcpn']):
            with self.subTest(keys=keys):
                data = {'opt': 'keep', 'mcpServers': {k: entry if k == 'vcpn' else {} for k in keys}}
                path.write_text(json.dumps(data, indent=2))
                self.assertTrue(self.rows()['cursor']['registered'])
                self.connections.disconnect('cursor')
                del data['mcpServers']['vcpn']
                self.assertEqual(json.loads(path.read_bytes()), data)
                self.connections.connect('cursor')

    def test_changed_entry_never_rolled_back_by_force(self):
        self.connections.connect('claude')
        path = self.root / '.mcp.json'
        changed = path.read_bytes().replace(b'--workspace', b'--other')
        path.write_bytes(changed)
        self.assertEqual(self.rows()['claude']['status'], 'changed')
        with self.assertRaises(ValueError):
            self.connections.disconnect('claude')
        self.assertEqual(path.read_bytes(), changed)
        self.assertEqual(self.connections.registered(), ['claude'])
        path.write_bytes(b'{"other":1}')
        self.connections.disconnect('claude')
        self.assertEqual(path.read_bytes(), b'{"other":1}')

    def test_invalid_or_ambiguous_inputs(self):
        for data in (b'bad', b'{"mcpServers": null}', b'{"mcpServers":{}, "mcpServers":{}}',
                     b'{"mcpServers":{"VCPN": {"private":"message"}}}', b'[]'):
            with self.subTest(data=data):
                path = self.write('.mcp.json', data)
                with self.assertRaisesRegex(ValueError, 'MCP settings') as caught:
                    self.connections.connect('claude')
                self.assertNotIn('private', str(caught.exception))
                self.assertEqual(path.read_bytes(), data)
                self.assertEqual(self.connections.registered(), [])

    def test_nonregular_and_hardlink_rejected(self):
        path = self.write('outside', b'{}')
        target = self.root / '.mcp.json'
        try:
            os.link(path, target)
        except OSError:
            # Some Windows profiles disallow link creation. Reproduce the
            # same metadata at the read boundary in those environments.
            target.write_bytes(path.read_bytes())
        (self.root / '.cursor').mkdir()
        (self.root / '.cursor/mcp.json').mkdir()
        with self.assertRaises(ValueError):
            self.connections.connect('cursor')
        lstat = Path.lstat
        def linked(file):
            info = lstat(file)
            if file == target and info.st_nlink == 1:
                return SimpleNamespace(st_nlink=2, st_mode=info.st_mode)
            return info
        with patch.object(Path, 'lstat', linked), self.assertRaises(ValueError):
            self.connections.connect('claude')
        self.assertEqual(path.read_bytes(), b'{}')
        self.assertEqual(target.read_bytes(), b'{}')

    def test_backup_tampering_blocks_cleanup(self):
        self.connections.connect('codex')
        file = self.root / '.codex/config.toml'
        expected = file.read_bytes()
        (self.store / 'mcp-codex.json').write_bytes(b'{}')
        with self.assertRaises(ValueError):
            self.connections.disconnect('codex')
        self.assertEqual(file.read_bytes(), expected)

    def test_disconnected_project_path_reuse_cannot_restore_into_different_directory(self):
        self.connections.connect('claude')
        content = (self.root / '.mcp.json').read_bytes()
        self.root.rename(self.root.with_name('other project'))
        self.root.mkdir()
        file = self.write('.mcp.json', content)
        self.assertEqual(self.rows()['claude']['status'], 'changed')
        with self.assertRaises(ValueError):
            self.connections.disconnect('claude')
        self.assertEqual(file.read_bytes(), content)

    def test_intervening_change_is_never_overwritten(self):
        path = self.write('.mcp.json', b'{}')
        write = core.atomic_write
        external = b'{"saved":"in another application"}'
        def race(at, data):
            write(at, data)
            if at.parent == self.store:
                path.write_bytes(external)
        with patch.object(core, 'atomic_write', race):
            with self.assertRaises(ValueError):
                self.connections.connect('claude')
        self.assertEqual(path.read_bytes(), external)
        self.assertTrue(self.connections.disconnect('claude'))
        self.assertEqual(path.read_bytes(), external)

    def test_disconnect_after_unrelated_jsonc_edits(self):
        path = self.write('.opencode/opencode.jsonc', b'{"mcp": {}, "value":"before"}')
        self.connections.connect('opencode')
        data = json.loads(path.read_bytes())
        entry = json.dumps(data['mcp']['servers']['vcpn']).encode()
        path.write_bytes(b'{"value":"after","mcp":{"servers":{/*local*/"vcpn":'+entry+b',}}}')
        self.connections.disconnect('opencode')
        self.assertEqual(path.read_bytes(), b'{"value":"after","mcp":{"servers":{/*local*/}}}')

    def test_old_opencode_schema_is_not_mixed_with_v2(self):
        raw = b'{"mcp":{"another":{"type":"local","command":["demo"]}}}'
        project = self.write('.opencode/opencode.json', raw)
        with self.assertRaises(ValueError):
            self.connections.connect('opencode')
        self.assertEqual(project.read_bytes(), raw)

    def test_interrupt_has_backup_on_either_side_of_write(self):
        path = self.write('.mcp.json', b'{"other":true}\n')
        original = path.read_bytes()
        write = core.atomic_write
        for when in ('before', 'after'):
            def interrupt(at, data):
                if at == path:
                    if when == 'after':
                        write(at, data)
                    raise OSError('Interrupted')
                write(at, data)
            with patch.object(core, 'atomic_write', interrupt):
                with self.assertRaises(ValueError):
                    self.connections.connect('claude')
            self.assertEqual(self.connections.registered(), ['claude'])
            self.connections.disconnect('claude')
            self.assertEqual(path.read_bytes(), original)

    def test_missing_workspace_id_or_bad_tool(self):
        for invalid in ('../x', '-h', 'share task'):
            with self.assertRaises(ValueError):
                Connections(self.root, self.store / invalid if invalid != '../x' else self.root / 'x')
        with self.assertRaises(ValueError):
            self.connections.connect('../other')
        self.assertFalse(self.store.exists())
