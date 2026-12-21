"""An optional parsed index must not change the meaning of an approved reference."""
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import patch

from vcpn import agent, core, js_structural, structural
from vcpn.structure_store import Reference
from vcpn.watch_store import Store


RULES = dict(scope='', imports='', calls='', lock=True)
SOURCE = b'def zeta(rate: int = 2):\n    return rate + 1\n\ndef alpha():\n    return 1\n'
CHANGE = b'def zeta(rate: int = 3):\n    return rate + 1\n\ndef alpha():\n    pass\n'


class ApprovedIndex(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        base = Path(self.temp.name).resolve()
        self.project = base / 'project'
        self.project.mkdir()
        self.store = Store(self.project, base / 'state')
        self.file = self.project / 'cost.py'
        self.file.write_bytes(SOURCE)

    def approve(self):
        source = self.store.scan()
        Reference(self.store).enable(source, core.revision(source), RULES)

    def cold(self):
        with self.store._database() as db:
            db.execute('DROP TABLE structure_index')

    def test_warm_reference_indexes_only_current_changes(self):
        self.approve()
        with patch.object(structural, '_index', wraps=structural._index) as parser:
            warm = Reference(self.store)
            warm.inspect(self.store.scan())
            self.assertEqual(warm.result['state'], 'intact')
            parser.assert_not_called()
            self.file.write_bytes(CHANGE)
            warm.inspect(self.store.scan())
            parser.assert_called_once()
            self.assertEqual(parser.call_args.args[1], CHANGE)
        self.cold()
        fresh = Reference(self.store)
        fresh.inspect(self.store.scan())
        self.assertEqual(warm.result, fresh.result)
        self.assertEqual([r['symbol'] for r in warm.result['issues']], ['zeta', 'alpha'])

    def test_legacy_and_corrupt_index_rebuild_without_approving_anything(self):
        self.approve()
        seal = Reference(self.store).seal
        self.cold()
        with patch.object(structural, '_index', wraps=structural._index) as parser:
            self.assertEqual(Reference(self.store).seal, seal)
            parser.assert_called_once()
        with self.store._database() as db:
            self.assertIsNone(db.execute("SELECT name FROM sqlite_master WHERE name='structure_index'").fetchone())
        self.assertEqual(Reference(self.store, warm_index=True).seal, seal)
        with self.store._database() as db:
            db.execute("UPDATE structure_index SET payload=x'7b' WHERE id=1")
        with patch.object(structural, '_index', wraps=structural._index) as parser:
            repaired = Reference(self.store, warm_index=True)
            self.assertEqual(repaired.seal, seal)
            parser.assert_called_once()
            parser.reset_mock()
            self.assertEqual(Reference(self.store).seal, seal)
            parser.assert_not_called()

    def test_approval_change_revokes_index_and_damaged_blobs_are_rejected(self):
        self.approve()
        with self.store._database() as db:
            previous = db.execute('SELECT payload, digest FROM structure_index').fetchone()
        self.file.write_bytes(CHANGE)
        self.approve()
        with self.store._database() as db:
            db.execute('UPDATE structure_index SET payload=?, digest=? WHERE id=1', previous)
        with patch.object(structural, '_index', wraps=structural._index) as parser:
            new = Reference(self.store, warm_index=True)
            self.assertEqual(new.contract.base['cost.py'][0]['zeta'][0].line, 1)
            self.assertEqual(parser.call_args.args[1], CHANGE)
        with self.store._database() as db:
            db.execute("UPDATE blobs SET data=? WHERE slot='structure'", (SOURCE,))
        self.assertEqual(Reference(self.store).result, {'state':'unavailable'})
        with self.store._database() as db:
            db.execute("UPDATE blobs SET data=? WHERE slot='structure'", (CHANGE,))
        Reference(self.store).disable()
        self.assertEqual(Reference(self.store).result, {'state':'off'})
        with self.store._database() as db:
            self.assertIsNone(db.execute("SELECT name FROM sqlite_master WHERE name='structure_index'").fetchone())

    @unittest.skipUnless(shutil.which('node'), 'Node.js is required for JS/TS indexing')
    def test_mixed_reference_preserves_js_diagnosis_and_requires_parser(self):
        ts = self.project / 'calls.ts'
        ts.write_text("import { multiply } from './math';\n"
                      'export function rate(amount: number, factor: number) {\n'
                      '  if (amount < factor) return 0;\n  return multiply(amount, factor);\n}\n', encoding='utf-8')
        self.approve()
        ts.write_text(ts.read_text(encoding='utf-8').replace('< factor','<= factor').replace('amount, factor);','amount);'),
                      encoding='utf-8')
        with patch.object(js_structural, 'index_many', wraps=js_structural.index_many) as parser:
            warm = agent.inspect_reference(self.store)[0]
            parser.assert_called_once()
            self.assertEqual(set(parser.call_args.args[0]), {'calls.ts'})
            self.assertEqual(parser.call_args.args[0]['calls.ts'][0], ts.read_bytes())
        self.assertEqual({row['code'] for row in warm['issues']}, {'forwarding','boundary_review'})
        with patch.object(js_structural, '_node', side_effect=js_structural.ParserUnavailable):
            self.assertEqual(Reference(self.store).result, {'state':'unavailable'})
        self.cold()
        self.assertEqual(agent.inspect_reference(self.store)[0], warm)
