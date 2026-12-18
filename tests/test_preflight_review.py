"""Preflight review: namespace tests, UTF-8 and bounded adaptive scope."""
import json
import shutil
import tempfile
import unittest
from pathlib import Path
from vcpn import core
from vcpn.models import ScriptedModel

ROOT = Path(__file__).resolve().parents[1]

class PreflightReview(unittest.TestCase):
    def test_namespace_final_deduplicated(self):
        src = {'tests/test_plain.py': b'''import unittest
from pathlib import Path
class Plain(unittest.TestCase):
    def test_once(self):
        marker=Path('marker')
        self.assertFalse(marker.exists())
        marker.touch()
        self.assertFalse(Path('tests/__init__.py').exists())
'''}
        ok, _, log = core.verify(src, ['tests.test_plain.Plain.test_once'], full=True)
        self.assertTrue(ok, log)
        self.assertIn('Ran 1 test', log)

    def test_format_and_syntax_not_scope_penalty(self):
        p=core.profile('low')
        for kind in ('FORMAT', 'SYNTAX'):
            self.assertEqual(core.adjust(12,1,p,kind),(12,0))

    def test_soft_scope_rebound_last_attempt(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)/'project'; shutil.copytree(ROOT/'examples/mini_shop',root)
            plan=core.read_json(root/'plan.json'); s=core.State.init(root,plan)
            try:
                model=ScriptedModel('fixture-A','pass')
                d=s.get(); d['model']={'id':model.identity,'profile':'low','source':'static configuration'}
                d['scope']=4; d['nodes']['discount']['attempts']=2
                s.save(d,'TEST_PREVIOUS_SCOPE',{})
                def complete(prompt,node,attempt):
                    return json.dumps({'file':node['file'],'old':'    return total - rate\n',
                        'new':'    multiplier = 1 - rate\n    subtotal = total * multiplier\n    result = subtotal\n    return result\n'}),None
                model.complete=complete
                self.assertTrue(core.run(s,model,max_attempts=3))
                self.assertEqual(s.get()['calls'],1)
                self.assertEqual(s.get()['nodes']['discount']['status'],'DONE')
                self.assertTrue(any(e['kind']=='SCOPE_REBOUND' for e in s.events()))
                self.assertLessEqual(s.get()['scope'],core.profile('low')['ceiling'])
            finally: s.db.close()

    def test_windows_entrypoint_utf8_and_quotes(self):
        for file in sorted(ROOT.glob('*.bat')):
            content=file.read_text(encoding='ascii')
            with self.subTest(file=file.name):
                self.assertIn('set "PYTHONUTF8=1"',content)
                self.assertIn('set "PYTHONIOENCODING=utf-8"',content)
                self.assertIn('pushd "%~dp0"',content)

    def test_scope_hard_ceiling_remains_absolute(self):
        node={'file':'x.py','symbol':'target'}
        src={'x.py':b'def target():\n    return 1\n'}
        raw=json.dumps({'file':'x.py','old':'    return 1\n','new':'    x = 0\n'+'    x += 1\n'*24+'    return x\n'})
        with self.assertRaisesRegex(core.PatchError,'SCOPE_LIMIT'):
            core.apply_patch(src,node,raw,4,24)
        self.assertEqual(src['x.py'],b'def target():\n    return 1\n')

    def test_soft_rebound_does_not_authorize_signature_or_file(self):
        src={'x.py':b'def target(a):\n    return a\n'}; node={'file':'x.py','symbol':'target'}
        for data in [dict(file='tests/test_x.py',old='return a',new='return 1'),dict(file='x.py',old='def target(a):',new='def target(a,b):')]:
            with self.assertRaisesRegex(core.PatchError,'SCOPE'):
                core.apply_patch(src,node,json.dumps(data),4,24)

    def test_namespace_nested_discovery_and_utf8(self):
        src={'tests/nested/test_nested.py':'''import unittest
class Nested(unittest.TestCase):
    def test_ok(self): print('한글 경로 ✓')
'''.encode('utf-8')}
        ok,_,log=core.verify(src,['tests.nested.test_nested.Nested.test_ok'],full=True)
        self.assertTrue(ok,log);self.assertIn('Ran 1 test',log);self.assertIn('한글 경로 ✓',log)

    def test_namespace_missing_required_is_failure(self):
        src={'tests/test_good.py':b'import unittest\nclass Good(unittest.TestCase):\n    def test_ok(self): pass\n'}
        ok,_,log=core.verify(src,['tests.test_good.Good.test_missing'],full=True)
        self.assertFalse(ok);self.assertIn('test_missing',log)

    def test_namespace_additional_discovered_failure_not_ignored(self):
        src={'tests/test_good.py':b'import unittest\nclass Good(unittest.TestCase):\n    def test_ok(self): pass\n',
             'tests/nested/test_bad.py':b'import unittest\nclass Bad(unittest.TestCase):\n    def test_bad(self): self.fail("must not omit me")\n'}
        ok,_,log=core.verify(src,['tests.test_good.Good.test_ok'],full=True)
        self.assertFalse(ok);self.assertIn('must not omit me',log)

    def test_namespace_custom_package_hook_fails_explicitly(self):
        src={'tests/nested/__init__.py':b'def load_tests(loader, tests, pattern): return tests\n',
             'tests/nested/test_good.py':b'import unittest\nclass Good(unittest.TestCase):\n    def test_ok(self): pass\n'}
        ok,_,log=core.verify(src,full=True)
        self.assertFalse(ok);self.assertIn('Custom package load_tests',log)
