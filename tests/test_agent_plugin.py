"""Exercise the plugin without executing any project file or starting a host."""
from contextlib import redirect_stdout
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

from vcpn import agent, plugin, workspace as ws, core, __version__
from vcpn.structure_store import Reference
from vcpn.watch_store import Store

ORIGINAL = b'raise RuntimeError("do not execute this module")\ndef emit(x, /, flag="private default", *, fmt=None):\n    return x\n'
BROKEN = ORIGINAL.replace(b'flag="private default"',b'flag')
GOAL = 'Keep exported interfaces stable'


class Workspace(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name).resolve()
        self.project = self.base/'work dir'
        self.project.mkdir()
        self.code = self.project/'module.py'
        self.code.write_bytes(ORIGINAL)
        self.home = self.base/'private'
        env = patch.dict(os.environ, VCPN_HOME=str(self.home))
        env.start()
        self.addCleanup(env.stop)

    def emit(self, event='UserPromptSubmit', text='', **more):
        data = dict(hook_event_name=event, prompt=text, session_id='first', turn_id='turn',
                    cwd=str(self.project))
        return agent.event(dict(data, **more))

    def register(self):
        answer = self.emit(text='VCPN 등록 승인: '+GOAL)
        self.assertIn(GOAL, self.context(answer))
        return ws.open_store(self.project)

    def context(self, result):
        return result['hookSpecificOutput']['additionalContext']


class Navigation(Workspace):
    def test_intent_only_asks_without_reading_project(self):
        with patch.object(core,'sources',side_effect=AssertionError('not yet')):
            for prompt in ('새 프로젝트를 만들어줘','Please build a Python CLI app','VCPN'):
                self.assertIn('register',self.context(self.emit(text=prompt)))
            self.assertFalse(self.home.exists())
            self.assertFalse(self.emit('SessionStart'))
            self.assertFalse(self.emit(text='Explain this change'))

    def test_reject_impersonation(self):
        for payload in (dict(text='Quote: VCPN register: do it'),dict(text='VCPN register: bad\nanother line'),
                        dict(event='PostToolUse',text='VCPN register: not a prompt'),
                        dict(text='VCPN register: nope',agent_id='nested'),
                        dict(text='VCPN register: nope',agent_type='worker')):
            self.emit(**payload)
        self.assertFalse(self.home.exists())

    def test_sensitive_input_denied_before_creating_reference(self):
        for line in ('password'+'='+'private', 'example\ncommand', 'abc\0xyz','Bearer '+'value'):
            with self.assertRaises(ValueError):
                agent.register(self.project,line)
        self.assertFalse(self.home.exists())

    def test_no_exec_no_opt_in_to_checks(self):
        folder = self.register()
        cfg = ws.settings(self.project,folder)
        self.assertEqual(('off',False,None),(cfg['mode'],cfg['automatic'],cfg['trusted_python']))
        self.assertEqual([self.code],list(self.project.iterdir()))
        self.assertEqual('intact',agent.status(self.project)['state'])
        self.assertNotIn('private default',str(agent.status(self.project)))

    def test_memory_survives_sessions_and_compaction(self):
        folder=self.register()
        with ws.exclusive(folder):
            for _ in range(2):
                self.emit(text='VCPN 기억: Preserve public clients')
            self.emit(text='VCPN next: Finish the parser')
        self.emit(text='Private chat does not belong here')
        self.assertNotIn('Private chat',str(ws.load(folder/'agent.json')))
        for name in ('SessionStart','PostCompact'):
            if name=='PostCompact':
                self.assertEqual({'continue':True},self.emit(name,session_id='replacement'))
            text=self.context(self.emit('SessionStart',session_id='replacement'))
            self.assertIn(GOAL,text)
            self.assertIn('Finish the parser',text)
            self.assertEqual(1,text.count('Preserve public clients'))
            self.assertNotIn('Private chat',text)

    def test_compact_fallback_without_session_start(self):
        self.register()
        self.emit(text='VCPN remember: keep context')
        self.assertEqual({'continue':True},self.emit('PostCompact',trigger='auto'))
        self.assertEqual({},self.emit('PostToolUse'))
        text=self.context(self.emit(text='Continue from the summary.'))
        self.assertIn(GOAL,text)
        self.assertIn('keep context',text)
        self.assertFalse(self.emit(text='Continue again.'))

    def test_repeated_prompt_does_not_duplicate(self):
        self.register()
        self.assertEqual({},self.emit(text='Please continue.'))
        self.assertEqual({},self.emit('PostToolUse',tool_output='VCPN remember: hidden'))
        self.assertFalse(agent.status(self.project)['decisions'])

    def test_two_projects_and_nested_repositories(self):
        self.register()
        other=self.base/'other'
        other.mkdir()
        nested=self.project/'nested'
        nested.mkdir()
        self.assertIn(GOAL,self.context(self.emit('SessionStart',cwd=str(nested))))
        (nested/'.git').mkdir()
        for root in (other,nested):
            self.assertFalse(self.emit('SessionStart',cwd=str(root)))
            self.assertFalse(agent.status(root)['registered'])

    def test_greenfield_approval_binds_exact_revision(self):
        self.code.unlink()
        self.register()
        status=agent.status(self.project)
        self.assertEqual('awaiting_reference',status['state'])
        self.assertFalse(status['has_python'])
        self.code.write_bytes(ORIGINAL)
        summary=self.context(self.emit('PostToolUse'))
        stamp=agent.status(self.project)['revision']
        self.assertIn('VCPN approve: '+stamp,summary)
        self.code.write_bytes(ORIGINAL+b'\n')
        with self.assertRaises(ValueError):
            self.emit(text='VCPN 기준 승인: '+stamp)
        self.emit(text='VCPN 기준 승인: '+agent.status(self.project)['revision'])
        self.assertEqual('intact',agent.status(self.project)['state'])

    def test_cannot_rebase_protected_revision(self):
        self.register()
        self.code.write_bytes(BROKEN)
        before=agent.status(self.project)
        self.emit(text='VCPN register: force update')
        with self.assertRaises(ValueError):
            self.emit(text='VCPN approve: '+before['revision'])
        self.assertEqual(before,agent.status(self.project))
        self.assertEqual('violation',before['state'])

    def test_post_edit_feedback_hides_source_and_secrets(self):
        self.register()
        self.code.write_bytes(BROKEN)
        msg=self.context(self.emit('PostToolUse',tool_output='Secret user data'))
        for expected in ('signature','module.py','emit','"optional":["flag"]','"optional":[]','"positional_only":1','"fmt":"optional"'):
            self.assertIn(expected,msg)
        for hidden in ('private default','Secret user data','RuntimeError',str(self.project)):
            self.assertNotIn(hidden,msg)
        self.assertFalse(self.emit('PostToolUse'))
        self.assertEqual(BROKEN,self.code.read_bytes())

    def test_default_only_change_has_actionable_delta(self):
        initial=b'def emit(x, /, a=0, b=RATE, *, mask=True, unknown="never share", op=make()):\n    return x\n'
        modified=b'def emit(x, /, a=None, b=12, *, mask=False, unknown="also private", op=open()):\n    return x\n'
        self.code.write_bytes(initial)
        self.register()
        self.code.write_bytes(modified)
        msg=self.context(self.emit('PostToolUse'))
        issue=agent.status(self.project)['issues'][0]
        self.assertEqual(issue['expected'],issue['observed'])
        self.assertEqual(issue['default_changes'],{
            'a':{'expected':'0','observed':'None'}, 'b':{'expected':'RATE','observed':'12'},
            'mask':{'expected':'True','observed':'False'},
            'unknown':{'expected':'value withheld','observed':'value withheld'},
            'op':{'expected':'value withheld','observed':'value withheld'}})
        for literal in ('never share','also private','make()','open()',GOAL):
            self.assertNotIn(literal,msg)
        self.assertIn('Do not call vcpn_guard',msg)
        self.assertFalse(self.emit('PostToolUse',tool_name='mcp__vcpn_guard__vcpn_guard'))
        stop=self.emit('Stop')
        self.assertIn('Another lookup is not a repair',stop['reason'])
        self.assertFalse(self.emit('Stop',stop_hook_active=True))

    def test_repeated_reader_has_current_findings_without_repeating_capsule(self):
        self.register()
        self.code.write_bytes(BROKEN)
        reader=agent.Reader(self.project)
        def result():return json.loads(reader.call()['content'][0]['text'])
        fresh=result()
        repeat=result()
        self.assertEqual(repeat['issues'],fresh['issues'])
        self.assertTrue(repeat['unchanged_since_previous_lookup'])
        self.assertNotIn('goal',repeat)
        self.code.write_bytes(ORIGINAL)
        new=result()
        self.assertEqual(new['state'],'intact')
        self.assertNotIn('unchanged_since_previous_lookup',new)

    def test_new_session_rechecks_open_findings(self):
        self.register()
        self.code.write_bytes(BROKEN)
        text=self.context(self.emit('SessionStart',session_id='next'))
        self.assertIn('signature',text)
        self.assertIn(GOAL,text)
        self.assertFalse(self.emit('Stop',session_id='next'))

    def test_repair_preserves_new_edits_without_asserting_done(self):
        self.register()
        self.code.write_bytes(BROKEN)
        self.emit('PostToolUse')
        repaired=ORIGINAL+b'# keep new work\n'
        self.code.write_bytes(repaired)
        self.assertIn('Check behavior separately',self.context(self.emit('PostToolUse')))
        self.assertFalse(self.emit('Stop'))
        self.assertEqual(repaired,self.code.read_bytes())
        self.assertNotIn('DONE',str(agent.status(self.project)))

    def test_bounded_unresolved_feedback(self):
        self.register()
        self.code.write_bytes(BROKEN)
        self.emit('PostToolUse')
        self.assertFalse(self.emit('Stop',stop_hook_active=True))
        self.assertFalse(self.emit('Stop',turn_id='other'))
        self.assertFalse(self.emit('Stop',agent_id='other'))
        self.assertEqual('block',self.emit('Stop')['decision'])
        self.assertFalse(self.emit('Stop'))
        self.emit(text='Another request',turn_id='next')
        self.code.write_bytes(BROKEN+b'\n# unrelated\n')
        self.assertFalse(self.emit('PostToolUse',turn_id='next'))
        self.assertFalse(self.emit('Stop',turn_id='next'))

    def test_existing_contract_and_private_console_notes(self):
        folder=ws.open_store(self.project, create=True)
        config=ws.settings(self.project,folder,create=True)
        config.update(goal='PRIVATE_GOAL',decisions='PRIVATE_NOTES')
        ws.save(folder/'settings.json',config)
        ref=Reference(Store(self.project,folder))
        src=ref.store.scan()
        ref.enable(src,core.revision(src),dict(agent.DEFAULT,imports='os'))
        self.code.write_bytes(b'import os\n'+ORIGINAL)
        text=self.context(self.emit(text='VCPN register: Public goal'))
        self.assertIn('forbidden_import',text)
        self.assertNotIn('PRIVATE_',text)
        self.assertEqual(config,ws.settings(self.project,folder))

    def test_structural_classifications(self):
        self.register()
        for data,code in ((None,'file_removed'),(b'# removed\n','removed'),
                          (ORIGINAL.replace(b'return x',b'pass'),'stub'),(b'def (','syntax')):
            if data is None:
                self.code.unlink()
            else:
                self.code.write_bytes(data)
            issue=agent.status(self.project)['issues'][0]
            self.assertEqual(code,issue['code'])
            self.assertTrue(issue['repair'])

    def test_mcp_only_reads_current_workspace(self):
        reader=agent.Reader(self.project)
        self.assertEqual(['vcpn_guard'],[t['name'] for t in reader.tools])
        self.assertFalse(json.loads(reader.call()['content'][0]['text'])['registered'])
        self.register()
        reader.state='ready'
        def call(args):
            return reader.rpc(dict(jsonrpc='2.0',method='tools/call',id=1,params=dict(name='vcpn_guard',arguments=args)))
        self.assertIn(GOAL,call({})['result']['content'][0]['text'])
        self.assertIn('error',call({'path':'../'}))
        self.assertIn('error',call({'approve':True}))
        agent.disconnect(self.project)
        self.assertFalse(json.loads(reader.call()['content'][0]['text'])['registered'])

    def test_replaced_directory_no_inherited_permission(self):
        self.register()
        self.project.rename(self.base/'other')
        self.project.mkdir()
        with self.assertRaises(ValueError):
            agent.status(self.project)
        self.assertTrue(agent.Reader(self.project).call()['isError'])

    def test_disconnect_while_console_open(self):
        folder=self.register()
        with ws.exclusive(folder):
            agent.disconnect(self.project)
        self.assertFalse(self.emit('SessionStart'))
        self.assertTrue(ws.load(folder/'settings.json'))
        self.assertTrue(Reference(Store(self.project,folder)).contract)

    def test_disabling_guard_does_not_accept_next_edit(self):
        folder=self.register()
        Reference(Store(self.project,folder)).disable()
        self.code.write_bytes(BROKEN)
        self.assertEqual('off',agent.status(self.project)['state'])
        self.assertIn('cannot verify',self.context(self.emit('SessionStart')))


class Review(Workspace):
    def compare(self,initial,after):
        self.code.write_text(initial,encoding='utf8')
        self.register()
        self.code.write_text(after,encoding='utf8')
        return self.context(self.emit('PostToolUse'))

    def test_advisory_never_forces_rewrite(self):
        source='def search(rows):\n    k=3\n    for r in rows: k+=r\n    return k\n'
        msg=self.compare(source,source.replace('k=3','k=4'))
        self.assertIn('3 -> 4',msg)
        self.assertEqual(agent.status(self.project)['state'],'review')
        self.assertFalse(self.emit('Stop'))

    def test_nested_negation_and_method_arity(self):
        source='class M:\n    def view(self, a): return self.get(5), lambda x: (x, -x)\n'
        msg=self.compare(source,source.replace('get(5)','get()').replace('-x','x'))
        self.assertIn('M.view',msg)
        self.assertIn('approved last: 5',msg)
        self.assertIn('lost USub',msg)

    def test_declaration_restored_body_unresolved(self):
        source='def f(x=None): return 9 if x is None else max(x, 1)\n'
        msg=self.compare(source,source.replace('x=None','x').replace('9 if x is None else ',''))
        self.assertIn('signature',msg)
        self.assertIn('lost branch',msg)
        self.code.write_text(source.replace('9 if x is None else ',''))
        check=self.context(self.emit('PostToolUse'))
        self.assertIn('body_review',check)
        self.assertNotIn('cleared',check)
        self.code.write_text(source)
        self.assertIn('cleared',self.context(self.emit('PostToolUse')))

    def test_no_string_constants_or_long_numbers_in_delta(self):
        source='class C:\n    def send(self): return self.send_item("internal") + 812356\n'
        msg=self.compare(source,source.replace('"internal"','').replace('812356','2'))
        self.assertIn('positional count',msg)
        self.assertNotIn('812356',msg)
        self.assertNotIn('internal',msg)

    def test_required_but_nullable_input(self):
        src='def accept(x): return x is None or x > 1\n'
        msg=self.compare(src,src.replace('is None or','is not None and'))
        self.assertIn('"when_none":["x"]',msg)
        self.assertIn('"code":"behavior"',msg)
        self.assertEqual(agent.status(self.project)['state'],'review')

    def test_global_affecting_results_still_warns(self):
        source='ROOT=2\ndef label(y): return y+ROOT\n'
        msg=self.compare(source,source.replace('ROOT=2','ROOT=3'))
        self.assertIn('"code":"behavior"',msg)
        self.assertNotIn('definitions match',msg)

    def test_report_unchanged_definitions_once(self):
        source='BUILD=2\ndef label(y): return y+1\n'
        msg=self.compare(source,source.replace('BUILD=2','BUILD=3'))
        self.assertIn('top-level changes',msg)
        self.assertFalse(self.emit('PostToolUse'))
        self.assertFalse(self.emit('Stop'))

    def test_fresh_prompt_supplies_context(self):
        self.register()
        entries=json.loads(plugin.catalogue()['plugins/vcpn/hooks/hooks.json'])['hooks']
        matcher=entries['SessionStart'][0]['matcher']
        self.assertNotRegex('startup',matcher)
        self.assertRegex('resume',matcher)
        self.assertRegex('compact',matcher)
        self.assertIn(GOAL,self.context(self.emit(text='Begin',session_id='another')))


class PreserveObservations(Workspace):
    def test_defaults_show_public_literals_and_hide_credentials(self):
        src=b"def choose(label='card', size=12, refresh=False, api_key='veiled', custom='ghp_exampleSecret123'):\n    return size\n"
        self.code.write_bytes(src)
        self.register()
        self.code.write_bytes(src.replace(b"'card', size=12, refresh=False",b"'panel', size=-8, refresh=True")
                              .replace(b'veiled',b'newCode').replace(b'ghp_exampleSecret123',b'sk-exampleSecret147'))
        msg=self.context(self.emit('PostToolUse'))
        self.assertIn('"label":{"expected":"\'card\'","observed":"\'panel\'"}',msg)
        self.assertIn('"size":{"expected":"12","observed":"-8"}',msg)
        self.assertIn('"refresh":{"expected":"False","observed":"True"}',msg)
        self.assertIn('"api_key":{"expected":"value withheld","observed":"value withheld"}',msg)
        for secret in ('veiled','newCode','exampleSecret'):
            self.assertNotIn(secret,msg)

    def test_call_site_reports_both_revisions_and_missing_arguments(self):
        helper=self.project/'helper.py'
        helper.write_text('def send(number, mode=2, *, width=3): return number * width + mode\\n'.replace('\\n','\n'),encoding='utf8')
        seed=b'from helper import send\ndef publish(total, mode, width):\n    return send(total, mode, width=width)\n'
        self.code.write_bytes(seed)
        self.register()
        self.code.write_bytes(seed.replace(b'send(total, mode, width=width)',b'send(total)'))
        report=agent.status(self.project)
        self.assertEqual(report['state'],'violation')
        issue,=[i for i in report['issues'] if i['code']=='call_arguments']
        self.assertEqual(issue['approved_call'],'send(total, mode, width=width)')
        self.assertEqual(issue['current_call'],'send(total)')
        self.assertEqual((issue['path'],issue['symbol'],issue['line']), (self.code.name,'publish',3))
        self.assertEqual(issue['missing_keywords'],['width'])
        self.assertEqual(issue['missing_positions'],[2])

    def test_behavior_comparison_stays_advisory_and_deduplicates(self):
        seed=b'def limit(n, end): return n < end\ndef revision(v): return v\n'
        self.code.write_bytes(seed)
        self.register()
        self.code.write_bytes(seed.replace(b'n < end',b'n <= end'))
        msg=self.context(self.emit('PostToolUse'))
        self.assertIn('Keep changes requested by the user',msg)
        self.assertIn('"return_comparison"',msg)
        self.assertIn('"approved":"n < end","current":"n <= end"',msg)
        self.assertNotIn('verified_return_restore',msg)
        self.assertFalse(self.emit('Stop'))
        self.code.write_bytes(self.code.read_bytes().replace(b'def revision(v)',b'def revision(v=0)'))
        msg=self.context(self.emit('PostToolUse'))
        self.assertNotIn('"symbol":"limit"',msg)
        self.assertIn('"code":"signature"',msg)

    def test_post_save_keeps_structure_and_suppresses_only_same_behavior(self):
        approved=b'def score(x): return x + 1\ndef add(p=2): return p\n'
        self.code.write_bytes(approved)
        self.register()
        draft=approved.replace(b'x + 1',b'x + 2').replace(b'p=2',b'p')
        self.code.write_bytes(draft)
        first=self.context(self.emit('PostToolUse'))
        self.assertIn('"symbol":"score"',first)
        self.assertIn('"code":"signature"',first)
        self.code.write_bytes(draft.replace(b'return p\n',b'pass\n'))
        new=self.context(self.emit('PostToolUse'))
        self.assertNotIn('"symbol":"score"',new)
        self.assertIn('"code":"stub"',new)
        self.code.write_bytes(approved.replace(b'x + 1',b'x + 3'))
        current=self.context(self.emit('PostToolUse'))
        self.assertIn('"symbol":"score"',current)
        self.assertIn('"state":"review"',current)
        self.assertEqual({},self.emit('Stop'))
        self.assertIn('"symbol":"score"',self.context(self.emit('PostToolUse',session_id='another')))

    def test_local_arithmetic_restoration_keeps_all_observed_paths(self):
        approved=b'def score(p, scale=4):\n    if p < 0: return 0\n    return (p + scale // 4) // scale\n'
        self.code.write_bytes(approved)
        self.register()
        self.code.write_bytes(approved.replace(b'(p + scale // 4)',b'p'))
        first=self.context(self.emit('PostToolUse'))
        self.assertIn('"approved":"(p + scale // 4) // scale"',first)
        self.assertIn('"current":"p // scale"',first)
        self.assertNotIn('verified_return_restore',first)
        self.code.write_bytes(approved.replace(b'(p + scale // 4)',b'(p + scale)'))
        later=self.context(self.emit('PostToolUse'))
        self.assertIn('lost_sample_matches',later)
        self.assertIn('return_comparison',later)
        self.assertNotIn('verified_return_restore',later)

    def test_opaque_literal_or_changed_surrounding_code_cannot_be_suggested(self):
        approved=b'def score(n):\n    if n < 0: return 0\n    return n + 8657\n'
        self.code.write_bytes(approved)
        self.register()
        self.code.write_bytes(approved.replace(b'n + 8657',b'n - 3'))
        warning=self.context(self.emit('PostToolUse'))
        self.assertNotIn('return_comparison',warning)
        self.assertNotIn('8657',warning)
        other=approved.replace(b'n + 8657',b'n * 2')
        self.code.write_bytes(other.replace(b'n < 0',b'n <= 0'))
        warning=self.context(self.emit('PostToolUse'))
        self.assertNotIn('return_comparison',warning)

    def test_second_save_reports_lost_match_without_repeating_same_revision(self):
        approved=b'def limit(a, b, t):\n    return a <= t < b\n'
        self.code.write_bytes(approved)
        self.register()
        self.code.write_bytes(approved.replace(b't < b',b't <= b'))
        first=self.context(self.emit('PostToolUse'))
        self.assertIn('keep_sample_matches',first)
        self.assertIn('t < b',first)
        self.code.write_bytes(approved.replace(b'a <= t',b'a < t'))
        second=self.context(self.emit('PostToolUse'))
        self.assertIn('lost_sample_matches',second)
        self.assertIn('a <= t',second)
        self.assertFalse(self.emit('PostToolUse'))
        fresh=self.context(self.emit('PostToolUse',session_id='new'))
        self.assertNotIn('lost_sample_matches',fresh)
        self.assertTrue(self.home.is_dir())

    def test_unchanged_caller_is_not_a_second_repair_target(self):
        approved=b'def calculate(x): return x + 1\ndef total(x): return calculate(x) + 2\n'
        self.code.write_bytes(approved)
        self.register()
        self.code.write_bytes(approved.replace(b'x + 1',b'x + 2'))
        msg=self.context(self.emit('PostToolUse'))
        self.assertIn('"keep_unchanged_callers":["total"]',msg)
        self.assertNotIn('"symbol":"total"',msg)
        self.code.write_bytes(self.code.read_bytes().replace(b'calculate(x) + 2',b'calculate(x) - 2'))
        msg=self.context(self.emit('PostToolUse'))
        self.assertIn('"symbol":"total"',msg)
        self.assertNotIn('keep_unchanged_callers',msg)

    def test_prior_observations_survive_inconclusive_revision(self):
        def report(revision,baseline='same'):
            return dict(revision=revision,baseline=baseline,state='violation',issues=[],rules={})
        location=('main.py','f')
        previous=agent._carry_matches(report('first'),{},{location:(3,0)})
        previous=agent._carry_matches(report('unknown'),previous,{})
        later=report('next')
        agent._carry_matches(later,previous,{location:(1,2)})
        self.assertEqual(later['lost_sample_matches'],[dict(path='main.py',symbol='f',count=1)])
        other=report('next','new approval')
        agent._carry_matches(other,previous,{location:(1,2)})
        self.assertNotIn('lost_sample_matches',other)


class Installation(Workspace):
    def previous_catalogue(self,version=None):
        dest=self.home/'codex-marketplace'
        old=plugin.catalogue(python=self.base/'prior env'/'python.exe',version=version)
        for name,data in old.items():
            path=dest/name
            path.parent.mkdir(parents=True,exist_ok=True)
            path.write_bytes(data)
        return dest,old

    def test_removed_version_is_preserved_on_upgrade_and_reconnect(self):
        legacy,original=self.previous_catalogue('0.1.0a13.dev13')
        with patch.object(plugin,'_codex',side_effect=['{"marketplaces":[]}', '', '']) as cli:
            plugin.manage(True)
        alt=Path(cli.call_args_list[1].args[2])
        self.assertNotEqual(alt,legacy)
        self.assertEqual(alt.parent,self.home)
        for name,data in plugin.catalogue().items():
            self.assertEqual((alt/name).read_bytes(),data)
        listing=json.dumps({'marketplaces':[{'name':plugin.MARKET,'root':str(alt)}]})
        installed=json.dumps(dict(installed=[dict(marketplaceName=plugin.MARKET,pluginId=plugin.ID,
                        version=__version__,source=dict(path=str(alt/'plugins/vcpn')))]))
        with patch.object(plugin,'_codex',side_effect=[listing,installed,listing,installed,'','']) as cli:
            plugin.manage(True)
            plugin.manage(False)
            self.assertEqual(cli.call_count,6)
        self.assertFalse(plugin.pending_hooks())
        for name,data in original.items():
            self.assertEqual((legacy/name).read_bytes(),data)

    def test_moved_python_keeps_old_catalogue_and_refuses_edited_copy(self):
        legacy,original=self.previous_catalogue()
        with patch.object(plugin,'_codex',side_effect=['{"marketplaces":[]}', '', ValueError('host rejected'), '']) as cli:
            with self.assertRaisesRegex(ValueError,'host rejected'):
                plugin.manage(True)
        self.assertFalse(plugin.pending_hooks())
        alt=Path(cli.call_args_list[1].args[2])
        path=alt/'plugins/vcpn/hooks/hooks.json'
        path.write_bytes(b'local change')
        with patch.object(plugin,'_codex',return_value='{"marketplaces":[]}') as cli:
            with self.assertRaises(ValueError):
                plugin.manage(True)
            cli.assert_called_once()
        self.assertEqual(path.read_bytes(),b'local change')
        self.assertEqual((legacy/'plugins/vcpn/hooks/hooks.json').read_bytes(),original['plugins/vcpn/hooks/hooks.json'])

    def test_existing_user_edits_are_never_migrated_silently(self):
        legacy,original=self.previous_catalogue()
        for name,data in original.items():
            with self.subTest(name=name),patch.object(plugin,'_codex',return_value='{"marketplaces":[]}') as cli:
                path=legacy/name
                path.write_bytes(data+b' ')
                with self.assertRaises(ValueError):
                    plugin.manage(True)
                cli.assert_called_once()
                self.assertEqual(path.read_bytes(),data+b' ')
                path.write_bytes(data)
        self.assertEqual(list(self.home.iterdir()),[legacy])

    def test_active_previous_catalogue_requires_original_environment(self):
        legacy,_=self.previous_catalogue()
        listing=json.dumps({'marketplaces':[{'name':plugin.MARKET,'root':str(legacy)}]})
        with patch.object(plugin,'_codex',return_value=listing) as cli:
            with self.assertRaises(ValueError):
                plugin.manage(True)
            cli.assert_called_once()
        self.assertFalse(plugin.pending_hooks())

    def test_failed_marketplace_registration_does_not_leave_receipt(self):
        self.previous_catalogue()
        with patch.object(plugin,'_codex',side_effect=['{"marketplaces":[]}', ValueError('market rejected')]):
            with self.assertRaisesRegex(ValueError,'market rejected'):
                plugin.manage(True)
        self.assertEqual(plugin.pending_hooks(),[])
        with patch.object(plugin,'_codex',side_effect=['{"marketplaces":[]}', '', '']):
            plugin.manage(True)
        self.assertEqual(len(plugin.pending_hooks()),1)

    def test_export_matches_manifest_and_pinned_executable(self):
        dest=plugin.export(self.base/'new'/'catalogue')
        files=plugin.catalogue()
        self.assertEqual(len(files),5)
        for path,raw in files.items():
            self.assertEqual((dest/path).read_bytes(),raw)
        entries=json.loads((dest/'plugins/vcpn/hooks/hooks.json').read_text())['hooks']
        self.assertEqual(set(entries),set(plugin.EVENTS))
        for value in entries.values():
            command=value[0]['hooks'][0]['command']
            self.assertIn(' -I -B -X utf8 -m vcpn.plugin hook ',command)
            self.assertIn(str(self.home),command)
        with self.assertRaises(FileExistsError):
            plugin.export(dest)

    def test_install_cleanup_if_host_rejects(self):
        with patch.object(plugin,'_codex',side_effect=['{"marketplaces":[]}', '',ValueError('rejected'),'']) as cli:
            with self.assertRaises(ValueError):
                plugin.manage(True)
        self.assertEqual(('marketplace','remove',plugin.MARKET),cli.call_args.args)

    def test_install_does_not_take_over_another_catalogue(self):
        listing=json.dumps({'marketplaces':[{'name':plugin.MARKET,'root':str(self.project)}]})
        with patch.object(plugin,'_codex',return_value=listing) as cli:
            with self.assertRaises(ValueError):
                plugin.manage(True)
            cli.assert_called_once()
        self.assertFalse(self.home.exists())

    def test_install_idempotent_and_removal_checks_integrity(self):
        dest=plugin.export(self.home/'codex-marketplace')
        listing=json.dumps({'marketplaces':[{'name':plugin.MARKET,'root':str(dest)}]})
        installed=json.dumps(dict(installed=[dict(marketplaceName=plugin.MARKET,pluginId=plugin.ID,
                      version=__version__,source=dict(path=str(dest/'plugins/vcpn')))]))
        with patch.object(plugin,'_codex',side_effect=[listing,installed]) as cli,redirect_stdout(io.StringIO()):
            plugin.manage(True)
            self.assertEqual(2,cli.call_count)
        (dest/'extra.txt').write_text('changed')
        with patch.object(plugin,'_codex',return_value=listing) as cli:
            with self.assertRaises(ValueError):
                plugin.manage(False)
            cli.assert_called_once()

    def test_no_relative_python(self):
        with self.assertRaises(ValueError):
            plugin._command(Path('python'))

    def test_bad_host_input_is_private(self):
        raw=io.BytesIO(b'{"prompt":"hidden","prompt":"other"}')
        out=io.BytesIO()
        from types import SimpleNamespace
        with patch.object(sys,'argv',['vcpn.plugin','hook']),patch.object(sys,'stdin',SimpleNamespace(buffer=raw)),patch.object(sys,'stdout',SimpleNamespace(buffer=out)):
            self.assertEqual(0,plugin.main())
        self.assertNotIn(b'hidden',out.getvalue())
        self.assertIn('systemMessage',json.loads(out.getvalue()))
