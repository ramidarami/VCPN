"""Offline wire and metadata scenarios. No model calls."""
import io
import json
import unittest
from http.client import IncompleteRead
from unittest.mock import Mock

from vcpn.core import ContextBudgetError, OutputBudgetError, VCPNError
from vcpn.models import LocalModel


DIGEST = 'a' * 64


def resident(size, tag='local:latest', digest=DIGEST):
    return {'name': tag, 'digest': digest, 'context_length': size}


class AutoContextTests(unittest.TestCase):
    def test_opt_in_stop_settings_including_stream(self):
        for streamed in (False,True):
            with self.subTest(streamed=streamed):
                model=LocalModel('ollama','http://127.0.0.1:1','local',
                                 request_timeout=15,max_output_tokens=22)
                model.opener=Mock()
                if streamed:
                    model.stream_observer=Mock()
                frame=dict(done=True,done_reason='length',eval_count=22,message={'content':'partial'})
                model.opener.open.return_value=io.BytesIO(json.dumps(frame).encode())
                with self.assertRaises(OutputBudgetError):
                    model.complete('test',{},1)
                request=model.opener.open.call_args
                self.assertEqual(request.kwargs['timeout'],15)
                self.assertEqual(json.loads(request.args[0].data)['options']['num_predict'],22)
                self.assertIsNone(model.last_metrics)

    def client(self, explicit=None):
        model = LocalModel('ollama', 'http://127.0.0.1:1', 'local', explicit)
        model.opener = Mock()
        self.ps = []
        self.info = {'general.architecture':'text', 'text.context_length':1048576,
                     'visual.context_length':4096}

        def observe(path, payload=None):
            if path == '/api/tags':
                return {'models':[{'name':'local:latest', 'digest':DIGEST}]}
            if path == '/api/show':
                self.assertEqual(payload, {'model':'local:latest'})
                return {'model_info':self.info, 'parameters':'num_ctx 16384'}
            self.assertEqual(path, '/api/ps')
            if isinstance(self.ps, Exception):
                raise self.ps
            return {'models':self.ps}

        model.ollama_metadata = observe
        return model

    def test_cold_auto_and_post_generation_measurement(self):
        model = self.client()
        meta = model.confirm_installed()
        self.assertEqual(meta['context_info'],dict(mode='auto',requested=None,model_max=1048576,
                                                 model_default=16384,resident=None,status='unloaded'))
        self.ps = [resident(65536,'other','b'*64),resident(32768)]
        output = '가'*700000
        response = {'done': True, 'message':{'content':output}}
        model.opener.open.return_value = io.BytesIO(json.dumps(response,ensure_ascii=False).encode())
        prompt='가'*100000
        self.assertEqual(model.complete(prompt,{},1)[0],output)
        request=model.opener.open.call_args
        self.assertIsNone(request.kwargs['timeout'])
        payload=json.loads(request.args[0].data)
        self.assertFalse(payload['truncate'])
        self.assertEqual(payload['options'],{'temperature':0})
        self.assertEqual(payload['messages'][1]['content'],prompt)
        self.assertEqual(model.context_info['resident'],32768)
        self.assertIsNone(meta['context_info']['resident'])

    def test_explicit_remains_independent_from_residency(self):
        model=self.client(24576)
        self.ps=[resident(8192)]
        model.confirm_installed()
        self.ps=[resident(16384)]
        model.opener.open.return_value=io.BytesIO(b'{"message":{"content":"ok"}}')
        model.complete_measured('x')
        payload=json.loads(model.opener.open.call_args.args[0].data)
        self.assertEqual(payload['options'],{'temperature':0,'num_ctx':24576})
        self.assertEqual(model.context_info['requested'],24576)
        self.assertEqual(model.context_info['resident'],16384)
        self.assertEqual(model.context_info['mode'],'explicit')

    def test_no_blind_fallback_when_context_metadata_is_missing_or_stale(self):
        model=self.client()
        self.info.pop('text.context_length')
        model.confirm_installed()
        self.assertIsNone(model.context_info['model_max'])
        for rows, size, status in (
            ([resident(524288,'local-alias')],524288,'resident'),
            ([resident(1000,'local-alias'),resident(2000,'second-alias')],None,'ambiguous'),
            ([resident(1000,'local-alias'),resident(2000)],2000,'resident'),
            ([resident(1024,digest='b'*64)],None,'mismatch'),
            ([resident(True)],None,'unknown'),
            ([resident(0)],None,'unknown'),
            ([resident(4096,digest=None)],4096,'resident'),
            (TimeoutError(),None,'unavailable'),
            (IncompleteRead(b'broken metadata'),None,'unavailable'),
            ([],None,'unloaded'),
        ):
            with self.subTest(status=status):
                self.ps=rows
                meta=model.refresh_context()
                self.assertEqual((meta['resident'],meta['status']),(size,status))

    def test_stream_large_frame_and_no_ps_preserves_answer(self):
        model=self.client()
        self.ps=OSError()
        model.confirm_installed()
        model.stream_observer=Mock()
        output='a'*2100000
        response={'done':True,'message':{'content':output}}
        model.opener.open.return_value=io.BytesIO(json.dumps(response).encode())
        self.assertEqual(model.complete_measured('x').text,output)
        self.assertEqual(model.context_info['status'],'unavailable')
        model.opener.open.assert_called_once()

    def test_truncation_fails_and_no_partial_success(self):
        model=self.client()
        model.opener.open.return_value=io.BytesIO(b'{"message":{"content":"partial"},"done_reason":"length"}')
        with self.assertRaises(ContextBudgetError):
            model.complete('test',{},1)
        self.assertIsNone(model.last_metrics)
        for invalid in (True,0,-1,'auto'):
            with self.assertRaises(VCPNError):
                self.client(invalid)
