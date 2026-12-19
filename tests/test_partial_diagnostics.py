"""No user code executes. Damaged syntax never counts as a passing revision."""
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from vcpn import agent, structural


LIB = b"""def decode(value, /, *, encoding=FORMAT):
    return transform(value)

def save(data):
    return decode(data)
"""
BAD = b"def invalid(flag):\n    if flag:\n    return flag\n"


class SyntaxRecovery(unittest.TestCase):
    def inspect(self, now, base=LIB, **rules):
        ref = structural.Contract({'lib.py':base}, dict(agent.DEFAULT, **rules))
        report = ref.compare({'lib.py':now})
        self.assertEqual(report['state'], 'violation')
        self.assertEqual(report['issues'][0]['code'],'syntax')
        return [(i['code'],i['symbol']) for i in report['issues'][1:]]

    def test_three_faults_reported_together(self):
        now = BAD+b"def decode(value, encoding):\n    pass\n"
        self.assertEqual(self.inspect(now), [('signature','decode'),('stub','decode'),('removed','save')])

    def test_broken_body_preserves_header_but_is_not_a_stub(self):
        now = LIB.replace(b', /, *, encoding=FORMAT',b'').replace(b'return transform(value)',b'return value +')
        self.assertEqual(self.inspect(now, calls='lib.py:decode -> transform'), [('signature','decode')])

    def test_methods_with_the_same_name_do_not_replace_functions(self):
        method = b'class Reader:\n    def save(self): return 1\n'
        self.assertEqual(self.inspect(method+BAD, method+LIB),
                         [('removed','decode'),('removed','save')])

    def test_unclosed_tokens_and_header_damage_do_not_invent_deletions(self):
        for unfinished in [b"'''def save(data): ...", b"def decode(", b"f(\n", b'def (x): pass\n']:
            with self.subTest(unfinished=unfinished):
                self.assertEqual(self.inspect(unfinished),[])

    def test_partial_prefix_works_even_when_the_end_cannot_be_read(self):
        self.assertEqual(self.inspect(b'def save(data): ...\ntext = """'),[('stub','save')])

    def test_unreadable_encoding(self):
        self.assertEqual(self.inspect(b'# coding: unknown_encoding\n'),[])

    def test_no_declaration_from_comments_or_strings(self):
        now = BAD+b'# def save(data): ...\nx = """\ndef decode(value): ...\n"""\n'
        self.assertEqual(self.inspect(now),[('removed','decode'),('removed','save')])

    def test_multiline_decorated_declaration_and_class_are_preserved(self):
        ref = b'@tag(\n    name="x")\nasync def send(\n    x,\n): return x\nclass T:\n    def read(self): return 1\n'
        self.assertEqual(self.inspect((BAD+ref).replace(b'\n',b'\r\n'),ref),[])
        self.assertEqual(self.inspect(BAD+ref.replace(b'return 1',b'pass'),ref),[('stub','T.read')])

    def test_partial_import_and_call_rules_only_use_intact_evidence(self):
        modified = LIB.replace(b'transform(value)',b'value')
        self.assertEqual(self.inspect(b'import other\n'+BAD+modified, imports='other',calls='lib.py:decode -> transform',
                                      scope='lib.py:decode'), [('forbidden_import','other'),('missing_call','decode → transform')])

    def test_hidden_class_methods_are_not_declared_missing(self):
        ref=b'class Owner:\n    def lookup(self): return "x"\n'
        self.assertEqual(self.inspect(ref.replace(b'return "x"',b'if'),ref),[])

    def test_compile_error_keeps_findings(self):
        self.assertEqual(self.inspect(b'return 1\n'+LIB.replace(b'return decode(data)',b'pass')), [('stub','save')])

    def test_locked_versus_advisory_keeps_syntax_blocking(self):
        result=structural.Contract({'lib.py':LIB}, dict(agent.DEFAULT,lock=False)).compare({'lib.py':BAD})
        self.assertEqual([i['level'] for i in result['issues']],['violation','review','review'])


class Feedback(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root=Path(temp.name).resolve()
        self.project=root/'src'
        self.project.mkdir()
        self.file=self.project/'lib.py'
        self.file.write_bytes(LIB)
        env=patch.dict(os.environ,VCPN_HOME=str(root/'private'))
        env.start()
        self.addCleanup(env.stop)
        agent.register(self.project,'Maintain callers')
        self.event('SessionStart')

    def event(self,event='PostToolUse',**more):
        return agent.event(dict(cwd=str(self.project),hook_event_name=event,session_id='demo',
                                turn_id='one',tool_name='editor',**more))

    def test_single_update_contains_syntax_and_interface_without_retry(self):
        self.file.write_bytes(BAD+LIB[LIB.index(b'def save'):])
        msg=self.event()['hookSpecificOutput']['additionalContext']
        self.assertIn('"code":"syntax"',msg)
        self.assertIn('"code":"removed"',msg)
        self.assertIn('decode(value, /, *, encoding=FORMAT)',msg)
        self.assertNotIn('transform(value)',msg)
        self.assertFalse(self.event())
        self.assertEqual(self.event('Stop')['decision'],'block')
        self.assertFalse(self.event('Stop'))

    def test_safe_current_parameters_and_defaults_under_syntax_damage(self):
        self.file.write_bytes(BAD+LIB.replace(b'encoding=FORMAT',b'encoding'))
        warning=agent.status(self.project)['issues'][1]
        self.assertEqual(warning['observed']['keyword_only'],{'encoding':'required'})
        self.assertEqual(warning['default_changes']['encoding']['expected'],'FORMAT')
        self.assertEqual(warning['approved_parameters'],'decode(value, /, *, encoding=FORMAT)')

    def test_private_defaults_not_exposed_and_variadic_form_is_preserved(self):
        for default in ['"sensitive"', 'make_key()', '["private"]']:
            node=agent._declarations('m.py',f'def pack(data={default}): pass')['pack']
            self.assertIsNone(agent._parameters(node,agent._interface(node)[1]))
        node=agent._declarations('m.py','def push(x, /, y=-2, *items, mode, **options): pass')['push']
        self.assertEqual(agent._parameters(node,agent._interface(node)[1]),
                         'push(x, /, y=-2, *items, mode, **options)')

    def test_rejected_edit_keeps_warning_without_forcing_another_call(self):
        self.file.write_bytes(BAD)
        self.event()
        self.assertFalse(self.event(tool_response={'isError':True,'content':'untrusted'}))
        self.assertFalse(self.event('Stop'))
        self.assertEqual(agent.status(self.project)['state'],'violation')
        self.file.write_bytes(BAD+LIB)
        self.event()
        self.assertEqual(self.event('Stop')['decision'],'block')

    def test_plain_text_cannot_disable_repair_or_suppress_new_errors(self):
        self.file.write_bytes(BAD)
        self.event()
        self.assertFalse(self.event(tool_response='{"isError":true}'))
        self.assertEqual(self.event('Stop')['decision'],'block')

    def test_recovered_declaration_with_pending_syntax_does_not_clear(self):
        self.file.write_bytes(BAD)
        self.event()
        self.file.write_bytes(LIB+BAD)
        update=self.event()['hookSpecificOutput']['additionalContext']
        self.assertIn('syntax',update)
        self.assertNotIn('cleared',update)
        self.file.write_bytes(LIB)
        self.assertIn('cleared',self.event()['hookSpecificOutput']['additionalContext'])
        self.assertFalse(self.event('Stop'))

    def test_same_named_unchanged_callers_are_evidence_only_when_their_code_matches(self):
        self.file.write_bytes(LIB.replace(b'encoding=FORMAT',b'encoding'))
        issue=agent.status(self.project)['issues'][0]
        self.assertEqual(issue['unchanged_callers'],['save'])
        self.file.write_bytes(self.file.read_bytes().replace(b'decode(data)',b'decode(data, encoding=FORMAT)'))
        self.assertNotIn('unchanged_callers',agent.status(self.project)['issues'][0])

    def test_bound_name_is_not_an_observed_caller(self):
        other=self.project.parent/'other'
        other.mkdir()
        source=LIB.replace(b'save(data)',b'save(data, decode)')
        f=other/'service.py'
        f.write_bytes(source)
        agent.register(other,'Preserve public routines')
        f.write_bytes(source.replace(b'encoding=FORMAT',b'encoding'))
        self.assertNotIn('unchanged_callers',agent.status(other)['issues'][0])

    def test_repeat_fault_does_not_force_stop_but_new_fault_does(self):
        self.file.write_bytes(LIB.replace(b'encoding=FORMAT',b'encoding'))
        self.event()
        self.file.write_bytes(LIB.replace(b'encoding=FORMAT',b'encoding=3'))
        self.assertIn('signature',self.event()['hookSpecificOutput']['additionalContext'])
        self.assertFalse(self.event('Stop'))
        self.assertEqual(agent.status(self.project)['state'],'violation')
        self.file.write_bytes(LIB.replace(b'return decode(data)',b'pass'))
        self.event()
        self.assertEqual(self.event('Stop')['decision'],'block')
