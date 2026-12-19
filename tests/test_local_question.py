"""Offline console tests through the actual per-engine Relay on loopback."""
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import threading
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from vcpn import devices, engine_discovery, local_question as question, service


class _Engine(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def _respond(self, obj, status=200):
        body = json.dumps(obj).encode()
        self.send_response(status)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        self.server.auth.append(self.headers.get('Authorization'))
        self.server.catalog_hook()
        if self.path == '/api/tags':
            self._respond(dict(models=self.server.tags))
        elif self.path == '/v1/models':
            self._respond(dict(data=self.server.ids))
        else:
            self._respond({}, 404)

    def do_POST(self):
        self.server.auth.append(self.headers.get('Authorization'))
        data = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
        self.server.requests.append((self.path, data))
        self.server.entered.set()
        self.server.release.wait(5)
        self._respond(self.server.response, self.server.code)


class LocalQuestion(unittest.TestCase):
    def setUp(self):
        stub = self.stub = ThreadingHTTPServer(('127.0.0.1', 0), _Engine)
        stub.entered, stub.release = threading.Event(), threading.Event()
        stub.release.set()
        stub.auth, stub.requests, stub.code = [], [], 200
        stub.catalog_hook = lambda: None
        stub.tags = [dict(name='near'), dict(name='other', remote_model='hidden')]
        stub.ids = [dict(id='near'), dict(id='remote:cloud'), dict(id='near'), {}]
        stub.response = dict(choices=[dict(message=dict(content='Hello'), finish_reason='stop')],
                             usage=dict(prompt_tokens=11, completion_tokens=3))
        worker = threading.Thread(target=stub.serve_forever, args=(.03,), daemon=True)
        worker.start()
        self.addCleanup(worker.join, 2)
        self.addCleanup(stub.server_close)
        self.addCleanup(stub.shutdown)
        activity = service.Activity()
        self.app = SimpleNamespace(lock=threading.RLock(), _ensure=lambda: None,
                                   context=lambda strength:'shared goal', relevant=lambda prompt:True, activity=activity,
                                   emit=activity.emit, config=dict(inject=False, strength='minimal'))
        self.app.devices = devices.Devices(self.app)
        self.addCleanup(self.app.devices.close)
        self.addCleanup(stub.release.set)

    def connect(self, protocol):
        port = self.stub.server_port
        row = dict(id='selected', label='Example', origin='http://127.0.0.1:'+str(port),
                   _owner=engine_discovery.listener(port), _method=protocol, auth_required=False)
        self.app.devices._open(row, '')

    def test_openai_relay_not_direct_and_no_private_replay(self):
        self.connect('openai')
        self.assertEqual(question.models(self.app, 'selected'), {'models': ['near']})
        self.assertEqual(self.stub.requests, [])
        self.assertEqual(question.ask(self.app, 'selected', 'near', 'private question'),
                         dict(answer='Hello', complete=True))
        self.assertEqual(self.stub.requests, [('/v1/chat/completions', dict(
            model='near', messages=[dict(role='user', content='private question')], stream=False))])
        self.assertEqual(self.stub.auth, [None, None, None])
        events = self.app.activity.read()
        self.assertEqual(events['requests'], 1)
        self.assertEqual(events['injected'], 0)
        self.assertNotIn('private question', json.dumps(events))

    def test_ollama_injection_and_incomplete_answer(self):
        self.connect('ollama')
        self.assertEqual(question.models(self.app, 'selected')['models'], ['near'])
        self.app.config['inject'] = True
        self.stub.response = dict(message=dict(content='일부'), done=True, done_reason='length')
        answer = question.ask(self.app, 'selected', 'near', '시작')
        self.assertEqual(answer, dict(answer='일부', complete=False))
        route, data = self.stub.requests[0]
        self.assertEqual(route, '/api/chat')
        self.assertIn('shared goal', data['messages'][0]['content'])
        self.assertEqual(data['messages'][1], dict(role='user', content='시작'))
        self.assertEqual(self.app.activity.read()['injected'], 1)

    def test_no_approval_no_question_or_unknown_model(self):
        with self.assertRaises(ValueError):
            question.models(self.app, 'selected')
        self.connect('openai')
        for engine, model, text in [('other', 'near', 'test'), ('selected', 'near', ' '),
                                    ('selected', 'remote:cloud', 'test'), ('selected', 'missing', 'test')]:
            with self.assertRaises(ValueError):
                question.ask(self.app, engine, model, text)
        self.assertEqual(self.stub.requests, [])

    def test_changed_listener_or_session(self):
        self.connect('openai')
        with patch.object(engine_discovery, 'listener', return_value='replaced'), self.assertRaises(ValueError):
            question.models(self.app, 'selected')
        self.stub.catalog_hook = lambda: self.app.devices.sessions.update(
            selected=self.app.devices.sessions['selected'].copy())
        with self.assertRaises(ValueError):
            question.ask(self.app, 'selected', 'near', 'test')
        self.assertEqual(self.stub.requests, [])

    def test_errors_and_lengths(self):
        self.connect('openai')
        self.stub.response['choices'][0]['finish_reason'] = 'length'
        self.assertFalse(question.ask(self.app, 'selected', 'near', 'test')['complete'])
        for code, body in ((200, dict(choices=[])), (200, dict(error='private detail')),
                           (503, dict(error='private detail'))):
            self.stub.code, self.stub.response = code, body
            with self.assertRaises(ValueError) as raised:
                question.ask(self.app, 'selected', 'near', 'test')
            self.assertNotIn('private detail', str(raised.exception))

    def test_does_not_hold_service_lock_during_generation(self):
        self.connect('openai')
        self.stub.release.clear()
        answers = []
        thread = threading.Thread(target=lambda: answers.append(
            question.ask(self.app, 'selected', 'near', 'test')), daemon=True)
        thread.start()
        try:
            self.assertTrue(self.stub.entered.wait(4))
            self.assertTrue(self.app.lock.acquire(timeout=1))
            self.app.lock.release()
        finally:
            self.stub.release.set()
            thread.join(4)
        self.assertEqual(answers, [dict(answer='Hello', complete=True)])
