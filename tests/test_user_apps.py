"""Desktop discovery uses temporary host fixtures and never starts clients."""
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from vcpn import user_apps


class UserApps(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name).resolve()
        self.launch = self.home / 'Strata' / 'launch'
        self.user = self.home / 'settings'
        self.manifest = self.user / 'universal' / 'local-apps.json'
        for ctx in (patch('pathlib.Path.home', return_value=self.home),
                    patch.dict(os.environ, LOCALAPPDATA=str(self.home), VCPN_HOME=str(self.user)),
                    patch('vcpn.user_apps.shutil.which', return_value=None)):
            ctx.start()
            self.addCleanup(ctx.stop)

    def write(self, path, data):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data), encoding='utf-8')

    def profile(self, name='offline', **overrides):
        cfg = dict(exe='component:strata-engine', port=45000, host='127.0.0.1')
        cfg.update(overrides)
        self.write(self.launch / (name + '.json'), cfg)

    def test_only_loopback_launch_profiles_are_candidates(self):
        self.profile('no-port', port=True)
        self.profile('no-loopback', host='0.0.0.0')
        self.profile('not-strata', exe='other')
        self.profile('legacy', port=70000)
        self.profile('nonhost', host='remote.test')
        self.profile('history.choices')
        self.assertEqual(user_apps.engine_origins(), [])
        self.profile()
        candidate = dict(label='Strata', origin='http://127.0.0.1:45000', auth_required=True)
        self.assertEqual(user_apps.engine_origins(), [candidate])
        self.write(self.launch / 'offline.choices.json',
                   dict(access='local', port=45000, no_key=False, key='fixture'))
        self.assertEqual(user_apps.engine_origins(), [candidate])
        self.write(self.launch / 'offline.choices.json', dict(access='local', port=45000, no_key=True))
        self.assertEqual(user_apps.engine_origins(), [dict(candidate, auth_required=False)])
        (self.launch / 'offline.choices.json').write_text(
            '{"access":"local","port":45000,"no_key":false,"no_key":true}', encoding='utf-8')
        self.assertEqual(user_apps.engine_origins(), [candidate])
        self.write(self.launch / 'offline.choices.json', dict(access='local', port=45000, no_key=True))
        self.profile('same-port')
        self.assertEqual(user_apps.engine_origins(), [candidate])
        self.assertFalse(self.user.exists())

    def test_manual_installation_markers_never_run_or_write(self):
        marker = self.home / 'installed.txt'
        marker.write_bytes(b'unmodified')
        self.write(self.manifest, dict(apps=[
            dict(label='Local editor', marker=str(marker)), dict(label='Local editor', marker=str(marker)),
            dict(label='Unsafe', marker='../relative'), dict(label='Remote', marker='//remote/path/app'),
            dict(label='Missing', marker=str(self.home / 'missing')),
            dict(label='<script>', marker=str(marker)), None]))
        row, = user_apps.scan()
        self.assertEqual(row['label'], 'Local editor')
        self.assertTrue(row['detected'])
        self.assertEqual(row['status'], 'unavailable')
        self.assertNotIn('installed.txt', json.dumps(row))
        self.assertEqual(user_apps.registered(), [])
        with self.assertRaises(ValueError):
            user_apps.connect(row['id'], row['fingerprint'], 'http://127.0.0.1:6200', 'fixture')
        with self.assertRaises(ValueError):
            user_apps.disconnect(row['id'])
        self.assertEqual(marker.read_bytes(), b'unmodified')
        self.assertEqual(list(self.manifest.parent.iterdir()), [self.manifest])

    def test_client_packaging_and_invalid_metadata(self):
        extensions = self.home / '.vscode' / 'extensions'
        self.write(extensions / 'saoudrizwan.claude-dev-2' / 'package.json',
                   dict(publisher='saoudrizwan', name='claude-dev'))
        self.write(extensions / 'continue.continue-3' / 'package.json',
                   dict(publisher='Continue', name='continue'))
        self.write(self.manifest, [])
        self.write(self.launch / 'invalid.json', 8)
        self.assertEqual(user_apps.engine_origins(), [])
        with patch('vcpn.user_apps.shutil.which', return_value='open-webui'):
            self.assertEqual({row['id'] for row in user_apps.scan()},
                             {'open-webui', 'cline', 'continue'})
