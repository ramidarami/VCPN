"""Cross-module name collisions in revision-bound public development receipts."""
import unittest

from vcpn import core, navigation


class RestartBinding(unittest.TestCase):
    def setUp(self):
        self.node = dict(id='read', file='sensor.py', symbol='read', tests=['checks.Current'])
        self.source = {'sensor.py': b'def read(x):\n    pass\n'}
        self.binding = dict(base=core.revision(self.source), node='read', model='offline')
        self.verified = {}
        self.prior = self.record('x')
        self.latest = self.record('str(x)')

    def record(self, expr):
        content = f"def read(x):\n    value = {expr}\n    return {{'signal':value}}\n"
        revision = core.revision({'sensor.py': content.encode()})
        self.verified[core.digest(core.canon([self.binding, revision]))] = 'SEMANTIC'
        return dict(binding=self.binding.copy(), revision=revision, content=content,
                    checks=dict(methods={'checks.Earlier.test_sample':'P',
                                         'checks.Current.test_sample':'F'}, subtests={}),
                    development=['test_sample AssertionError assertEqual(str, NoneType), mismatch'],
                    facts=[dict(event='return_path', executed=[2,3], line=3, branch=None, source_key=0)])

    def restart(self, prior=True):
        return navigation.restart_targets(
            self.latest, self.binding, self.node, self.latest['revision'],
            issue='PUBLIC_TIE' if prior else 'NO_CHANGE', prior=self.prior if prior else None,
            source=self.source, verified=self.verified)

    def test_passing_homonym_cannot_have_generated_failure(self):
        for selector in ('checks.Current', 'checks'):
            with self.subTest(selector=selector):
                self.node['tests'] = [selector]
                result = self.restart()
                self.assertEqual(result['observed_field'], 'signal')
                self.assertEqual(result['stable_comparisons'],
                                 {'test_sample':'assertEqual(str, NoneType), mismatch'})
                self.assertNotIn('checks.', str(result))
                self.assertEqual(self.restart(False)['last_read']['field'], 'signal')

    def test_failed_homonym_remains_ambiguous_even_outside_current_selection(self):
        for mark in ('F','E'):
            with self.subTest(mark=mark):
                self.prior = self.record('x')
                self.latest = self.record('str(x)')
                for draft in (self.prior, self.latest):
                    draft['checks']['methods']['checks.Earlier.test_sample'] = mark
                self.assertNotIn('stable_comparisons', self.restart())
                self.latest['development'] = ['test_sample AssertionError assertIn, check used membership']
                self.assertNotIn('observations', self.restart())

    def test_replacing_the_failed_method_or_changing_the_draft_breaks_the_link(self):
        methods = self.prior['checks']['methods']
        methods['checks.Earlier.test_sample'], methods['checks.Current.test_sample'] = 'F','P'
        self.assertNotIn('stable_comparisons', self.restart())
        self.prior['checks']['methods'] = self.latest['checks']['methods'].copy()
        self.prior['content'] += '\n'
        self.assertNotIn('observed_field', self.restart())

    def test_operation_on_a_unique_selected_failure_only(self):
        self.latest['development'] = ['test_sample AssertionError assertTrue, check used length']
        self.assertEqual(self.restart()['observations'], {'test_sample':['length']})
        self.node['tests'] = ['checks.Earlier']
        self.assertNotIn('observations', self.restart())
