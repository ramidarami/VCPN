"""Boundary cases for review fixes, including real loopback HTTP (not inference)."""
import io
import json
import shutil
import tempfile
import threading
import unittest
import urllib.error
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

from vcpn import core
from vcpn.core import State, VCPNError, PatchError, ContextBudgetError, apply_patch, packet, profile, sources, verify, run, read_json
from vcpn.models import LocalModel, ScriptedModel

ROOT = Path(__file__).resolve().parents[1]


class Edges(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name) / 'project'
        shutil.copytree(ROOT / 'examples/mini_shop', self.root)
        self.plan = read_json(self.root / 'plan.json')
        self.addCleanup(self.tmp.cleanup)

    def init(self, **kwargs):
        s = State.init(self.root, self.plan, **kwargs)
        self.addCleanup(s.db.close)
        return s

    def test_crlf_lf_model_replacement(self):
        src = {'x.py': b'def target():\r\n    return 1\r\ndef second():\r\n    return 9\r\n'}
        raw = json.dumps({'file':'x.py','old':'    return 1\n','new':'    return 2'})
        result,_ = apply_patch(src,{'file':'x.py','symbol':'target'},raw,12)
        self.assertEqual(result['x.py'],src['x.py'].replace(b'return 1',b'return 2'))

    def test_eof_without_newline_preserved(self):
        src={'x.py':b'def target():\n    return 1'}
        raw=json.dumps({'file':'x.py','old':'return 1','new':'return 2\n'})
        result,_=apply_patch(src,{'file':'x.py','symbol':'target'},raw,12)
        self.assertEqual(result['x.py'],b'def target():\n    return 2')

    def test_fence_is_not_arbitrary_extraction(self):
        src={'x.py':b'def target():\n    return 1\n'}; node={'file':'x.py','symbol':'target'}
        raw=json.dumps({'file':'x.py','old':'return 1','new':'return 2'})
        for bad in ['explanation\n```json\n'+raw+'\n```',raw+'\n'+raw,'```json\n'+raw+'\n```\n```json\n'+raw+'\n```','{"file":"x.py","file":"x.py","old":"return 1","new":"return 2"}']:
            with self.subTest(bad=bad),self.assertRaisesRegex(PatchError,'FORMAT'):
                apply_patch(src,node,bad,12)

    def test_boundary_normalization_does_not_allow_scope_escape(self):
        src={'x.py':b'def target():\n    return 1\ndef other():\n    return 9\n'}
        raw=json.dumps({'file':'x.py','old':'    return 1\n','new':'    return 2\nprint(123)'})
        with self.assertRaisesRegex(PatchError,'SCOPE'):
            apply_patch(src,{'file':'x.py','symbol':'target'},raw,12)

    def test_context_multibyte_budget_and_optional_feedback(self):
        s=self.init(); d=s.get(); n=self.plan['nodes'][0]; src=s.snapshot()
        n=dict(n,goal='한글 목표와 계약을 유지하세요. '+n['goal'])
        a=LocalModel('compatible','http://127.0.0.1:1','test',3072)
        feedback=('SEMANTIC','한글과 역슬래시 \\ 및 따옴표 "\n'*400)
        prompt=packet(d,n,src,12,profile('low'),'D',feedback,a.input_byte_budget)
        a.validate_prompt(prompt)
        self.assertIsNone(a.input_byte_budget)
        self.assertIn(feedback[1],prompt)
        self.assertIn(n['goal'],prompt); self.assertIn(n['tests'][0],prompt); self.assertIn('Last failure (SEMANTIC)',prompt)
        self.assertIn('return total - rate',prompt)

    def test_context_pause_resumes_with_larger_context(self):
        self.plan['nodes'][0]['goal']+='x'*6800
        s=self.init(); a=LocalModel('compatible','http://127.0.0.1:1','test',8192)
        with patch.object(a,'complete',side_effect=ContextBudgetError('provider context full')) as complete:
            self.assertFalse(run(s,a)); complete.assert_called_once()
            self.assertIn(self.plan['nodes'][0]['goal'],complete.call_args.args[0])
        self.assertEqual(s.get()['nodes']['discount']['status'],'ACTIVE')
        b=LocalModel('compatible','http://127.0.0.1:1','test',16384)
        with patch.object(b,'complete',side_effect=ScriptedModel(behavior='pass').complete) as complete:
            self.assertTrue(run(s,b)); self.assertEqual(complete.call_count,1)
        d=s.get();self.assertEqual(d['calls'],2);self.assertEqual(d['nodes']['discount']['attempts'],2);self.assertEqual(d['nodes']['discount']['status'],'DONE')

    def test_explicit_provider_context_error(self):
        s=self.init();a=LocalModel('compatible','http://127.0.0.1:1','test',8192)
        err=urllib.error.HTTPError(a.endpoint,400,'bad request',{},io.BytesIO(b'{"error":{"code":"context_length_exceeded"}}'))
        with patch.object(a.opener,'open',side_effect=err) as send:
            self.assertFalse(run(s,a));send.assert_called_once()
        d=s.get();self.assertEqual(d['calls'],1);self.assertEqual(d['nodes']['discount']['attempts'],1)
        self.assertEqual(d['nodes']['discount']['status'],'ACTIVE');self.assertEqual(s.events()[-1]['phase'],'adapter')

    def test_provider_context_rejection_respects_attempt_budget(self):
        s=self.init();a=LocalModel('compatible','http://127.0.0.1:1','test',8192)
        err=urllib.error.HTTPError(a.endpoint,400,'bad request',{},io.BytesIO(b'{"error":{"code":"context_length_exceeded"}}'))
        with patch.object(a.opener,'open',side_effect=err) as send:
            self.assertFalse(run(s,a,max_attempts=1));send.assert_called_once()
        self.assertEqual(s.get()['calls'],1)
        self.assertEqual(s.get()['nodes']['discount']['status'],'BLOCKED')
        self.assertFalse(s.events()[-1]['resumable'])

    def test_data_revision_and_exclusions(self):
        data=self.root/'tests'/'fixture.yaml';data.write_text('value: 1\n')
        (self.root/'.env').write_text('NOT_A_REAL_SECRET=fixture\n')
        (self.root/'credentials.json').write_text('{}')
        (self.root/'build').mkdir();(self.root/'build'/'artifact.json').write_text('{}')
        s=self.init();src=s.snapshot();self.assertIn('tests/fixture.yaml',src)
        self.assertNotIn('credentials.json',src);self.assertNotIn('.env',src);self.assertNotIn('build/artifact.json',src)
        self.assertNotIn('tests/fixture.yaml',read_json(s.cap/'arch.map.json'))
        data.write_text('value: 2\n')
        with self.assertRaisesRegex(VCPNError,'stale'):run(s,ScriptedModel())

    def test_snapshot_limits_persist_and_fail_closed(self):
        s=self.init(limits={'max_files':16,'max_bytes':10000,'max_file_bytes':5000})
        self.assertEqual(s.limits['max_files'],16);self.assertEqual(s.get()['snapshot_limits'],s.limits)
        other=State(self.root);self.addCleanup(other.db.close);self.assertEqual(other.limits,s.limits)
        (self.root/'extra.txt').write_bytes(b'x'*5001)
        with self.assertRaisesRegex(VCPNError,'snapshot byte limit'):other.snapshot()

    def test_invalid_path_refused(self):
        with self.assertRaisesRegex(VCPNError,'unsafe candidate snapshot path'):
            verify({'../not_inside.json':b'{}'})

    def test_missing_required_test_not_silently_dropped(self):
        src={'tests/__init__.py':b'', 'tests/test_good.py':b'import unittest\nclass Good(unittest.TestCase):\n    def test_ok(self): pass\n'}
        ok,kind,log=verify(src,['tests.test_good.Good.test_missing'],full=True)
        self.assertFalse(ok);self.assertIn('test_missing',log)

    def test_legacy_capsule_not_auto_migrated(self):
        s=self.init();d=s.get();d.pop('snapshot_schema');s.save(d,'LEGACY_TEST',{})
        before=(s.cap/'state.sqlite').read_bytes()
        with self.assertRaisesRegex(VCPNError,'legacy capsule'):State(self.root)
        self.assertEqual(before,(s.cap/'state.sqlite').read_bytes())


class LoopbackHandler(BaseHTTPRequestHandler):
    def log_message(self,*args): pass
    def do_POST(self):
        payload=json.loads(self.rfile.read(int(self.headers['Content-Length'])))
        self.server.payloads.append(payload)
        raw=json.dumps({'file':'shop/cart.py','old':'    return total - rate\n','new':'    return total * (1 - rate)'})
        obj={'choices':[{'message':{'content':'```json\n'+raw+'\n```'}}],'usage':{'prompt_tokens':23,'completion_tokens':17}}
        body=json.dumps(obj).encode()
        self.send_response(200);self.send_header('Content-Length',str(len(body)));self.end_headers();self.wfile.write(body)

class LoopbackPipeline(unittest.TestCase):
    def test_compatible_fenced_patch_and_reported_usage(self):
        tmp=tempfile.TemporaryDirectory();self.addCleanup(tmp.cleanup)
        root=Path(tmp.name)/'project';shutil.copytree(ROOT/'examples/mini_shop',root)
        s=State.init(root,read_json(root/'plan.json'));self.addCleanup(s.db.close)
        with ThreadingHTTPServer(('127.0.0.1',0),LoopbackHandler) as server:
            server.payloads=[];t=threading.Thread(target=server.serve_forever,daemon=True);t.start()
            try:
                a=LocalModel('compatible',f'http://127.0.0.1:{server.server_port}','fixture-http',8192,True)
                self.assertTrue(run(s,a));self.assertEqual(len(server.payloads),1)
                self.assertEqual(server.payloads[0]['response_format'],{'type':'json_object'})
                d=s.get();self.assertEqual(d['calls'],1);self.assertEqual(d['input_tokens'],23);self.assertEqual(d['output_tokens'],17);self.assertEqual(d['unknown_usage_calls'],0)
                self.assertEqual(d['nodes']['discount']['status'],'DONE')
            finally:server.shutdown();t.join()
