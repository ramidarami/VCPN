"""Cross-node coverage using synthetic, revision-bound receipts only."""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from test_navigation_candidate import Fake, Model
from test_verified_repair import BODY, CORRECTED, MODULE, Receipt, SELECTOR
from vcpn import core


FIRST = 'tests.test_items.Items'
METHODS = (FIRST + '.test_one', FIRST + '.test_two')
CASES = ('private_case_first', 'private_case_second')
GUARDED = dict(verified_repair=True, repair_policy='guarded')


class Passing(Fake):
    """The current loader and the passing receipt always agree, even on omissions."""
    def __init__(self, cases=CASES, methods=(FIRST,)):
        super().__init__([(True, '', '')])
        self.cases = cases
        self.methods = methods
        self.seen = []

    def __call__(self, source, tests, full):
        self.seen.append((tuple(tests), full))
        self.last_selections = {name: list(self.methods) if name == FIRST else [name]
                                for name in tests}
        expanded = [item for group in self.last_selections.values() for item in group]
        result = super().__call__(source, expanded, full)
        self.last_checks['subtests'] = dict.fromkeys(self.cases, 'P')
        return result


class CommittedCoverage(unittest.TestCase):
    def project(self, *, intermediate=False):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        root = Path(folder.name)
        (root / 'items.py').write_bytes(b'def item(x):\n    pass\n')
        (root / 'main.py').write_bytes((MODULE + '    pass\n').encode())
        nodes = [dict(id='item', file='items.py', symbol='item', goal='Keep the item.', tests=[FIRST])]
        if intermediate:
            (root / 'duplicate.py').write_bytes(b'def duplicate(x):\n    pass\n')
            nodes.append(dict(id='duplicate', file='duplicate.py', symbol='duplicate', goal='Copy the item.',
                              tests=['tests.test_items.test_copy'], depends=['item']))
        nodes.append(dict(id='group', file='main.py', symbol='group', goal='Group values by name.',
                          tests=[SELECTOR], depends=[nodes[-1]['id']]))
        state = core.State.init(root, {'nodes': nodes})
        self.addCleanup(state.db.close)
        return state

    def reopen(self, state):
        state.db.close()
        reopened = core.State(state.root)
        self.addCleanup(reopened.db.close)
        return reopened

    def first(self, state, receipt):
        self.assertTrue(core.run(state, Model(['    return x']), navigator=True, verifier=receipt))
        self.assertEqual(state.get()['nodes']['item']['status'], 'DONE')

    def assert_refused(self, state, receipt, model=None, **mode):
        before = state.snapshot()
        model = model or Model(['    return entries'])
        self.assertFalse(core.run(state, model, navigator=True, verifier=receipt,
                                  max_attempts=1, **mode))
        self.assertEqual(len(model.prompts), 1)
        self.assertEqual(state.snapshot(), before)
        data = state.get()
        self.assertEqual(data['revision'], core.revision(before))
        self.assertEqual(data['nodes']['item']['status'], 'DONE')
        self.assertEqual(data['nodes']['group']['status'], 'BLOCKED')
        self.assertIsNone(data['pending'])

    def test_missing_subtests_block_final_promotion_across_modes(self):
        modes = dict(guarded=GUARDED, A=dict(mode='A'), guided={}, live=dict(live_review=True),
                     legacy=dict(verified_repair=True), E=dict(mode='E', adviser=Model([]), max_calls=2),
                     shadow=dict(verified_repair=True, repair_policy='shadow'))
        for name, options in modes.items():
            with self.subTest(mode=name):
                state = self.project()
                self.first(state, Passing())
                receipt = Passing(CASES[:1])
                self.assert_refused(self.reopen(state), receipt, **options)
                self.assertEqual(receipt.seen, [(tuple(sorted((FIRST, SELECTOR))), True)])

    def test_empty_or_replaced_subtest_set_cannot_satisfy_prior_checks(self):
        for cases in ((), (CASES[0], 'replacement')):
            with self.subTest(cases=cases):
                state = self.project()
                self.first(state, Passing())
                self.assert_refused(state, Passing(cases), **GUARDED)

    def test_same_selector_cannot_hide_missing_or_replaced_methods(self):
        for later in (METHODS[:1], (METHODS[0], FIRST + '.test_other')):
            with self.subTest(later=later):
                state = self.project()
                self.first(state, Passing(methods=METHODS))
                self.assert_refused(state, Passing(methods=later), **GUARDED)

    def test_newly_committed_subtest_is_required_on_the_third_node(self):
        state = self.project(intermediate=True)
        self.first(state, Passing(CASES[:1]))
        self.assertTrue(core.run(state, Model(['    return x']), navigator=True,
                                 verifier=Passing(CASES), **GUARDED))
        self.assertEqual(state.get()['nodes']['duplicate']['status'], 'DONE')
        self.assert_refused(self.reopen(state), Passing(CASES[:1]), **GUARDED)

    def test_retained_and_additional_ids_pass_without_exposing_subtest_names(self):
        for extra in ((), ('private_case_extra',)):
            with self.subTest(extra=extra):
                state = self.project()
                self.first(state, Passing(methods=METHODS))
                methods = METHODS + (FIRST + '.test_extra',) if extra else METHODS
                model = Model(['    return entries'])
                self.assertTrue(core.run(state, model, navigator=True,
                                         verifier=Passing(CASES + extra, methods), **GUARDED))
                self.assertEqual(state.get()['nodes']['group']['status'], 'DONE')
                pulse = (state.cap / 'handoff.pulse.json').read_text(encoding='utf8')
                exposed = core.canon([state.get(), state.events(), model.prompts, pulse])
                self.assertNotIn('private_case_', exposed)

    def test_successful_handoff_recheck_does_not_excuse_later_loss(self):
        state = self.project()
        self.first(state, Fake([(True, 'PP', '')]))
        other = Model(['    return entries'])
        other.identity = other.resume_identity = 'second-probe'
        verifier = Fake([(True, 'PP', ''), (True, 'P', '')])
        state = self.reopen(state)
        self.assert_refused(state, verifier, other, **GUARDED)
        self.assertTrue(any(e['kind'] == 'HANDOFF_RECHECK' and e['result'] == 'PASS'
                            for e in state.events()))

    def test_private_index_is_revision_bound_and_cannot_be_silently_replaced(self):
        for change in ("UPDATE committed_coverage SET ids='[]'",
                       "UPDATE committed_coverage SET revision='wrong'",
                       "DELETE FROM committed_coverage"):
            with self.subTest(change=change):
                state = self.project()
                self.first(state, Passing())
                record, = state.db.execute('SELECT ids FROM committed_coverage').fetchone()
                self.assertNotIn('private_case_', record)
                self.assertNotIn(record, core.canon([state.get(),state.events()]))
                with state.db:
                    state.db.execute(change)
                model = Model(['    return entries'])
                with self.assertRaisesRegex(core.VCPNError, 'committed check identities'):
                    core.run(state, model, navigator=True, verifier=Passing(), **GUARDED)
                self.assertFalse(model.prompts)
                self.assertEqual(state.get()['nodes']['group']['status'], 'PENDING')

    def test_old_digest_only_checkpoint_requires_exact_original_recheck(self):
        for recheck in (CASES, CASES[:1]):
            with self.subTest(recheck=recheck):
                state = self.project()
                self.first(state, Passing())
                data = state.get()
                del data['nodes']['item']['evidence']['coverage_sha256']
                state.db.execute('DROP TABLE committed_coverage')
                state.save(data,'SYNTHETIC_LEGACY',{})
                state = self.reopen(state)
                model = Model(['    return entries'])
                class Older(Passing):
                    def __call__(self, source, tests, full):
                        self.cases = recheck if not self.seen else CASES[:1]
                        return super().__call__(source, tests, full)
                receipt = Older()
                if recheck == CASES:
                    self.assert_refused(state, receipt, model, **GUARDED)
                    self.assertEqual(len(receipt.seen),2)
                    self.assertEqual([row['kind'] for row in state.events()].count('COVERAGE_RECHECK'),1)
                else:
                    with self.assertRaisesRegex(core.VCPNError, 'could not be reproduced'):
                        core.run(state, model, navigator=True, verifier=receipt, **GUARDED)
                    self.assertFalse(model.prompts)
                self.assertEqual(receipt.seen[0], ((FIRST,), False))

    def test_recovery_never_replaces_before_image_when_index_is_missing(self):
        state = self.project()
        self.first(state, Passing())
        before = state.snapshot()
        with patch.object(core, 'atomic_write', side_effect=InterruptedError), self.assertRaises(InterruptedError):
            core.run(state, Model(['    return entries']), navigator=True, verifier=Passing(), **GUARDED)
        with state.db:
            state.db.execute('DELETE FROM committed_coverage')
        with self.assertRaisesRegex(core.VCPNError, 'committed check identities'):
            core.recover(state, Passing())
        self.assertEqual(state.snapshot(), before)
        self.assertIsNotNone(state.get()['pending'])
        self.assertNotEqual(state.get()['nodes']['group']['status'], 'DONE')

    def test_recovered_promotion_still_requires_prior_subtests(self):
        state = self.project()
        with patch.object(core, 'atomic_write', side_effect=InterruptedError), \
                self.assertRaises(InterruptedError):
            core.run(state, Model(['    return x']), navigator=True, verifier=Passing())
        state = self.reopen(state)
        self.assertIsNotNone(state.get()['pending'])
        self.assertTrue(core.recover(state, Passing()))
        self.assert_refused(self.reopen(state), Passing(CASES[:1]), **GUARDED)

    def test_assisted_pass_must_also_preserve_predecessor_checks(self):
        # The verified repair fixture reports "one" and "two" on its corrected body.
        for prior in (('one',), ('one', 'private_case_missing')):
            with self.subTest(prior=prior):
                state = self.project()
                self.first(state, Passing(prior))
                verifier, model = Receipt(), Model([BODY])
                if len(prior) == 1:
                    self.assertTrue(core.run(state, model, navigator=True, verifier=verifier,
                                             max_attempts=1, **GUARDED))
                    self.assertEqual(state.snapshot()['main.py'].decode().rstrip(), MODULE + CORRECTED)
                else:
                    self.assert_refused(state, verifier, model, **GUARDED)
