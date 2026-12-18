"""Static fixtures. No candidate is executed or given passing evidence."""
import json
import unittest

from vcpn import core, structure_history as history


class StructureHistory(unittest.TestCase):
    def setUp(self):
        self.node = dict(id='n', file='mod.py', symbol='transform', tests=['tests.Case'])
        self.binding = dict(base='base', plan='plan', model='local', node='n',
                            mode='D', engine_sha256='engine', tests=['tests.Case'], full=False)
        self.status = dict(attempts=1, verified_candidates={})

    def draft(self, body='    return x', *, head='def transform(x):', before='', after=''):
        return {'mod.py': (before + head + '\n' + body + '\n' + after).encode(),
                'helper.py': b'value = 0\n', 'fixture.bin': b'\x80'}

    def remember(self, source, kind='SEMANTIC'):
        key = core.digest(core.canon([self.binding, core.revision(source)]))
        self.status['verified_candidates'][key] = kind
        history.remember(self.status, self.binding, source, self.node, self.status['attempts'])
        self.status['attempts'] += 1
        return key

    def lookup(self, source):
        return history.lookup(self.status, self.binding, source, self.node)

    def test_comment_only_repeat_survives_reload_without_transferring_checks(self):
        source = self.draft('    # first note\n    return x')
        newer = self.draft('    # 다른 설명\n    return x  # plain comment')
        self.remember(source)
        self.status = json.loads(json.dumps(self.status))
        before = core.canon(self.status)
        self.assertEqual(self.lookup(newer), dict(
            attempt=1, revision=core.revision(source), safe_to_skip=True,
            signature=history.signature(newer, self.node, self.binding)))
        self.assertEqual(before, core.canon(self.status))
        self.assertNotIn('first note', before)
        self.assertNotIn('tests.Case', before)
        self.assertNotIn(core.revision(newer), before)

    def test_line_changes_and_code_token_changes_are_only_diagnostic(self):
        self.remember(self.draft("    return 'a#b'"))
        for body in ("    # inserted\n    return 'a#b'", "    return  'a#b'",
                     '    return "a#b"', "    return ('a#b')", "    return 'a' '#b'",
                     "    return 'a#b'  ", "    return 'a#b'\r"):
            with self.subTest(body=body):
                match = self.lookup(self.draft(body))
                self.assertIsNotNone(match)
                self.assertFalse(match['safe_to_skip'])
        self.assertIsNone(self.lookup(self.draft("    return 'a#c'")))

    def test_fresh_code_and_docstring_changes_are_unrelated(self):
        self.remember(self.draft('    "original"\n    return x + 1'))
        for body in ('    "changed"\n    return x + 1', '    "original"\n    return x - 1',
                     '    "original"\n    return x + True', '    "original"\n    return x + 2'):
            with self.subTest(body=body):
                self.assertIsNone(self.lookup(self.draft(body)))

    def test_surrounding_bytes_declaration_and_fixtures_are_exact(self):
        self.remember(self.draft())
        for source in (self.draft(head='def transform( x ):'),
                       self.draft(head='async def transform(x):'),
                       self.draft(before='# new preface\n'), self.draft(after='# new tail\n'),
                       self.draft(before='@wrapper\n'),
                       {**self.draft(), 'helper.py': b'value = 0  # comment\n'},
                       {**self.draft(), 'fixture.bin': b'\x81'},
                       {**self.draft(), 'tests/extra.py': b''}):
            with self.subTest(source=source):
                self.assertIsNone(self.lookup(source))

    def test_different_node_or_run_bindings_do_not_share_history(self):
        source = self.draft()
        self.remember(source)
        for key in (*self.binding, 'inference', 'repair_policy', 'memory_sha256'):
            with self.subTest(key=key):
                changed = {**self.binding, key:'different'}
                self.assertIsNone(history.lookup(self.status, changed, source, self.node))
        other = {**self.node, 'tests':['tests.Other']}
        self.assertIsNone(history.lookup(self.status, self.binding, source, other))

    def test_model_receipt_must_be_an_earlier_confirmed_semantic_failure(self):
        source = self.draft()
        for kind in ('INFRA', 'PASS', 'REGRESSION', 'SYNTAX', None):
            self.remember(source, kind)
            self.assertNotIn('structure_history', self.status)
        key = self.remember(source)
        later = self.status['attempts']
        for invalid in (later - 1, later - 2, None, True):
            self.status['attempts'] = invalid
            self.assertIsNone(self.lookup(source))
        self.status['attempts'] = later
        self.assertTrue(self.lookup(source)['safe_to_skip'])
        self.status['verified_candidates'][key] = 'PASS'
        self.assertIsNone(self.lookup(source))
        self.status['verified_candidates'].clear()
        self.assertIsNone(self.lookup(source))

    def test_malformed_or_displaced_history_is_discarded(self):
        source = self.draft()
        self.remember(source)
        self.remember(self.draft('    return x + 1'))
        old = history.signature(source, self.node, self.binding)
        new = history.signature(self.draft('    return x + 1'), self.node, self.binding)
        records = self.status['structure_history']
        records[old] = records[new]
        self.assertIsNone(self.lookup(source))
        for broken in (None, [], 'bad', {'draft': []}, {'draft': {'attempt': '1'}}):
            records[old] = broken
            self.assertIsNone(self.lookup(source))

    def test_directives_abstain_in_either_direction(self):
        plain = self.draft()
        self.remember(plain)
        for special in ('# type: ignore', '# fmt: off', '# pragma: no cover', '# NOQA',
                        '# coding: utf-8', '# pylint: disable=unused-argument',
                        '# nosec', '# region', '# noqa: F401', '#!/bin/sh', '#: special',
                        '# doctest: +ELLIPSIS', '# isort skip', '# fmt off'):
            with self.subTest(special=special):
                match = self.lookup(self.draft('    return x  ' + special))
                self.assertFalse(match['safe_to_skip'])
        self.status = dict(attempts=1, verified_candidates={})
        self.remember(self.draft('    return x  # noqa'))
        self.assertFalse(self.lookup(plain)['safe_to_skip'])

    def test_visible_source_readers_keep_verification(self):
        for path, code in (('helper.py', b'import inspect as something\n'),
                           ('mod.py', b'import linecache\n'),
                           ('mod.py', b'filename = __file__\n'),
                           ('mod.py', b'# coding: latin-1\n'),
                           ('tests/test_public.py', b'from pathlib import Path\n')):
            with self.subTest(path=path, code=code):
                a = self.draft()
                b = self.draft('    return x  # explanatory note')
                for source in (a, b):
                    source[path] = code + source.get(path, b'')
                self.remember(a)
                self.assertFalse(self.lookup(b)['safe_to_skip'])

    def test_plain_prose_can_include_punctuation_but_dynamic_target_abstains(self):
        for expression, allowed in (('x', True), ('getattr(x, name)', False),
                                    ('importlib.import_module(x)', False)):
            with self.subTest(expression=expression):
                left = self.draft('    # A short note: copy, then return.\n    return ' + expression)
                right = self.draft('    # New note: return the value.\n    return ' + expression)
                self.remember(left)
                self.assertIs(self.lookup(right)['safe_to_skip'], allowed)

    def test_older_strict_match_beats_more_recent_structural_match(self):
        source = self.draft('    return x  # first attempt')
        self.remember(source)
        self.remember(self.draft('    return (x)'))
        match = self.lookup(self.draft())
        self.assertEqual(match['attempt'], 1)
        self.assertTrue(match['safe_to_skip'])

    def test_nested_async_and_crlf_are_position_bound(self):
        args = dict(before='class C:\r\n', head='    async def transform(self, x):\r')
        self.remember(self.draft('        return x\r', **args))
        self.assertTrue(self.lookup(self.draft('        return x  # note\r', **args))['safe_to_skip'])
        self.assertFalse(self.lookup(self.draft('        return x', **args))['safe_to_skip'])

    def test_ambiguous_invalid_and_missing_target_abstain(self):
        for source in ({}, {'mod.py': b'\xff'}, {'mod.py': b'def other(): pass'},
                       self.draft('    if :'), self.draft(after='def transform(): pass\n'),
                       self.draft('    return x\x0c')):
            with self.subTest(source=source):
                self.assertIsNone(history.signature(source, self.node, self.binding))
                self.remember(source)
                self.assertIsNone(self.lookup(source))
                self.assertNotIn('structure_history', self.status)
