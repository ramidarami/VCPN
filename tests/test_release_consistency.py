"""Cross-client checks using private temporary profiles."""
import json
from argparse import Namespace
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

    def test_keep_package_removes_hooks_and_project_enrollment(self):
        self.enroll()
        original = b'{"theme":"dark","hooks":{"Stop":[{"hooks":[{"type":"command","command":"echo user"}]}]}}'
        self.settings.write_bytes(original)
        plugin.manage_claude(True)
        data = ws.load(self.settings)
        data['unrelated'] = 'later user edit'
        ws.save(self.settings, data)
        installed = Path(launcher.__file__).resolve()
        with patch('importlib.metadata.distribution') as package, \
                patch.object(launcher, '_installed', return_value=str(installed)), \
                patch.object(launcher, '_remove_package') as remove:
            package.return_value.locate_file.return_value = installed
            package.return_value.version = 'test'
            args = Namespace(workspace=None, command='uninstall', yes=True, keep_package=True)
            self.assertEqual(launcher.execute(args), 0)
            self.assertEqual(launcher.execute(args), 0)
            remove.assert_not_called()
        self.assertFalse(agent.status(self.root)['registered'])
        self.assertEqual({**json.loads(original), 'unrelated':'later user edit'}, ws.load(self.settings))
        self.assertEqual(plugin.pending_hooks(), [])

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

    def test_resolved_sibling_preserves_warning_without_duplicate_stop(self):
        first, second = self.root/'one.ts', self.root/'two.ts'
        base = 'export function scale(value, factor = 7) { return value * factor; }'
        for path in (first,second):
            path.write_text(base,encoding='utf8')
        self.enroll()
        event = dict(cwd=str(self.root),session_id='contracts',tool_name='Edit')
        agent.event(dict(event,hook_event_name='UserPromptSubmit'))
        for path in (first,second):
            path.write_text(base.replace('= 7','= 1'),encoding='utf8')
        agent.event(dict(event,hook_event_name='PostToolUse'))
        first.write_text(base,encoding='utf8')
        post = agent.event(dict(event,hook_event_name='PostToolUse'))
        self.assertIn('two.ts',str(post))
        self.assertEqual(agent.event(dict(event,hook_event_name='Stop')), {})
        self.assertEqual(agent.status(self.root)['state'],'violation')
        self.assertIn('two.ts',str(agent.event(dict(event,hook_event_name='SessionStart',session_id='new'))))

    def test_changed_surviving_file_keeps_stop(self):
        one, two = self.root/'a.ts', self.root/'b.ts'
        base = 'export function code(text, style = "abc") {return text;}'
        for path in (one,two):
            path.write_text(base,encoding='utf8')
        self.enroll()
        event = dict(cwd=str(self.root),session_id='contracts',tool_name='Edit')
        for path in (one,two):
            path.write_text(base.replace('abc','def'),encoding='utf8')
        agent.event(dict(event,hook_event_name='PostToolUse'))
        one.write_text(base,encoding='utf8')
        two.write_text(base.replace('abc','ghi'),encoding='utf8')
        agent.event(dict(event,hook_event_name='PostToolUse'))
        self.assertEqual(agent.event(dict(event,hook_event_name='Stop'))['decision'],'block')

    def test_js_body_not_claimed_as_verified(self):
        (self.root/'fees.py').unlink()
        js = self.root/'price.js'
        js.write_text('export const add = x => x + 1',encoding='utf8')
        self.enroll()
        js.write_text('export const add = x => x - 1',encoding='utf8')
        report = agent.status(self.root)
        self.assertEqual(report['state'],'intact')
        self.assertIn('No runtime',report['scope'])

    def test_replaced_argument_advice_is_masked_and_nonblocking(self):
        file = self.root/'printer.js'
        base = "import {draw} from './codec'; export const run=(page,{scale})=>draw(page,scale);"
        file.write_text(base,encoding='utf8')
        self.enroll()
        revised = base.replace('draw(page,scale)', 'draw(page,"internal-value")')
        file.write_text(revised,encoding='utf8')
        event = dict(cwd=str(self.root),session_id='advice',tool_name='Edit')
        output = agent.event(dict(event,hook_event_name='PostToolUse'))
        self.assertNotIn('internal-value',str(output))
        self.assertIn('draw(page, [literal])',str(output))
        self.assertIn('draw(page, scale)',str(output))
        self.assertEqual(agent.status(self.root)['state'],'review')
        self.assertEqual(self.compare(file.name,base,revised),'intact')
        self.assertEqual(agent.event(dict(event,hook_event_name='Stop')), {})

    def test_call_advice_requires_a_unique_preserved_binding(self):
        prefix = "import {put} from './cache'; function run(row, key) { "
        for expr,changed in [('put(row,key)', 'put(other,3)'),('put(row,key)', 'put(row,limit())'),
                             ('put(row,key); put(row,key)', 'put(row,3); put(row,key)'),
                             ('put(row,key)', 'put(row,key,3)'),('put(row,local)', 'put(row,3)'),
                             ('put(row,token)', 'put(row,3)'),
                             ('row.map(key=>put(row,key))','row.map(key=>put(row,3))')]:
            with self.subTest(expr=expr,changed=changed):
                contract=structural.Contract({'index.js':(prefix+expr+'}').encode()},agent.DEFAULT)
                notes=[]
                contract.compare({'index.js':(prefix+changed+'}').encode()},js_advice=notes)
                self.assertEqual(notes,[])

    def test_strict_boundary_review_does_not_hold_the_watcher_or_retrigger_stop(self):
        file=self.root/'display.ts'
        base='export function valid(p: Point, max: number) {return p.x < max;}'
        file.write_text(base,encoding='utf8')
        self.enroll()
        updated=base.replace(' < ',' <= ')
        file.write_text(updated,encoding='utf8')
        payload=dict(cwd=str(self.root),session_id='view',tool_name='Edit')
        start=agent.event(dict(payload,hook_event_name='SessionStart'))
        self.assertIn('p.x < max',str(start))
        self.assertIn('p.x <= max',str(start))
        self.assertEqual(self.compare(file.name,base,updated),'intact')
        self.assertEqual(agent.status(self.root)['state'],'review')
        (self.root/'fees.py').write_bytes(b'def charge(x): return x+2\n')
        self.assertNotIn('boundary_review',str(agent.event(dict(payload,hook_event_name='PostToolUse'))))
        self.assertEqual(agent.event(dict(payload,hook_event_name='Stop')), {})
        self.assertIn('boundary_review',str(agent.event(dict(payload,session_id='next',hook_event_name='SessionStart'))))
        file.write_text(base,encoding='utf8')
        # The Python edit is still present. Resolving one note cannot clear both.
        self.assertNotIn('cleared',str(agent.event(dict(payload,hook_event_name='PostToolUse'))))
        outstanding = agent.status(self.root)
        self.assertEqual(outstanding['state'],'review')
        self.assertEqual({r['path'] for r in outstanding['issues']},{'fees.py'})
        (self.root/'fees.py').write_bytes(b'def charge(x): return x\n')
        self.assertIn('cleared',str(agent.event(dict(payload,hook_event_name='PostToolUse'))))

    def test_ambiguous_private_and_computed_comparisons_are_skipped(self):
        base = """function check(item, cap) {
            return item[cap] > cap || item.a > cap || item.a > cap ||
                item.password > cap || item.b > read() || item.b > 14;
        }"""
        contract=structural.Contract({'check.js':base.encode()},agent.DEFAULT)
        advice=[]
        contract.compare({'check.js':base.replace(' > ',' >= ').encode()},js_advice=advice)
        self.assertEqual(advice,[])

    def test_both_changed_ends_reach_hook_and_contract_takes_priority(self):
        a=self.root/'size.ts'
        b=self.root/'page.mjs'
        left='export const resize=(w:number, ratio=4)=>w*ratio;'
        right="import {resize} from './size.ts'; export function paint(w, {ratio}) {return resize(w,ratio);}"
        a.write_text(left,encoding='utf8')
        b.write_text(right,encoding='utf8')
        self.enroll()
        a.write_text(left.replace(', ratio=4',''),encoding='utf8')
        b.write_text(right.replace('{ratio}', '{ratio, fast=false}').replace('w,ratio','w,812363'),encoding='utf8')
        event=dict(cwd=str(self.root),session_id='both',tool_name='Edit')
        reply=agent.event(dict(event,hook_event_name='UserPromptSubmit'))
        note=reply['hookSpecificOutput']['additionalContext']
        self.assertLess(note.index('size.ts'),note.index('page.mjs'))
        self.assertIn('resize(w, ratio)',note)
        self.assertNotIn('812363',note)
        self.assertEqual(agent.status(self.root)['state'],'violation')
        a.write_text(left,encoding='utf8')
        after=agent.event(dict(event,hook_event_name='PostToolUse'))
        self.assertIn('review notes still apply',str(after))
        self.assertNotIn('resize(w, ratio)',str(after))
        self.assertEqual(agent.event(dict(event,hook_event_name='Stop')), {})
        b.write_text(right.replace('{ratio}', '{ratio, fast=false}'),encoding='utf8')
        self.assertEqual(agent.status(self.root)['state'],'intact')

    def test_navigation_limits_paths_to_approved_changed_sources(self):
        names=['report.ts','secret.ts','untouched.ts']+[f'unit{i}.ts' for i in range(8)]
        for name in names:
            (self.root/name).write_text('export const ok = () => 1;',encoding='utf8')
        self.enroll()
        for name in names+['new.ts']:
            if name!='untouched.ts':
                (self.root/name).write_text('export const ok = () => 2;',encoding='utf8')
        (self.root/'fees.py').write_bytes(b'def charge(x): pass\n')
        report=agent.status(self.root)
        self.assertEqual(report['other_changed_files'],['report.ts']+[f'unit{i}.ts' for i in range(5)])
        self.assertIn('report.ts',agent._context(report))
        self.assertNotIn('secret.ts',agent._context(report))

    def test_advice_cannot_reopen_an_existing_violation(self):
        source=self.root/'limits.ts'
        base='export const choose=(x,y)=>x>y;'
        source.write_text(base,encoding='utf8')
        self.enroll()
        (self.root/'fees.py').write_bytes(b'def charge(x): pass\n')
        event=dict(cwd=str(self.root),session_id='review',tool_name='Edit')
        agent.event(dict(event,hook_event_name='UserPromptSubmit'))
        source.write_text(base.replace('x>y','x>=y'),encoding='utf8')
        self.assertIn('boundary_review',str(agent.event(dict(event,hook_event_name='PostToolUse'))))
        self.assertEqual(agent.event(dict(event,hook_event_name='Stop')), {})
        self.assertEqual(agent.status(self.root)['state'],'violation')

    def test_js_options_can_add_literal_defaults_without_breaking_old_contract(self):
        base = 'export function list({size = 2, page} = {}) { return size + page; }'
        added = base.replace('size = 2, page', 'details = false, size = 2, page, color = "blue"')
        self.assertEqual(self.compare('catalog.mjs', base, added), 'intact')

    def test_js_missing_forwarding_survives_an_unrelated_option_addition(self):
        base = ("import { resize as scale } from './codec';\n"
                "export const show = (items, {ratio: zoom} = {}) => items.map(pic => scale(pic, zoom));")
        changed = base.replace('ratio: zoom', 'ratio: zoom, dark = false').replace('pic, zoom','pic')
        guard = structural.Contract({'view.js':base.encode()}, agent.DEFAULT)
        issue, = guard.compare({'view.js':changed.encode()})['issues']
        self.assertEqual((issue['code'],issue['symbol'],issue['line']), ('forwarding','show',2))
        self.assertEqual((issue['approved_call'],issue['current_call']), ('scale(pic, zoom)','scale(pic)'))
        self.assertEqual(self.compare('view.js',base,changed.replace('scale(pic)','scale(pic, zoom)')), 'intact')

    def test_js_forwarding_ignores_unmatched_or_ambiguous_calls(self):
        head = "import { encode } from './a'; function send(data, format) { "
        for old, new in (
            ('encode(data, format)', 'encode(format, data)'),
            ('encode(data, format)', 'encode(other)'),
            ('encode(data, ...format)', 'encode(data)'),
            ('encode(data, format); encode(data)', 'encode(data); encode(data)'),
            ('encode(data, format)', 'encode(data); encode(data)'),
            ('encode(data, format, format)', 'encode(data, format)'),
            ('data.map(format => encode(data, format))', 'data.map(format => encode(data))'),
            ('data.map(encode => encode(data, format))', 'data.map(encode => encode(data))'),
            ('encode(data, format)', 'encode?.(data)'),
            ('encode(data, format)', 'encode(data, format, data)'),
            ('encode(data, external)', 'encode(data)'),
        ):
            with self.subTest(old=old,new=new):
                self.assertEqual(self.compare('send.js',head+old+'}',head+new+'}'),'intact')
        old = head+'encode(data, format)}'
        new = head.replace('./a','./b')+'encode(data)}'
        self.assertEqual(self.compare('send.js', old, new),'intact')

    def test_ts_local_forwarding_and_review_policy(self):
        source = ('function render(x: string, y: number, z: boolean) { return x; }\n'
                  'export function run(a: string,b: number,c: boolean) { return render(a,b,c); }')
        current = source.replace('render(a,b,c)', 'render(a,c)')
        contract = structural.Contract({'doc.ts':source.encode()},dict(agent.DEFAULT,lock=False))
        result = contract.compare({'doc.ts':current.encode()})
        self.assertEqual(result['state'],'review')
        issue, = result['issues']
        self.assertEqual((issue['approved_call'],issue['current_call']),('render(a, b, c)','render(a, c)'))

    def test_js_forwarding_does_not_expose_secret_arguments_or_literals(self):
        head = "import { openFile } from './io'; function run(file, apiKey, mode) { "
        for args in ('file, apiKey', 'file, "sensitive-test-only", mode', 'file, secret.key, mode'):
            self.assertEqual(self.compare('io.mjs',head+'openFile('+args+')}',
                                          head+'openFile(file)}'),'intact')

    def test_hook_keeps_forwarding_evidence_across_edits_and_context_refresh(self):
        a = self.root/'format.ts'
        b = self.root/'print.js'
        original = 'export function render(text: string, limit = 8) { return text.slice(0,limit); }'
        caller = "import { render } from './format'; export function output(text, limit) {return render(text, limit);}"
        a.write_text(original,encoding='utf-8')
        b.write_text(caller,encoding='utf-8')
        self.enroll()
        a.write_text(original.replace('= 8','= 6'),encoding='utf-8')
        b.write_text(caller.replace('return render(text, limit)','return render(text)'),encoding='utf-8')
        request = dict(cwd=str(self.root),session_id='fresh',tool_name='Edit')
        def message(name):
            return agent.event(dict(request,hook_event_name=name))['hookSpecificOutput']['additionalContext']
        first = message('SessionStart')
        self.assertIn('Keep fees stable',first)
        self.assertIn('approved_parameters',first)
        self.assertIn('render(text, limit)',first)
        a.write_text(original,encoding='utf-8')
        post = message('PostToolUse')
        self.assertIn('render(text, limit)',post)
        self.assertNotIn('approved_parameters',post)
        agent.event(dict(request,hook_event_name='PostCompact'))
        refreshed = message('UserPromptSubmit')
        self.assertIn('Keep fees stable',refreshed)
        self.assertIn('render(text, limit)',refreshed)
        b.write_text(caller,encoding='utf-8')
        self.assertIn('cleared',message('PostToolUse'))

    def test_ts_object_can_add_typed_optional_members(self):
        base = 'export const make = ({width}: {width: number}) => width;'
        for binding in ('shade', 'shade: tone = "blue"'):
            with self.subTest(binding=binding):
                added = base.replace('{width}', '{width, '+binding+'}').replace('width: number', 'width: number; shade?: string')
                self.assertEqual(self.compare('palette.ts', base, added), 'intact')

    def test_option_extension_does_not_hide_real_js_contract_changes(self):
        base = 'export function build({count = 2, mode = 4} = {}) { return count + mode; }'
        invalid = (
            '{count = 2, mode = 4, required} = {}',
            '{count = 3, mode = 4, trace = false} = {}',
            '{count = 2, trace = false} = {}',
            '{mode = 4, count = 2, trace = false} = {}',
            '{count: total = 2, mode = 4, trace = false} = {}',
            '{count = 2, mode = 4, trace = makeDefault()} = {}',
            '{count = 2, mode = 4, [key]: trace = false} = {}',
            '{count = 2, mode = 4, ...rest} = {}',
            '{count = 2, mode = 4, trace = false} = seed',
        )
        for current in invalid:
            with self.subTest(current=current):
                self.assertEqual(self.compare('factory.js', base, base.replace('{count = 2, mode = 4} = {}', current)), 'violation')

    def test_rest_property_and_required_ts_field_do_not_qualify(self):
        base = 'const parse = ({id, ...other}) => other;'
        changed = base.replace('id, ...other','id, extra = false, ...other')
        self.assertEqual(self.compare('rest.js', base, changed), 'violation')
        base = 'const parse = ({id}: {id: number}) => id;'
        for binding, member in (('tag = false','tag: boolean'), ('tag = getTag()','tag?: boolean')):
            with self.subTest(binding=binding, member=member):
                changed = base.replace('{id}', '{id, '+binding+'}').replace('id: number','id: number; '+member)
                self.assertEqual(self.compare('types.ts', base, changed), 'violation')

    def test_mixed_option_change_provides_reference_without_asking_to_drop_option(self):
        source = self.root/'layout.mjs'
        source.write_text('export function card({size = 2} = {}) { return size; }', encoding='utf-8')
        self.enroll()
        source.write_text('export function card({size = 3, compact = false} = {}) { return size; }', encoding='utf-8')
        report = agent.status(self.root)
        row, = report['issues']
        self.assertEqual((row['code'], row['level']), ('signature','violation'))
        self.assertEqual(row['keep_optional_options'], ['compact'])
        self.assertIn('size = 2', row['approved_contract_reference'])
        self.assertNotIn('approved_parameters', row)
        self.assertIn('Preserve the listed optional keys', agent._edit_feedback(report))

    def test_option_extension_does_not_bypass_an_explicit_contract_or_scope(self):
        base = 'export function list({size = 2} = {}) { return guard(size); }'
        modified = base.replace('size = 2','size = 2, details = false').replace('guard(size)','size')
        contract = structural.Contract({'a.js':base.encode()}, dict(agent.DEFAULT, calls='a.js:list -> guard'))
        issues = contract.compare({'a.js':modified.encode()})['issues']
        self.assertEqual([row['code'] for row in issues], ['missing_call'])
        scoped = structural.Contract({'a.js':base.encode()}, dict(agent.DEFAULT, scope='a.js:list'))
        self.assertEqual([row['code'] for row in scoped.compare({'a.js':modified.encode()})['issues']], ['scope'])
        self.assertEqual(self.compare('a.js', base, modified.removeprefix('export ')), 'violation')


class CallRuleRestore(unittest.TestCase):
    """Selective restore uses inert source files and never runs the example calls."""
    approved = b'def render(s): return s.strip()\n'
    sibling = b'def title(): return "new"\n'

    def prepare(self, original, changed, rules):
        from vcpn import core
        from vcpn.structure_store import Reference
        from vcpn.watch_store import Store
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        base = Path(temp.name).resolve()
        root = base / 'project'
        root.mkdir()
        self.path = root / 'lines.py'
        self.path.write_bytes(original + b'def title(): return "old"\n')
        ref = Reference(Store(root, base / 'private'))
        source = ref.store.scan()
        calls = '\n'.join('lines.py:' + rule for rule in rules)
        ref.enable(source, core.revision(source), dict(agent.DEFAULT, calls=calls))
        self.path.write_bytes(changed + self.sibling)
        self.source = ref.store.scan()
        ref.inspect(self.source)
        return ref

    def test_required_or_forbidden_call_alone_can_restore_owner(self):
        for code, rule, call, body in (
            ('missing_call', 'render -> s.strip', 's.strip', b'return s'),
            ('forbidden_call', 'render -> !trace', 'trace', b'return trace(s)'),
        ):
            with self.subTest(code=code):
                ref = self.prepare(self.approved, b'def render(s): ' + body + b'\n', [rule])
                issue, = ref.result['issues']
                self.assertEqual((issue['code'], issue['symbol']), (code, 'render → ' + call))
                self.assertEqual(ref.result['symbol_targets'], {'lines.py': ['render']})
                ref.restore(self.source, 'lines.py', symbol='render')
                self.assertEqual(self.path.read_bytes(), self.approved + self.sibling)
                self.assertEqual(ref.result['state'], 'intact')

    def test_multiple_calls_map_to_one_owner_and_keep_other_findings(self):
        original = self.approved + b'async def send(s): return await sink.put(s)\n'
        changed = b'def render(s): return trace(s)\nasync def send(s): return s\n'
        ref = self.prepare(original, changed, ['render -> s.strip', 'render -> !trace', 'send -> sink.put'])
        self.assertEqual(ref.result['symbol_targets'], {'lines.py': ['render', 'send']})
        ref.restore(self.source, 'lines.py', symbol='send')
        self.assertEqual(ref.result['symbol_targets'], {'lines.py': ['render']})
        self.assertEqual({x['symbol'] for x in ref.result['issues']}, {'render → s.strip', 'render → trace'})
        self.assertEqual(self.path.read_bytes(), changed.splitlines(True)[0] + original.splitlines(True)[1] + self.sibling)

    def test_unavailable_call_owners_do_not_offer_selective_restore(self):
        for prefix, body in (
            (b'', b'def render(s): return s\ndef render(s): return s\n'),
            (b'', b''),
            (b'', b'def render(s): return s\nunfinished = (\n'),
        ):
            with self.subTest(prefix=prefix, body=body):
                owner = 'View.render' if prefix.startswith(b'class') else 'render'
                ref = self.prepare(prefix + self.approved, prefix + body, [owner + ' -> s.strip'])
                self.assertEqual(ref.result['symbol_targets'], {})
                with self.assertRaises(ValueError):
                    ref.restore(self.source, 'lines.py', symbol='render')
                self.assertEqual(self.path.read_bytes(), prefix + body + self.sibling)

    def test_decorated_function_and_method_restore_without_touching_sibling(self):
        for prefix, owner in ((b'@(\n    decorate\n)\n','render'),
                              (b'class View:\n    @staticmethod\n    ','View.render')):
            with self.subTest(owner=owner):
                ref = self.prepare(prefix+self.approved, prefix+b'def render(s): return s\n', [owner+' -> s.strip'])
                self.assertEqual(ref.result['symbol_targets'], {'lines.py':[owner]})
                ref.restore(self.source,'lines.py',symbol=owner)
                self.assertEqual(self.path.read_bytes(),prefix+self.approved+self.sibling)

    def test_stale_call_restore_cannot_replace_a_later_save(self):
        ref = self.prepare(self.approved, b'def render(s): return s\n', ['render -> s.strip'])
        newer = self.path.read_bytes() + b'# new edit\n'
        self.path.write_bytes(newer)
        with self.assertRaises(ValueError):
            ref.restore(self.source, 'lines.py', symbol='render')
        self.assertEqual(self.path.read_bytes(), newer)

    def test_prewrite_validation_rejects_partial_or_new_damage(self):
        ref = self.prepare(self.approved, b'def render(s): return trace(s)\n', ['render -> s.strip', 'render -> !trace'])
        self.assertEqual(ref.result['symbol_targets'], {'lines.py': ['render']})
        for candidate in (b'def render(s): return s\n' + self.sibling, self.approved + b'def title(): pass\n'):
            with self.subTest(candidate=candidate), patch('vcpn.structure_store._replace_function', return_value=candidate):
                with self.assertRaises(ValueError):
                    ref.restore(self.source, 'lines.py', symbol='render')
                self.assertEqual(self.path.read_bytes(), self.source['lines.py'])

