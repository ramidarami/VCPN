"""Unit and end-to-end tests for JS/TS structural checks and multi-host plugin adapters."""
from __future__ import annotations

import json
import os
import shlex
import subprocess
import sys
import sysconfig
import venv
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from vcpn import agent, cli, core, plugin, structural
from vcpn.watch import Guard


class JSStructuralTests(unittest.TestCase):
    def _contract(self, files, **rules):
        policy = {'lock': True, 'scope': '', 'imports': '', 'calls': ''}
        policy.update(rules)
        return structural.Contract({k: v.encode('utf-8') for k, v in files.items()}, policy)

    def test_rejects_balanced_invalid_expression(self):
        contract = self._contract({'a.js': 'function run() { return 2; }'})
        result = contract.compare({'a.js': b'function run() { const x = ; return 2; }'})
        self.assertEqual([(i['code'], i['line']) for i in result['issues']], [('syntax', 1)])

    def test_valid_tsx_and_arrow_signature(self):
        original = 'export const Card = (name: string) => <main><span>{name}</span></main>;'
        contract = self._contract({'view.tsx': original})
        self.assertEqual(contract.compare({'view.tsx': original.encode()})['state'], 'intact')
        self.assertEqual(contract.compare({'view.tsx': original.replace(
            '<span>{name}</span>', '<div>{name}</div>').encode()})['state'], 'intact')
        broken = original.replace('(name: string)', '(name: number)')
        result = contract.compare({'view.tsx': broken.encode()})
        self.assertIn(('signature', 'Card'), {(i['code'], i['symbol']) for i in result['issues']})
        arrow = self._contract({'a.js': 'export const inc = n => n + 1;'})
        result = arrow.compare({'a.js': b'export const inc = (n, step) => n + step;'})
        self.assertEqual([(i['code'], i['symbol']) for i in result['issues']], [('signature', 'inc')])

    def test_export_and_generic_change_are_detected(self):
        original = 'export function convert<T extends number>(value: T): T { return value; }'
        contract = self._contract({'a.ts': original})
        for change in (original.removeprefix('export '), original.replace('extends number', 'extends string')):
            with self.subTest(change=change):
                result = contract.compare({'a.ts': change.encode()})
                self.assertEqual([(i['code'], i['symbol']) for i in result['issues']], [('signature', 'convert')])
        named = self._contract({'a.mjs': 'function work() { return 1; } export { work as run };'})
        result = named.compare({'a.mjs': b'function work() { return 1; } export { work as start };'})
        self.assertEqual([(i['code'], i['symbol']) for i in result['issues']], [('signature', 'work')])

    def test_scope_and_parser_unavailable(self):
        base = {'a.ts': 'const n = 2; export function size() { return n; }'}
        contract = self._contract(base, scope='a.ts:size')
        source = {'a.ts': base['a.ts'].replace('return n', 'return n + 1').encode()}
        self.assertEqual(contract.compare(source)['state'], 'intact')
        result = contract.compare({'a.ts': source['a.ts'].replace(b'n = 2', b'n = 3')})
        self.assertEqual([i['code'] for i in result['issues']], ['scope'])
        with patch.object(structural.js_structural, '_node', side_effect=structural.js_structural.ParserUnavailable):
            result = contract.compare(source)
            self.assertEqual(result['state'], 'violation')
            self.assertEqual([i['code'] for i in result['issues']], ['parser_unavailable'])
            with self.assertRaises(structural.js_structural.ParserUnavailable):
                self._contract(base)

    def test_sensitive_defaults_never_enter_status_or_hook_feedback(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            proj = root / 'app'
            proj.mkdir()
            source = proj / 'config.ts'
            sentinel = 'synthetic-only-VCPN-review'
            source.write_text(
                f'export function config(apiKey = "{sentinel}", password = 987654321, retries = 3) '
                '{ return retries; }', encoding='utf-8',
            )
            with patch.dict(os.environ, {'VCPN_HOME': str(root / 'state')}):
                payload = {'cwd': str(proj), 'session_id': 'redaction-test'}
                agent.event(dict(payload, hook_event_name='UserPromptSubmit', prompt='VCPN register: Preserve interface'))
                self.assertEqual(agent.status(proj)['state'], 'intact')
                source.write_text('export function config(retries = 5) { return retries; }', encoding='utf-8')
                post = agent.event(dict(payload, hook_event_name='PostToolUse', tool_name='Edit'))
                for data in (agent.status(proj), post):
                    output = json.dumps(data)
                    self.assertIn('signature', output)
                    self.assertIn('[value withheld]', output)
                    self.assertIn('retries = 3', output)
                    self.assertNotIn(sentinel, output)
                    self.assertNotIn('987654321', output)

    def test_js_ts_intact_and_signature_change(self):
        base = {
            'src/pricing.ts': (
                "import { roundHalfUp } from './math';\n"
                "export function calcTotal(price: number, qty = 1, discount?: number): number {\n"
                "  const raw = price * qty;\n"
                "  return roundHalfUp(raw - (discount ?? 0));\n"
                "}\n"
                "export const formatLabel = (code: string, prefix = 'INV'): string => `${prefix}-${code}`;\n"
                "export class CartService {\n"
                "  async checkout(userId: string, retry = 2): Promise<boolean> {\n"
                "    return retry > 0 && Boolean(userId);\n"
                "  }\n"
                "}\n"
            )
        }
        contract = self._contract(base)
        intact = contract.compare({k: v.encode('utf-8') for k, v in base.items()})
        self.assertEqual(intact['state'], 'intact')
        self.assertEqual(intact['issues'], [])

        # Break signature on function, arrow, and class method
        broken = base['src/pricing.ts'].replace('qty = 1', 'qty').replace("prefix = 'INV'", "prefix = 'ORD'").replace('retry = 2', 'retry: number')
        res = contract.compare({'src/pricing.ts': broken.encode('utf-8')})
        self.assertEqual(res['state'], 'violation')
        syms = {(i['code'], i['symbol']) for i in res['issues']}
        self.assertIn(('signature', 'calcTotal'), syms)
        self.assertIn(('signature', 'formatLabel'), syms)
        self.assertIn(('signature', 'CartService.checkout'), syms)

    def test_js_ts_removed_stub_and_syntax_error(self):
        base = {
            'app.tsx': (
                "export function renderCard(title: string): string {\n"
                "  const pattern = /hello\\/world/gi;\n"
                "  return `<div>${title.replace(pattern, 'ok')}</div>`;\n"
                "}\n"
                "export function helper(x: number): number {\n"
                "  return x + 1;\n"
                "}\n"
            )
        }
        contract = self._contract(base)

        # Stub regression + removed declaration
        stubbed = (
            "export function renderCard(title: string): string {\n"
            "  throw new Error('Not implemented');\n"
            "}\n"
        )
        res = contract.compare({'app.tsx': stubbed.encode('utf-8')})
        self.assertEqual(res['state'], 'violation')
        codes = {(i['code'], i['symbol']) for i in res['issues']}
        self.assertIn(('stub', 'renderCard'), codes)
        self.assertIn(('removed', 'helper'), codes)

        # Syntax error: unclosed brace / unterminated string
        bad_syntax = "export function renderCard(title: string): string {\n  return 'unclosed;\n}\n"
        syn = contract.compare({'app.tsx': bad_syntax.encode('utf-8')})
        self.assertEqual(syn['state'], 'violation')
        self.assertTrue(any(i['code'] == 'syntax' for i in syn['issues']))

    def test_js_ts_forbidden_import_and_call_rules(self):
        base = {
            'worker.js': (
                "import { validate } from './validator';\n"
                "export function processOrder(order) {\n"
                "  return validate(order);\n"
                "}\n"
            )
        }
        contract = self._contract(base, imports='child_process', calls='worker.js:processOrder -> validate')
        # Add forbidden import and drop required call
        mutated = (
            "import { exec } from 'child_process';\n"
            "export function processOrder(order) {\n"
            "  return exec(order);\n"
            "}\n"
        )
        res = contract.compare({'worker.js': mutated.encode('utf-8')})
        codes = {i['code'] for i in res['issues']}
        self.assertIn('forbidden_import', codes)
        self.assertIn('missing_call', codes)

    def test_js_ts_agent_hook_end_to_end_and_auto_relevance(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            proj = root / 'ts_app'
            proj.mkdir()
            vhome = root / 'vcpn_home'
            ts_file = proj / 'billing.ts'
            original = (
                "export function computeFee(amount: number, rate = 5): number {\n"
                "  return Math.floor((amount * rate) / 100);\n"
                "}\n"
            )
            ts_file.write_text(original, encoding='utf-8')
            with patch.dict(os.environ, {'VCPN_HOME': str(vhome)}):
                # Register via Claude Code-style hook payload (no turn_id!)
                reg = agent.event({
                    'hook_event_name': 'UserPromptSubmit',
                    'cwd': str(proj),
                    'session_id': 'claude-sess-1',
                    'prompt': 'VCPN register: Preserve TypeScript billing contract',
                })
                self.assertIn('hookSpecificOutput', reg)
                self.assertEqual(agent.status(proj)['state'], 'intact')

                # Break signature in TypeScript file
                ts_file.write_text(original.replace('rate = 5', 'rate: number'), encoding='utf-8')
                post = agent.event({
                    'hook_event_name': 'PostToolUse',
                    'cwd': str(proj),
                    'session_id': 'claude-sess-1',
                    'tool_name': 'Edit',
                })
                txt = json.dumps(post)
                self.assertIn('signature', txt)
                self.assertIn('computeFee(amount: number, rate = 5): number', txt)

                # Claude Code Stop hook (omits turn_id) triggers one repair check
                stop = agent.event({
                    'hook_event_name': 'Stop',
                    'cwd': str(proj),
                    'session_id': 'claude-sess-1',
                    'stop_hook_active': False,
                })
                self.assertEqual(stop.get('decision'), 'block')

                # Restore and verify findings clear
                ts_file.write_text(original, encoding='utf-8')
                cleared = agent.event({
                    'hook_event_name': 'PostToolUse',
                    'cwd': str(proj),
                    'session_id': 'claude-sess-1',
                    'tool_name': 'Edit',
                })
                self.assertIn('findings cleared', json.dumps(cleared))

                # Auto-relevance gate indexes JS/TS symbols
                guard = Guard(proj, vhome / 'w', lambda *a, **k: None)
                guard._index_chat(core.sources(proj))
                self.assertTrue(guard.chat_mentions('Please inspect computeFee in billing.ts'))
                self.assertTrue(guard.chat_mentions('Why is `computeFee` failing?'))
                self.assertFalse(guard.chat_mentions('What is the capital of Italy?'))


class MultiHostPluginTests(unittest.TestCase):
    def test_claude_code_install_preserves_existing_settings_and_removes_cleanly(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            vhome = root / 'vcpn_home'
            settings = root / 'claude_home' / 'settings.json'
            settings.parent.mkdir(parents=True)
            seed = {
                'theme': 'dark',
                'hooks': {
                    'PostToolUse': [
                        {'matcher': 'Bash', 'hooks': [{'type': 'command', 'command': 'echo user-hook'}]}
                    ]
                }
            }
            settings.write_text(json.dumps(seed, indent=2), encoding='utf-8')

            with patch.dict(os.environ, {'VCPN_HOME': str(vhome), 'VCPN_CLAUDE_SETTINGS': str(settings)}):
                # Install via CLI parser path
                args = cli.build_parser().parse_args(['plugin', 'install', '--host', 'claude-code'])
                self.assertEqual(plugin.execute(args), 0)
                installed = json.loads(settings.read_text(encoding='utf-8'))
                self.assertEqual(installed['theme'], 'dark')
                self.assertEqual(set(installed['hooks'].keys()), set(plugin.CLAUDE_EVENTS))
                # User's existing Bash hook is preserved alongside VCPN hook
                self.assertEqual(len(installed['hooks']['PostToolUse']), 2)
                self.assertEqual(installed['hooks']['PostToolUse'][0]['matcher'], 'Bash')

                # Idempotent re-install does not duplicate entries
                self.assertEqual(plugin.execute(args), 0)
                again = json.loads(settings.read_text(encoding='utf-8'))
                self.assertEqual(len(again['hooks']['PostToolUse']), 2)

                # Remove removes ONLY VCPN entries and keeps user's existing hook + theme
                rem_args = cli.build_parser().parse_args(['plugin', 'remove', '--host', 'claude-code'])
                self.assertEqual(plugin.execute(rem_args), 0)
                after = json.loads(settings.read_text(encoding='utf-8'))
                self.assertEqual(after['theme'], 'dark')
                self.assertEqual(after['hooks'], seed['hooks'])

    def test_claude_mixed_group_retains_unmanaged_handlers(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            home = root / 'state with spaces'
            settings = root / 'settings.json'
            unrelated = {'type': 'command', 'command': 'echo vcpn.plugin'}
            folded = {'type': 'command', 'command': 'echo formatting'}
            with patch.dict(os.environ, {'VCPN_HOME': str(home), 'VCPN_CLAUDE_SETTINGS': str(settings)}):
                own = plugin.claude_hooks()['PostToolUse'][0]['hooks'][0]
                old = {'type': 'command', 'command': shlex.join([own['command'], *own['args']])}
                different = dict(own, args=[*own['args'][:-1], str(home / 'another')])
                group = {'matcher': 'Edit', 'hooks': [folded, own, unrelated, old, different]}
                settings.write_text(json.dumps({'hooks': {'PostToolUse': [group]}}), encoding='utf-8')
                plugin.manage_claude(True)
                plugin.manage_claude(False)
                expected = dict(group, hooks=[folded, unrelated, different])
                self.assertEqual(json.loads(settings.read_text(encoding='utf-8')),
                                 {'hooks': {'PostToolUse': [expected]}})

    def test_generated_claude_argv_runs_with_spaces_and_unicode(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            environment = root / 'isolated 환경'
            builder = venv.EnvBuilder(with_pip=False)
            context = builder.ensure_directories(environment)
            builder.create(environment)
            site = Path(sysconfig.get_path('purelib', vars={'base': str(environment), 'platbase': str(environment)}))
            (site / 'local-vcpn.pth').write_text(
                f'import sys; sys.path.insert(0, {ascii(str(Path(plugin.__file__).resolve().parents[1]))})\n',
                encoding='ascii',
            )
            home = root / 'capsule 상태'
            with patch.dict(os.environ, {'VCPN_HOME': str(home)}), patch.object(
                sys, 'executable', context.env_exec_cmd,
            ):
                handler = plugin.claude_hooks()['UserPromptSubmit'][0]['hooks'][0]
            response = subprocess.run(
                [handler['command'], *handler['args']], input=json.dumps({
                    'hook_event_name': 'UserPromptSubmit', 'cwd': str(root), 'session_id': 'native-argv',
                    'prompt': 'VCPN status',
                }).encode(), capture_output=True, check=True, cwd=root, timeout=15,
            )
            output = json.loads(response.stdout)
            self.assertIn('hookSpecificOutput', output)
            self.assertNotIn('could not verify', str(output))

    def test_export_claude_and_mcp_bundles(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            vhome = root / 'vcpn_home'
            with patch.dict(os.environ, {'VCPN_HOME': str(vhome)}):
                c_dir = plugin.export(root / 'claude-out', host='claude-code')
                self.assertTrue((c_dir / '.claude' / 'settings.json').is_file())
                self.assertTrue((c_dir / '.mcp.json').is_file())
                c_cfg = json.loads((c_dir / '.claude' / 'settings.json').read_text(encoding='utf-8'))
                self.assertIn('PostToolUse', c_cfg['hooks'])

                m_dir = plugin.export(root / 'mcp-out', host='mcp')
                self.assertTrue((m_dir / '.mcp.json').is_file())
                m_cfg = json.loads((m_dir / '.mcp.json').read_text(encoding='utf-8'))
                self.assertIn('vcpn_guard', m_cfg['mcpServers'])


class ClaudeProfileTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.home = self.root / 'owner'
        self.default = self.home / '.claude' / 'settings.json'
        self.profile = self.root / '작업 profile'
        self.settings = self.profile / 'settings.json'
        self.project = self.root / 'project'
        self.project.mkdir()
        self.profile.mkdir()
        self.default.parent.mkdir(parents=True)
        self.default.write_bytes(b'{"theme": "default"}')
        self.original = b'\xef\xbb\xbf{ "theme": "dark", "hooks": {} }\r\n'
        self.settings.write_bytes(self.original)
        env = patch.dict(os.environ, VCPN_HOME=str(self.root / 'private'),
                         CLAUDE_CONFIG_DIR=str(self.profile))
        env.start()
        self.addCleanup(env.stop)
        os.environ.pop('VCPN_CLAUDE_SETTINGS', None)
        home = patch.object(Path, 'home', return_value=self.home)
        home.start()
        self.addCleanup(home.stop)

    def test_user_config_directory_install_and_remove(self):
        plugin.manage_claude(True)
        data = json.loads(self.settings.read_bytes())
        self.assertEqual(set(data['hooks']), set(plugin.CLAUDE_EVENTS))
        self.assertEqual(self.default.read_bytes(), b'{"theme": "default"}')
        plugin.manage_claude(False)
        self.assertEqual(self.settings.read_bytes(), self.original)
        self.assertEqual(plugin.pending_hooks(), [])

    def test_project_cli_never_redirects_to_user_override(self):
        os.environ['VCPN_CLAUDE_SETTINGS'] = str(self.settings)
        target = self.project / '.claude' / 'settings.json'
        for op in ('install', 'remove'):
            args = cli.build_parser().parse_args(['--project', str(self.project), 'plugin', op,
                                                 '--host', 'claude-code', '--scope', 'project'])
            self.assertEqual(plugin.execute(args), 0)
            self.assertEqual(target.is_file(), op == 'install')
            self.assertEqual(self.settings.read_bytes(), self.original)
            self.assertEqual(self.default.read_bytes(), b'{"theme": "default"}')

    def test_uninstall_follows_recorded_targets_after_switching_profiles(self):
        plugin.manage_claude(True)
        os.environ['CLAUDE_CONFIG_DIR'] = str(self.root / 'second')
        other = self.root / 'second' / 'settings.json'
        plugin.manage_claude(True)
        self.assertEqual(len(plugin.pending_hooks()), 2)
        del os.environ['CLAUDE_CONFIG_DIR']
        plugin.remove_managed()
        self.assertFalse(other.exists())
        self.assertEqual(self.settings.read_bytes(), self.original)
        self.assertEqual(self.default.read_bytes(), b'{"theme": "default"}')
        self.assertEqual(plugin.pending_hooks(), [])

    def test_ambiguous_user_target_fails_before_writing(self):
        for values in [
                {'CLAUDE_CONFIG_DIR': 'relative'},
                {'CLAUDE_CONFIG_DIR': str(self.profile / '..' / 'other')},
                {'VCPN_CLAUDE_SETTINGS': 'relative.json'},
                {'VCPN_CLAUDE_SETTINGS': str(self.default)}]:
            with self.subTest(values=values), patch.dict(os.environ, values):
                with self.assertRaises(ValueError):
                    plugin.manage_claude(True)
        self.assertEqual(self.settings.read_bytes(), self.original)
        self.assertEqual(self.default.read_bytes(), b'{"theme": "default"}')
        self.assertEqual(plugin.pending_hooks(), [])

    def test_project_cannot_be_user_profile_or_missing_directory(self):
        os.environ['CLAUDE_CONFIG_DIR'] = str(self.project / '.claude')
        for path in (self.home, self.project, self.root / 'missing'):
            with self.subTest(path=path), self.assertRaises(ValueError):
                plugin.manage_claude(True, scope='project', project=path)
        self.assertFalse((self.root / 'missing').exists())
        self.assertFalse((self.project / '.claude').exists())
        self.assertEqual(self.default.read_bytes(), b'{"theme": "default"}')
        self.assertEqual(plugin.pending_hooks(), [])


if __name__ == '__main__':
    unittest.main()
