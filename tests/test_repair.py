import unittest

from vcpn.repair import MAX_PROBES, plan_retry


class RepairTests(unittest.TestCase):
    def test_rejected_patch_retries_clean_base_with_specific_reason(self):
        base = {'shop.py': b'baseline'}
        retry = plan_retry(base, None, 'PATCH_REJECTED', patch_reason='anchor mismatch', targeted=True)
        self.assertIs(retry.source, base)
        self.assertIn('anchor mismatch', retry.feedback[1])
        self.assertNotIn('anchor mismatch', plan_retry(
            base, None, 'PATCH_REJECTED', patch_reason='anchor mismatch', targeted=False).feedback[1])

    def test_semantic_retry_uses_failed_candidate_and_bounded_public_probes(self):
        base, candidate = {'shop.py': b'baseline'}, {'shop.py': b'candidate'}
        failures = [{'function': 'price', 'args': [i], 'expected': {'value': i},
                     'actual': {'value': -1}, 'hidden': 'secret'} for i in range(8)]
        targeted = plan_retry(base, candidate, 'FUNCTIONAL_FAILURE',
                              visible_failures=failures, targeted=True)
        fixed = plan_retry(base, candidate, 'FUNCTIONAL_FAILURE',
                           visible_failures=failures, targeted=False)
        self.assertIs(targeted.source, candidate)
        self.assertIs(fixed.source, candidate)
        self.assertEqual(targeted.feedback[1].count('"function"'), MAX_PROBES)
        self.assertNotIn('secret', targeted.feedback[1])
        self.assertNotIn('"expected"', fixed.feedback[1])

    def test_pass_and_transport_failure_do_not_send_a_retry(self):
        for status in ('VERIFIED', 'TRANSPORT_FAILURE', 'INCOMPLETE'):
            with self.subTest(status=status):
                self.assertIsNone(plan_retry({}, {}, status, targeted=True))
