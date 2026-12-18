"""Host contact is evidence only for the project that actually answered."""
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from vcpn import service, user_mcp, workspace as ws


class WorkspaceSeen(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        base = Path(temp.name).resolve()
        home = base / 'home'
        home.mkdir()
        for overlay in (patch.dict(os.environ, VCPN_HOME=str(base / 'private'),
                                   CODEX_HOME=str(home / 'codex-config')),
                        patch.object(Path, 'home', return_value=home),
                        patch('vcpn.user_mcp.shutil.which', return_value='host'),
                        patch('vcpn.engine_discovery.find', return_value=[]),
                        patch('vcpn.user_apps.scan', return_value=[]),
                        patch('vcpn.user_apps.engine_origins', return_value=[])):
            overlay.start()
            self.addCleanup(overlay.stop)
        for key in ('CLAUDE_CONFIG_DIR', 'OPENCODE_CONFIG', 'OPENCODE_CONFIG_DIR',
                    'OPENCODE_CONFIG_CONTENT', 'CURSOR_CONFIG_DIR', 'XDG_CONFIG_HOME'):
            os.environ.pop(key, None)
        self.apps = []
        for directory in ('first', 'second'):
            root = base / directory
            root.mkdir()
            folder = ws.open_store(root, create=True)
            ws.settings(root, folder, create=True)
            app = service.Service(root, folder)
            self.addCleanup(app.stop)
            self.apps.append(app)
        self.a, self.b = self.apps
        self.change(self.a, 'apply_devices')

    @staticmethod
    def device(app):
        return next(row for row in app.action('devices', {})['items'] if row['id']=='claude')

    def change(self, app, op):
        selected = [dict(id='claude', fingerprint=self.device(app)['fingerprint'])]
        app.action(op, dict(consent=True, selected=selected))

    def check_contact(self, app, stage, overridden=False):
        for entry in (self.device(app), app.status()['profiles'][0]):
            self.assertEqual(entry['project_override'], overridden)
            self.assertEqual((entry['seen'] or {}).get('stage'), stage)

    def connect_host(self, app):
        with patch.object(Path, 'cwd', return_value=app.root):
            session = user_mcp.UserSession('claude')
        session.rpc(dict(jsonrpc='2.0', method='initialize', id=0,
                         params={'protocolVersion':'2025-06-18'}))
        session.rpc(dict(jsonrpc='2.0', method='notifications/initialized'))
        return session

    def test_no_other_projects_signal_or_stale_status_after_reconnect(self):
        a = self.connect_host(self.a)
        self.assertFalse(a.call()['isError'])
        self.check_contact(self.a, 'requested')
        self.check_contact(self.b, None)
        self.assertFalse(any(e['kind'].startswith('mcp.') for e in self.b.status()['activity']['events']))
        self.connect_host(self.b)
        self.check_contact(self.b, 'initialized')
        self.check_contact(self.a, 'requested')
        self.change(self.b, 'remove_devices')
        self.change(self.a, 'apply_devices')
        self.check_contact(self.b, None)
        self.check_contact(self.a, None)

    def test_local_override_suppresses_activity_without_blocking_user_disconnect(self):
        host = self.connect_host(self.a)
        self.check_contact(self.a, 'initialized')
        local = self.a.root / '.mcp.json'
        original = b'{"mcpServers":{"vcpn":{}}}'
        local.write_bytes(original)
        self.assertTrue(host.call()['isError'])
        self.check_contact(self.a, None, overridden=True)
        self.check_contact(self.b, None)
        self.change(self.a, 'remove_devices')
        self.assertEqual(local.read_bytes(), original)
        self.assertEqual(self.device(self.a)['status'], 'conflict')
        self.assertFalse(user_mcp.registered())

    def test_unscoped_records_do_not_imply_a_call(self):
        ws.save(user_mcp._seen('claude'), dict(stage='requested', at=100))
        self.check_contact(self.a, None)
        self.check_contact(self.b, None)
        with patch('vcpn.user_mcp.time.time', return_value=12345):
            self.connect_host(self.b)
        self.check_contact(self.b, 'initialized')
        event = self.b.status()['activity']['events'][0]
        self.assertEqual((event['kind'], event['at']), ('mcp.initialized', 12345))
        self.check_contact(self.a, None)
