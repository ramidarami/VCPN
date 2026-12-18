import unittest

from vcpn import core, equalizer


class EqualizerTests(unittest.TestCase):
    def test_requires_independent_calibration_and_routes_failure_kind(self):
        choose = equalizer.calibrated_scaffold
        self.assertEqual(choose(['VERIFIED']), equalizer.Scaffold.FULL)
        self.assertEqual(choose(['VERIFIED', 'TRANSPORT']), equalizer.Scaffold.FULL)
        for second, expected in (
            ('VERIFIED', equalizer.Scaffold.COMPACT),
            ('PATCH_REJECTED', equalizer.Scaffold.ANCHOR),
            ('FUNCTIONAL_FAILURE', equalizer.Scaffold.CONTRACT),
        ):
            with self.subTest(second=second):
                self.assertEqual(choose(['VERIFIED', second]), expected)
        self.assertEqual(choose(['PATCH_REJECTED', 'FUNCTIONAL_FAILURE']), equalizer.Scaffold.FULL)

    def test_packet_keeps_required_content_and_byte_limit(self):
        node = {'id': 'a', 'file': 'a.py', 'symbol': 'total', 'goal': 'Fix the price.', 'tests': ['t']}
        source = {'a.py': b'def total():\n    return 0\n'}
        state = {'name': 'orders', 'nodes': {'a': {'status': 'PENDING'}}}
        prompt = equalizer.build_packet(state, node, source, None, 4000, equalizer.Scaffold.COMPACT)
        full = equalizer.build_packet(state, node, source, None, 4000, equalizer.Scaffold.FULL)
        self.assertTrue(full.startswith(prompt))
        self.assertIn('Hard ceiling: 24 changed lines.', prompt)
        self.assertIn('Acceptance test IDs: t', prompt)
        ceiling = core.message_bytes(prompt)
        self.assertEqual(equalizer.build_packet(state, node, source, None, ceiling,
                                               equalizer.Scaffold.FULL), prompt)
        with self.assertRaises(core.ContextBudgetError):
            equalizer.build_packet(state, node, source, None, ceiling - 1, equalizer.Scaffold.COMPACT)
