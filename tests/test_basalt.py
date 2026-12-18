import json
import unittest
from unittest.mock import patch
from vcpn import cli, core, navigation
from vcpn.basalt import BasaltClient

class Client(unittest.TestCase):
    def test_export_lock_retry_is_not_applied_to_source(self):
        from tempfile import TemporaryDirectory
        from pathlib import Path
        from os import replace
        blocked=PermissionError('viewer')
        blocked.winerror=5
        with TemporaryDirectory() as tmp:
            path=Path(tmp)/'.vcpn'/'arch.map.json'
            calls=[]
            def delayed(src,dst):
                calls.append(dst)
                if len(calls)!=2:
                    raise blocked
                replace(src,dst)
            with patch.object(core.os,'replace',delayed):
                core.atomic_write(path,b'{}')
                with self.assertRaises(PermissionError):
                    core.atomic_write(Path(tmp)/'target.py',b'pass')
            self.assertEqual(calls,[path,path,Path(tmp)/'target.py'])
            self.assertEqual(path.read_bytes(),b'{}')
    def client(self,ctx=8192):
        self.engine=dict(model='local',max_context=8192,commit='123',kv='int8',quant='Q3',gpus='one')
        self.seen=[]
        def reply(client,route,payload=None):
            if route=='/health': return dict(service='basalt',loaded=True,max_context=8192,model='local')
            if route=='/metrics': return {'engine':self.engine}
            if route.endswith('/count_tokens'): return dict(input_tokens=2114)
            self.seen.append(payload)
            return dict(choices=[dict(finish_reason='stop',message=dict(content='{}'))],
                        timings={'prompt_ms':0.01,'predicted_ms':0.02},
                        usage={'prompt_tokens':2114,'completion_tokens':2})
        mock=patch.object(BasaltClient,'_request',reply)
        self.addCleanup(mock.stop)
        mock.start()
        return BasaltClient('http://127.0.0.1:1245','local',ctx,42,weights='a'*64)
    def test_actual_window(self):
        model=self.client(None)
        self.assertEqual(model.complete('source',{},1),('{}',(2114,2)))
        self.assertEqual(self.seen[0]['max_tokens'],8192-8-2114)
        self.assertEqual(model.provider,'basalt')
        self.assertEqual(self.seen[0]['seed'],42)
    def test_mismatch(self):
        with self.assertRaises(core.VCPNError): self.client(32768)
    def test_switch(self):
        model=self.client()
        self.engine['quant']='other'
        with self.assertRaises(core.VCPNError): model.complete('source',{},1)
        self.assertFalse(self.seen)
    def test_consent(self):
        args=cli.build_parser().parse_args(['run','--provider','basalt','--model','local','--allow-local-exec'])
        with self.assertRaises(core.VCPNError): cli.execute(args,None)
    def test_projection(self):
        node=dict(id='task',symbol='task',goal='Transform',file='a.py',tests=['tests.demo'])
        files={'a.py':b'def task():\n    pass\n','lib.py':b'CONST=5','tests/test_a.py':b'SECRET'}
        plan=dict(project='test',nodes=[node],read_only_modules=['lib.py'])
        core.validate_plan(plan,files)
        body=navigation.project_context({'plan':plan,'name':'test'},files)
        self.assertIn('CONST=5',body)
        self.assertNotIn('SECRET',body)
        for name in ('tests/test_a.py','a.py','other.py'):
            plan['read_only_modules']=[name]
            with self.assertRaises(core.VCPNError): core.validate_plan(plan,files)
