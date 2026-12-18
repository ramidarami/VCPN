"""Offline checks of evidence, revision boundaries and the real dispatch path."""
import ast
from copy import deepcopy
from pathlib import Path
import tempfile
import unittest

from vcpn import core, diagnostics, navigation, revision_review
from test_navigation_candidate import Model

NODE = dict(id='refresh', file='sample.py', symbol='refresh', depends=['update'],
            goal='Return the new count and the current label.', tests=['tests.test_public.Check'])
PLAN = dict(nodes=[dict(id='update', file='readings.py', symbol='update', goal='Update a reading.',
                        tests=['tests.test_api.Check.test_api']), NODE])
HEADER = "from readings import update as measure\n\ndef refresh(item, reset):\n"
HELPER = """    if valid and reset:
        return count + 1, False
    return count, valid
"""
BASE = {'readings.py': ('def update(count, valid, reset):\n'+HELPER).encode(),
        'sample.py': (HEADER+'    pass\n').encode()}
BODY = """    old_flag = item['ready']
    previous = item['label']
    count, changed = measure(item['count'], old_flag, reset)
    if not old_flag:
        previous = changed
    return {'label': previous, 'count': count}
"""
CHECK = 'tests.test_public.Check.test_label'
CHECKS = dict(methods={CHECK: 'F', 'tests.test_public.Check.test_count': 'P'}, subtests={})
BINDING = {'node': NODE['id'], 'base': core.revision(BASE)}


def sample(text=BODY):
    src = {**BASE, 'sample.py': (HEADER + text).encode()}
    fn = ast.parse("def refresh(item, reset):\n" + text).body[0]
    covered = [2, 3, 4, 5, 7]
    path = dict(event='return_path', line=7, branch=None, executed=covered,
                source_key=diagnostics.source_fields(fn).index('label'))
    log = dict(event='call_boundaries', executed=covered,
               calls=[[0, 4, ['int', 'bool', 'bool'], 'tuple', ['int', 'bool']]])
    record = dict(binding=BINDING, revision=core.revision(src), content=src['sample.py'].decode(),
                  checks=deepcopy(CHECKS), facts=[path, log], development=[])
    return src, record


class GuardFlow(unittest.TestCase):
    def rows(self, src, record):
        return revision_review.analyse(record, NODE, PLAN, src)['guards']

    def test_boolean_roles_and_skipped_write(self):
        item, = self.rows(*sample())
        self.assertEqual((item['field'], item['defined'], item['prior'], item['call']),
                         ('label', 2, 3, 4))
        self.assertEqual((item['guards'], item['writes']), ([5], [6]))
        self.assertEqual((item['parameter'], item['controls']), ('valid', ['reset']))

    def test_explicit_keyword_arguments_match_public_parameters(self):
        item, = self.rows(*sample(BODY.replace('old_flag, reset)', 'reset=reset, valid=old_flag)')))
        self.assertEqual((item['parameter'], item['controls']), ('valid', ['reset']))

    def test_verifier_observes_skipped_update_in_authored_fixture(self):
        from vcpn import call_contracts
        from vcpn.local_verifier import LocalVerifier
        src, record = sample()
        src['tests/__init__.py'] = b''
        src['tests/test_public.py'] = b"""import unittest
from sample import refresh
class Check(unittest.TestCase):
    def test_label(self):
        result = refresh(dict(count=2, ready=True, label=True), True)
        self.assertEqual(result['label'], False, 'SECRET_DETAIL')
    def test_count(self):
        result = refresh(dict(count=2, ready=True, label=True), True)
        self.assertEqual(result['count'], 3)
"""
        verifier = LocalVerifier()
        verifier.development_feedback = True
        verifier.trace_target = (*navigation.trace_target(PLAN,NODE), None, 'navigate',
                                  call_contracts.trace_specs(PLAN,NODE,src))
        self.assertEqual(verifier(src, NODE['tests'])[1], 'SEMANTIC')
        record.update(checks=verifier.last_checks, revision=verifier.last_revision, facts=verifier.last_facts)
        item, = self.rows(src, record)
        self.assertEqual(item['guards'], [5])
        self.assertNotIn('SECRET_DETAIL', str(item))

    def test_repeated_skipped_guard(self):
        src, rec = sample(BODY.replace('    return', '    if not old_flag:\n        previous = None\n    return'))
        rec['facts'][0]['line'] = 9
        for f in rec['facts']:
            f['executed'] = [2, 3, 4, 5, 7, 9]
        item, = self.rows(src, rec)
        self.assertEqual((item['guards'], item['writes']), ([5, 7], [6, 8]))

    def test_pair_paths_in_either_order_never_by_position(self):
        src, rec = sample()
        other = dict(rec['facts'][0], executed=[2, 3, 4, 5, 6, 7])
        rec['facts'].insert(0, other)
        self.assertEqual(len(self.rows(src, rec)), 1)
        other['executed'] = [2, 3, 4, 5, 7]
        self.assertFalse(self.rows(src, rec))
        other['check_ref'] = core.digest('tests.test_public.Check.test_count')
        rec['facts'][1]['check_ref'] = rec['facts'][2]['check_ref'] = core.digest(CHECK)
        self.assertEqual(len(self.rows(src, rec)), 1)
        rec['facts'][2]['check_ref'] = other['check_ref']
        self.assertFalse(self.rows(src, rec))

    def test_ambiguous_call_rebound_flag_or_wrong_type_abstains(self):
        for which in ('duplicate', 'rebind', 'type', 'role', 'ref', 'receipt', 'executed'):
            with self.subTest(which):
                src, rec = sample(BODY.replace('count, changed', 'count, old_flag') if which == 'rebind'
                                  else BODY.replace('old_flag, reset)', 'old_flag, old_flag)')
                                  if which == 'role' else BODY)
                path, log = rec['facts']
                if which == 'duplicate':
                    rec['facts'].append(deepcopy(log))
                if which == 'type':
                    log['calls'][0][2][1] = 'int'
                if which == 'ref':
                    log['check_ref'] = core.digest('private')
                if which == 'receipt':
                    rec['receipt'] = 'different'
                if which == 'executed':
                    path['executed'] = log['executed'] = [2, 3, 4, 5, 6, 7]
                self.assertFalse(self.rows(src, rec))

    def test_tie_intersection_only_and_no_stale_locations(self):
        _, a = sample()
        _, b = sample(BODY.replace('previous = changed', 'previous = None'))
        def restart():
            verified = {core.digest(core.canon([BINDING, d['revision']])): 'SEMANTIC' for d in (a, b)}
            return navigation.restart_targets(b, BINDING, NODE, b['revision'], issue='PUBLIC_TIE',
                    prior=a, source=BASE, verified=verified, plan=PLAN)
        lesson, = restart()['transition_lessons']
        self.assertIn('reset', lesson)
        for stale in ('line ', 'old_flag', 'previous', 'changed', 'None'):
            self.assertNotIn(stale, lesson)
        a['facts'].pop()
        self.assertNotIn('transition_lessons', restart())
        _, a = sample()
        a['revision'] = 'invalid'
        self.assertNotIn('transition_lessons', restart())

    def test_real_core_sends_only_at_failure_and_preserves_two_attempts(self):
        class Verify:
            calls = 0
            def __call__(self, src, selectors, full):
                self.calls += 1
                self.last_revision = core.revision(src)
                self.last_selections = {s: [s] for s in selectors}
                if self.calls > 1:
                    self.last_selections[NODE['tests'][0]] = list(CHECKS['methods'])
                marks = {k: 'P' for group in self.last_selections.values() for k in group}
                fail = self.calls in (2, 3)
                if fail:
                    marks.update(CHECKS['methods'])
                self.last_facts = sample()[1]['facts'] if fail else []
                self.last_checks = {'methods': marks, 'subtests': {}}
                return not fail, 'SEMANTIC' if fail else 'PASS', 'PRIVATE_DETAIL'

        for mode in ('A', 'D'):
            with self.subTest(mode), tempfile.TemporaryDirectory() as temp:
                root = Path(temp)
                (root/'readings.py').write_text('def update(count, valid, reset):\n    pass\n')
                (root/'sample.py').write_bytes(BASE['sample.py'])
                state = core.State.init(root, PLAN, objective='Refresh a record.')
                model = Model([HELPER, BODY, BODY.replace('previous = changed', 'previous = None'),
                               '    return item'])
                try:
                    ok = core.run_project(state, model, mode=mode, navigator=True, development_feedback=True,
                            initial_navigation=mode=='D', control_retries=mode=='A', verified_repair=mode=='D',
                            repair_policy='navigate' if mode=='D' else None, verifier=Verify())
                    events = [e for e in state.events() if e['kind']=='REQUEST']
                finally:
                    state.db.close()
                self.assertTrue(ok)
                self.assertEqual(len(events), 4)
                self.assertNotIn('PRIVATE_DETAIL', ''.join(model.prompts))
                self.assertNotIn('Guard lines', model.prompts[1])
                if mode == 'D':
                    self.assertIn('Guard lines', model.prompts[2])
                    self.assertEqual(events[2]['repair_evidence']['guards'][0]['guards'], [5])
                    self.assertIn('Earlier failed path', model.prompts[3])
                    self.assertNotIn('old_flag', model.prompts[3])
                    self.assertNotIn('Guard lines', model.prompts[3])
                    self.assertEqual(events[3]['edit_revision'], events[1]['edit_revision'])
                else:
                    self.assertNotIn('Guard lines', ''.join(model.prompts))
                    self.assertNotIn('Earlier failed path', ''.join(model.prompts))

