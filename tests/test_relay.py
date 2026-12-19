"""Network tests use a disposable IPv4 loopback stub and no inference engine."""
from http.client import HTTPConnection
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import secrets
import threading
import unittest
from unittest.mock import patch

from vcpn.relay import Relay, upstream_port
from vcpn.relay_frames import Observer


def encoded(obj):
    return json.dumps(obj, ensure_ascii=False, separators=(',', ':')).encode('utf8')


class _Stub(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def _reply(self):
        case = self.server.test_case
        data = self.rfile.read(int(self.headers.get('Content-Length', '0')))
        case.seen.append((self.path, data, dict(self.headers)))
        if case.block:
            self.connection.settimeout(4)
            if self.connection.recv(1) == b'':
                case.disconnected.set()
            return
        self.send_response(case.status)
        self.send_header('Content-Type', case.mime)
        self.send_header('Set-Cookie', 'ignored=1')
        if case.status == 302:
            self.send_header('Location', 'http://127.0.0.1:1/never')
        self.send_header('Content-Length', str(sum(map(len, case.chunks))))
        self.end_headers()
        for i, chunk in enumerate(case.chunks):
            if i:
                case.release.wait(5)
            self.wfile.write(chunk)
            self.wfile.flush()
    do_POST = _reply
    do_GET = _reply


class ProjectRelay(unittest.TestCase):
    def setUp(self):
        self.seen, self.log, self.contexts = [], [], []
        self.chunks = [b'{"done":true,"prompt_eval_count":12,"eval_count":7}']
        self.status, self.mime, self.block = 200, 'application/json', False
        self.release = threading.Event()
        self.disconnected = threading.Event()
        self.finished = threading.Event()
        self.observed = threading.Event()
        self.stub = ThreadingHTTPServer(('127.0.0.1', 0), _Stub)
        self.stub.test_case = self
        self.addCleanup(self.stub.server_close)
        threading.Thread(target=self.stub.serve_forever, args=(0.08,), daemon=True).start()
        self.addCleanup(self.stub.shutdown)
        self.options = dict(upstream='http://127.0.0.1:' + str(self.stub.server_port),
                            inject=True, strength='minimal')
        self.key = secrets.token_hex(24)
        self.context_text = '보존할 목표'
        self.headers = {'Authorization': 'Bearer ' + self.key, 'Content-Type': 'application/json'}
        self.relay = Relay(0, self.key, self.options.copy, self.context, self.event)
        self.relay.start()
        self.addCleanup(self.relay.stop)
        self.addCleanup(self.release.set)

    def event(self, event, **data):
        self.log.append((event, data))
        if event == 'relay_response':
            self.finished.set()
        if event == 'relay_usage':
            self.observed.set()

    def context(self, strength):
        self.contexts.append(strength)
        return self.context_text

    def request(self, path='/api/chat', body=b'{}', headers=None, expected=200):
        client = HTTPConnection('127.0.0.1', self.relay.port, timeout=4)
        try:
            client.request('GET' if body is None else 'POST', path, body,
                           self.headers if headers is None else headers)
            with client.getresponse() as r:
                self.assertEqual(r.status, expected)
                self.assertIsNone(r.getheader('Set-Cookie'))
                self.assertIsNone(r.getheader('Location'))
                return r.read()
        finally:
            client.close()

    def test_auto_gate_preserves_unrelated_wire_and_accepts_overrides(self):
        self.options['context_mode']='auto'
        self.relay.relevant=lambda prompt: 'total.py' in prompt
        main=dict(role='user',content='What changed in total.py?')
        ordinary=dict(role='user',content='Name the capital of Italy.')
        general=encoded(dict(messages=[main,ordinary]))
        related=encoded(dict(messages=[ordinary,main]))
        self.request('/v1/chat/completions',general)
        self.assertEqual(self.seen[-1][1],general)
        self.assertEqual(self.contexts,[])
        self.assertTrue(any(k=='relay_skip' and v['reason']=='unrelated' for k,v in self.log))
        self.request('/v1/chat/completions',related)
        self.assertIn(b'[VCPN project data]',self.seen[-1][1])
        self.options['context_mode']='on'
        self.request('/v1/chat/completions',general)
        self.assertIn(b'[VCPN project data]',self.seen[-1][1])
        self.options['context_mode']='off'
        self.request('/v1/chat/completions',related)
        self.assertEqual(self.seen[-1][1],related)
        self.assertEqual(len(self.contexts),2)

    def test_exact_history_wire_prefix_and_live_toggle(self):
        prefix = ('{  "model" : "local",  "options" : {"temperature": 0.00},'
                  '"me\\u0073sages" : [ {"role":"system", "content":"고정 \\u0073"},\n'
                  '{"role":"user","content":"old"}, {"role":"assistant","content":"ok"},\n  ').encode()
        suffix = (b'{"role":"user","content":[{"type":"text","text":"new"}]},\n'
                  b'{"role":"assistant","tool_calls":[{"id":"one"}]},'
                  b'{"role":"tool","tool_call_id":"one","content":"{}"}], "tools":[]}')
        original = prefix + suffix
        result = self.request('/v1/chat/completions', original)
        self.assertEqual(result, self.chunks[0])
        path, sent, headers = self.seen[0]
        self.assertEqual('/v1/chat/completions', path)
        self.assertEqual(sent, prefix + encoded(dict(role='user',
                         content='[VCPN project data]\n보존할 목표')) + b',' + suffix)
        self.assertNotIn(self.key, repr(headers))
        self.assertNotIn('Authorization', headers)
        self.assertEqual(self.contexts, ['minimal'])
        self.options.update(inject=False, strength='strict')
        self.request('/api/chat', original)
        self.assertEqual(self.seen[-1][1], original)
        self.assertEqual(self.contexts, ['minimal'])
        self.options.update(inject=True)
        self.request('/api/chat', original)
        self.assertEqual(self.contexts, ['minimal', 'strict'])
        self.assertEqual(self.seen[-1][1], sent)
        self.assertNotIn(self.context_text, str(self.log))
        self.assertNotIn(self.key, str(self.log))

    def test_raw_warmup_and_absent_user_are_untouched(self):
        for path, packet in [
            ('/api/generate', {'model': 'local'}),
            ('/api/generate', {'prompt': 'warm', 'raw': True}),
            ('/api/generate', {'prompt': 'test', 'template': 'custom'}),
            ('/api/chat', {'messages': [{'role': 'system', 'content': 'sys'}]}),
        ]:
            self.request(path, encoded(packet))
            self.assertEqual(self.seen[-1][1], encoded(packet))
        self.assertEqual(len([e for e, row in self.log if e == 'relay_skip']), 4)

    def test_generate_and_responses_input(self):
        for path, field in [('/api/generate', 'prompt'), ('/v1/responses', 'input')]:
            original = {field: 'hello\n"world"', 'system': 'stable'}
            self.request(path, encoded(original))
            sent = json.loads(self.seen[-1][1])
            self.assertEqual(sent[field], '[VCPN project data]\n보존할 목표\n' + original[field])
            self.assertEqual(sent['system'], 'stable')
            self.request(path, encoded(sent))
            self.assertEqual(self.seen[-1][1], encoded(sent))

    def test_context_unavailable_leaves_request_intact(self):
        packet = b'{"messages":[{"role":"user","content":"build"}]}'
        with patch.object(self.relay, 'context', side_effect=ValueError('secret detail')):
            self.request(body=packet)
        self.assertIn('context_unavailable', str(self.log))
        self.assertNotIn('secret detail', str(self.log))
        self.assertEqual(self.seen[-1][1], packet)

    def test_ollama_chunked_upload_and_ndjson(self):
        self.mime = 'application/x-ndjson'
        frame = encoded({'message': {'content': '한글'}})
        self.chunks = [frame[:-4], frame[-4:] + b'\n' + self.chunks[0] + b'\n']
        self.release.set()
        result = self.request(body=iter([b'{"messages":[', b'{"role":"user","content":"x"}]}']))
        self.assertEqual(result, b''.join(self.chunks))
        self.assertEqual(len(json.loads(self.seen[0][1])['messages']), 2)
        self.assertTrue(self.finished.wait(1))
        self.assertEqual(self.log[-1][1]['input_tokens'], 12)
        self.assertEqual(self.log[-1][1]['output_tokens'], 7)

    def test_sse_stream_is_live_and_tool_frames_pass_unchanged(self):
        self.mime = 'text/event-stream'
        first = b'data: {"choices":[{"delta":{"content":"\x60\x60\x60py\\n"}}]}\n\n'
        tools = b'data: {"choices":[{"delta":{"tool_calls":[{"id":"private"}]}}]}\n\n'
        final = (b'data: {"usage":{"prompt_tokens":40,"completion_tokens":15},'
                 b'"choices":[]}\n\ndata: [DONE]\n\n')
        self.chunks = [first, tools, final]
        client = HTTPConnection('127.0.0.1', self.relay.port, timeout=3)
        self.addCleanup(client.close)
        client.request('POST', '/v1/chat/completions', b'{"stream":true}', self.headers)
        with client.getresponse() as result:
            self.assertEqual(result.read(len(first)), first)
            self.assertTrue(self.observed.wait(1))
            self.assertFalse(self.finished.is_set())
            self.release.set()
            self.assertEqual(result.read(), tools + final)
        self.assertTrue(self.finished.wait(1))
        self.assertNotIn('private', str(self.log))
        self.assertEqual(self.log[-1][1]['input_tokens'], 40)
        self.assertEqual(self.log[-1][1]['output_tokens'], 15)
        self.assertEqual(self.log[-1][1]['code_blocks'], 1)
        self.assertEqual(self.log[-1][1]['outcome'], 'done')

    def test_cancel_propagates_before_first_response_byte(self):
        self.block = True
        client = HTTPConnection('127.0.0.1', self.relay.port, timeout=4)
        client.request('POST', '/api/chat', b'{}', self.headers)
        client.close()
        self.assertTrue(self.disconnected.wait(3))
        self.assertTrue(self.finished.wait(2))
        self.assertNotEqual(self.log[-1][1]['outcome'], 'done')

    def test_metadata_uses_same_auth_without_context_or_usage(self):
        for path in ('/api/tags', '/api/ps', '/api/version', '/v1/models', '/api/show'):
            headers = {'X-API-Key': self.key, 'Content-Type': 'application/json'}
            self.request(path, b'{}' if path == '/api/show' else None, headers)
            self.assertNotIn(self.key, str(self.seen[-1]))
        self.assertEqual(len(self.seen), 5)
        self.assertEqual(self.log, [])
        self.assertEqual(self.contexts, [])

    def test_no_arbitrary_route_model_or_client(self):
        for path in ('/api/pull', '/api/delete', '/api/chat?key=x', '/admin', '/v1/models'):
            self.request(path, expected=404)
        self.request(headers={}, expected=401)
        self.request(headers={**self.headers, 'X-API-Key': self.key}, expected=401)
        for bad in ({'Host': 'another'}, {'Origin': 'http://elsewhere'}, {'X-VCPN-Relay': '1'}):
            self.request(headers={**self.headers, **bad}, expected=403)
        for raw in (b'{"name":"a-cloud"}', b'{"model":"test:cloud"}', b'{"model":"http://other"}',
                    b'{"cloud":true}', b'[]', b'{"model":"ok","model":"other"}', b'{"value":NaN}'):
            self.request(body=raw, expected=400)
        self.assertEqual(self.seen, [])

    def test_no_proxy_loop_or_ambient_host(self):
        for origin in ('http://127.0.0.1:0', 'http://127.0.0.1:65536', 'http://127.0.0.1:80/path',
                       'http://localhost:80', 'http://[::1]:88', 'http://127.0.0.1:80?host=remote'):
            with self.assertRaises(ValueError):
                upstream_port(origin)
        self.options['upstream'] = f'http://127.0.0.1:{self.relay.port}'
        self.request(expected=503)
        self.assertEqual(self.seen, [])

    def test_status_and_errors_do_not_escape(self):
        self.status = 302
        self.request(expected=502)
        self.status = 404
        self.chunks = [b'{"error":"private error"}']
        self.assertEqual(self.request(expected=404), self.chunks[0])
        self.assertNotIn('private error', str(self.log))

    def test_observation_buffer_cap_does_not_stop_later_frames(self):
        callback = unittest.mock.Mock()
        obs = Observer('application/x-ndjson', callback)
        with patch('vcpn.relay_frames._OBSERVE_LIMIT', 32):
            obs.feed(b'{' + b'a' * 50 + b'}\n{"eval_count":55}\n')
        obs.finish()
        self.assertEqual(obs.counts, dict(input_tokens=None, output_tokens=55, code_blocks=0))

    def test_limits_never_send_partial_request(self):
        with patch('vcpn.relay._MAX_BYTES', 4):
            self.request(body=b'{"ok":true}', expected=413)
        self.assertEqual(self.seen, [])

    def test_note_that_cannot_fit_never_truncates_history(self):
        packet = b'{"messages":[{"role":"user","content":"keep"}]}'
        with patch('vcpn.relay._MAX_BYTES', len(packet)):
            self.request(body=packet)
        self.assertTrue(self.finished.wait(1))
        self.assertEqual(self.seen[0][1], packet)
        self.assertIn('request_capacity', str(self.log))
        self.assertFalse(self.log[0][1]['injected'])

    def test_stop_or_change_of_upstream_aborts_before_dispatch(self):
        def revoke(strength):
            self.options['upstream'] = ''
            return 'context'
        with patch.object(self.relay, 'context', side_effect=revoke):
            self.request(body=b'{"messages":[{"role":"user","content":"keep"}]}', expected=503)
        self.assertEqual(self.seen, [])
        self.assertTrue(self.finished.wait(1))
        self.assertEqual(self.log[-1][1]['outcome'], 'unavailable')

    def test_early_stream_end_is_not_reported_as_complete(self):
        self.mime = 'text/event-stream'
        self.chunks = [b'data: {"choices":[{"delta":{"content":"abc"}}]}\n\n']
        self.assertEqual(self.request('/v1/chat/completions', b'{}'), self.chunks[0])
        self.assertTrue(self.finished.wait(1))
        self.assertEqual(self.log[-1][1]['outcome'], 'interrupted')
        self.assertIsNone(self.log[-1][1]['output_tokens'])
