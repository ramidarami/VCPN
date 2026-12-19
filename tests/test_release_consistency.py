"""Cross-client checks using private temporary profiles."""
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from vcpn import agent, launcher, plugin, structural, workspace as ws
from vcpn.service import Service


class Consistency(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name).resolve()
        self.root = self.base / 'project'
        self.root.mkdir()
        self.settings = self.base / 'settings.json'
        env = patch.dict(os.environ, VCPN_HOME=str(self.base / 'state'),
                         VCPN_CLAUDE_SETTINGS=str(self.settings),
                         CODEX_HOME=str(self.base / 'profile'))
        env.start()
        self.addCleanup(env.stop)
        (self.root / 'fees.py').write_bytes(b'def charge(x): return x\n')

    def enroll(self):
        agent.register(self.root, 'Keep fees stable')
        folder = ws.open_store(self.root)
        service = Service(self.root, folder)
        self.addCleanup(service.stop)
        return service

    def test_project_disconnect_revokes_agent(self):
        app = self.enroll()
        launcher._discard(self.root, app.folder)
        self.assertFalse(agent.status(self.root)['registered'])
        self.assertEqual(launcher._all(), [])
        reply = agent.event(dict(hook_event_name='SessionStart',session_id='another',cwd=str(self.root)))
        self.assertNotIn('Keep fees stable',str(reply))

    def test_reenrollment_is_not_skipped_by_disconnect_all(self):
        app = self.enroll()
        launcher._discard(self.root, app.folder)
        agent.register(self.root, 'New goal')
        self.assertEqual(launcher._all(), [(self.root, app.folder)])

    def test_claude_uninstall_exact_existing_content(self):
        original = b'\xef\xbb\xbf{ "theme" : "dark", "hooks":{} }\r\n'
        self.settings.write_bytes(original)
        plugin.manage_claude(True)
        plugin.manage_claude(True)
        plugin.remove_managed()
        self.assertEqual(self.settings.read_bytes(), original)
        self.assertEqual(plugin.pending_hooks(), [])

    def test_claude_modified_user_content_survives_cleanup(self):
        plugin.manage_claude(True)
        data = ws.load(self.settings)
        data['theme'] = 'light'
        user = dict(type='command',command='echo user')
        data['hooks']['Stop'][0]['hooks'].append(user)
        ws.save(self.settings, data)
        plugin.remove_managed()
        result = ws.load(self.settings)
        self.assertEqual(result['theme'], 'light')
        self.assertEqual(result['hooks']['Stop'][0]['hooks'], [user])
        self.assertEqual(set(result['hooks']), {'Stop'})

    def test_unrecognized_modified_hook_stops_removal(self):
        plugin.manage_claude(True)
        cfg = ws.load(self.settings)
        cfg['hooks']['Stop'][0]['hooks'][0]['args'].append('modified')
        ws.save(self.settings,cfg)
        with self.assertRaises(ValueError):
            plugin.remove_managed()
        self.assertEqual(ws.load(self.settings),cfg)
        self.assertEqual(len(plugin.pending_hooks()),1)

    def test_cleanup_all_claude_scopes(self):
        plugin.manage_claude(True)
        other = self.base / 'other.json'
        with patch.dict(os.environ, VCPN_CLAUDE_SETTINGS=str(other)):
            plugin.manage_claude(True)
        plugin.remove_managed()
        self.assertFalse(self.settings.exists() or other.exists())

    def test_codex_profile_mismatch_stops_uninstall(self):
        with patch.object(plugin,'_codex',side_effect=['{"marketplaces":[]}', '', '']):
            plugin.manage(True)
        with patch.dict(os.environ, CODEX_HOME=str(self.base/'other')), self.assertRaises(ValueError):
            plugin.remove_managed()
        self.assertEqual(len(plugin.pending_hooks()),1)

    def test_agent_updates_are_live_across_clients(self):
        app = self.enroll()
        agent.change(agent._locate(self.root),'remember','No rounding')
        agent.change(agent._locate(self.root),'next','Review totals')
        self.assertEqual(app.status()['config']['decisions'],'No rounding')
        self.assertEqual(json.loads(app.context('standard'))['next_task'],'Review totals')
        self.assertNotIn('next_task',json.loads(app.context('minimal')))
        app.action('memory',dict(goal='Review currency',decisions='Use integers',share=True))
        result = agent.status(self.root)
        self.assertEqual((result['goal'],result['decisions'],result['next']),
                         ('Review currency',['Use integers'],'Review totals'))

    def test_no_implicit_sharing_or_stale_overwrite(self):
        app = self.enroll()
        payload = dict(goal='Update',decisions='',memory_version=app.memory()['memory_version'])
        with self.assertRaises(ValueError):
            app.action('memory',payload)
        agent.change(agent._locate(self.root),'remember','Keep cents')
        with self.assertRaises(ValueError):
            app.action('memory',dict(payload,share=True))
        self.assertEqual(agent.status(self.root)['decisions'],['Keep cents'])

    def test_existing_console_notes_remain_separate(self):
        folder = ws.open_store(self.root,create=True)
        cfg = ws.settings(self.root,folder,create=True)
        ws.save(folder/'settings.json',dict(cfg,decisions='Do not share'))
        app = self.enroll()
        self.assertTrue(app.memory()['separate_notes'])
        self.assertNotIn('Do not share',str(agent.status(self.root)))

    def test_auto_gate_handles_suffixes_and_explicit_opt_out(self):
        app = self.enroll()
        app.guard._index_chat({'fees.py':(self.root/'fees.py').read_bytes()})
        self.assertTrue(app.relevant('fees.py에서 확인해 줘'))
        self.assertTrue(app.relevant('charge의 기준은?'))
        self.assertFalse(app.relevant('이 저장소와 관련 없는 질문입니다'))
        self.assertFalse(app.relevant('Unrelated to this project, what is a comet?'))

    def compare(self, filename, before, after):
        contract = structural.Contract({filename:before.encode()},agent.DEFAULT)
        return contract.compare({filename:after.encode()})['state']

    def test_python_class_fields(self):
        self.assertEqual(self.compare('line.py','class Line:\n    units: int\n',
                                     'class Line:\n    amount: int\n'),'violation')

    def test_ts_declarations(self):
        for code in ('export interface Line { units: number }', 'type Line = { units: number }'):
            self.assertEqual(self.compare('line.ts',code,code.replace('number','string')),'violation')
            self.assertEqual(self.compare('line.ts',code,'// docs\n'+code),'intact')

    def test_named_reexports(self):
        code = "export { charge } from './fees';"
        self.assertEqual(self.compare('main.js',code,code.replace('charge','charge as cost')),'violation')
        self.assertEqual(self.compare('main.js',code,code.replace('fees','other')),'violation')

    def test_js_body_not_claimed_as_verified(self):
        (self.root/'fees.py').unlink()
        js = self.root/'price.js'
        js.write_text('export const add = x => x + 1',encoding='utf8')
        self.enroll()
        js.write_text('export const add = x => x - 1',encoding='utf8')
        report = agent.status(self.root)
        self.assertEqual(report['state'],'intact')
        self.assertIn('No runtime',report['scope'])

