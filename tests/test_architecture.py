"""Inert source snapshots for the optional architecture checks."""
import unittest

from vcpn import architecture


def plan_node(**rules):
    return dict(id='route', file='app.py', symbol='route', goal='Route records',
                tests=['tests.test_route.Case'], architecture=rules)


class ArchitectureTests(unittest.TestCase):
    source = {'app.py': b'def route(x): return x'}

    def test_undeclared_has_no_effect_or_extra_parsing(self):
        node = plan_node()
        del node['architecture']
        architecture.validate(node, {})
        self.assertEqual(architecture.guidance(node), '')
        self.assertEqual(architecture.findings(node, {}), ())

    def test_strict_schema(self):
        bad_lists = [None, True, 'store', ('store',), [1], [[]], [''], ['a.'], ['.a'],
                     ['a..b'], ['a.class'], ['a.b()'], ['a.*'], ['a\nb'], ['a', 'a'], ['K']]
        for rules in [None, [], {}, {'requires_call': ['api']}, {'forbid_calls': []},
                      {'requires_calls': ['api'], 'forbid_calls': ['api']},
                      *({'forbid_imports': value} for value in bad_lists)]:
            node = dict(plan_node(), architecture=rules)
            with self.subTest(rules=rules):
                with self.assertRaises(ValueError):
                    architecture.validate(node, self.source)
                with self.assertRaises(ValueError):
                    architecture.guidance(node)

    def test_missing_invalid_or_ambiguous_target_is_not_a_pass(self):
        node = plan_node(forbid_imports=['store'])
        for source in [{}, {'app.py': b'\xff'}, {'app.py': b'def route('},
                       {'app.py': b'def other(): pass'},
                       {'app.py': b'class Service:\n    def route(self): pass'},
                       {'app.py': b'def route(): pass\ndef route(): pass'},
                       {'app.py': b'def route():\n    def route(): pass'}]:
            with self.subTest(source=source):
                for operation in (architecture.validate, architecture.findings):
                    with self.assertRaises(ValueError):
                        operation(node, source)

    def test_file_wide_import_paths_ignore_aliases_and_match_whole_components(self):
        node = plan_node(forbid_imports=['store.raw', 'db', 'internal', 'remote', 'private'])
        source = {'app.py': b'''
import database, public as private, db.records as local
from store import public, raw as reader
from internal.detail import *
from .remote import client
from . import remote
def route(x): return x
def other():
    import db
    from private import helper as local
''', 'other.py': b'import remote'}
        self.assertEqual(architecture.findings(node, source), (
            'Forbidden import prefix: store.raw', 'Forbidden import prefix: db',
            'Forbidden import prefix: internal', 'Forbidden import prefix: private'))

    def test_direct_calls_are_spellings_in_the_target_body_only(self):
        node = plan_node(requires_calls=['api.calc', 'write', 'audit', 'api.v2.save', 'load'],
                         forbid_calls=['erase', 'log'])
        source = {'app.py': b'''
from api import calc as c
@audit()
async def route(x=write()):
    "api.calc(x)"
    def nested(): api.calc(x)
    async def task(): erase()
    class Helper: write()
    callback = lambda: audit()
    api.calc
    factory().calc(x)
    c(x)
    log(x)
    if x:
        await api.v2.save(log(load(x)))
def other(): write()
'''}
        self.assertEqual(architecture.findings(node, source), (
            'Missing direct call: api.calc', 'Missing direct call: write',
            'Missing direct call: audit', 'Forbidden direct call: log'))

    def test_only_declared_names_appear_in_guidance_and_findings(self):
        node = plan_node(forbid_calls=['old'], requires_calls=['api.검사'], forbid_imports=['db'])
        self.assertEqual(architecture.guidance(node), 'File forbids absolute import prefixes db. '
                         'Target body requires direct calls api.검사. Target body forbids direct calls old.')
        initial = {'app.py': b'def route(x):\n    import db.unlisted as alias\n    return old(x)'}
        architecture.validate(node, initial)
        self.assertEqual(architecture.findings(node, initial), (
            'Forbidden import prefix: db', 'Missing direct call: api.검사', 'Forbidden direct call: old'))
        updated = {'app.py': 'def route(x): return api.검사(x)'.encode()}
        self.assertEqual(architecture.findings(node, updated), ())
