"""Exercise the same private console routes used by the setup and question panels."""
import http.client
from html.parser import HTMLParser
import json
import os
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch

from vcpn import console, service, workspace as ws, _console_page as view


class Elements(HTMLParser):
    def __init__(self):
        super().__init__()
        self.ids = set()
        self.external = []
        self.duplicates = set()

    def handle_starttag(self, tag, attrs):
        for k, value in attrs:
            if k == 'id':
                if value in self.ids:
                    self.duplicates.add(value)
                self.ids.add(value)
            if k in ('src','href','action') and value:
                self.external.append(value)


class GuidedConsole(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        base = Path(temp.name).resolve()
        self.root = base/'Example'
        self.root.mkdir()
        (self.root/'test_ok.py').write_text('def test_ok(): pass\n')
        ctx = patch.dict(os.environ, VCPN_HOME=str(base/'store'))
        ctx.start()
        self.addCleanup(ctx.stop)
        folder = ws.open_store(self.root, create=True)
        ws.settings(self.root, folder, create=True)
        self.app = service.Service(self.root, folder)
        self.server = console.Server(self.app)
        self.addCleanup(self.server.server_close)
        worker = threading.Thread(target=self.server.serve_forever, args=(.02,), daemon=True)
        worker.start()
        self.addCleanup(worker.join, 2)
        self.addCleanup(self.server.shutdown)

    def request(self, action, local=True, **args):
        headers = {'Content-Type':'application/json'}
        if local:
            headers['X-VCPN']='local'
        c = http.client.HTTPConnection('127.0.0.1', self.server.server_port, timeout=4)
        try:
            c.request('POST', self.server.route+'api', json.dumps(dict(action=action,**args)), headers)
            r = c.getresponse()
            return r.status, json.loads(r.read() or b'{}')
        finally:
            c.close()

    def test_setup_has_no_external_assets_and_unique_controls(self):
        fields = Elements()
        fields.feed(self.server.page.decode())
        self.assertFalse(fields.duplicates)
        self.assertFalse(fields.external)
        self.assertTrue({'goal','deviceReview','firstRun','nextAction','restore','sendQuestion',
                         'shareState','copyHandoff','setupSteps','settingsTab'} <= fields.ids)
        self.assertIn(console._hash(view.SCRIPT), self.server.policy)
        self.assertIn(console._hash(view.STYLE), self.server.policy)
        self.assertNotIn(self.app.config['key'], self.server.page.decode())

    def test_goal_alone_does_not_grant_execution_or_ai(self):
        self.assertEqual(200, self.request('memory',goal='Protect shipping',decisions='')[0])
        self.assertEqual(self.app.config['goal'],'Protect shipping')
        self.assertEqual(self.app.config['mode'],'off')
        self.assertFalse(self.app.config['inject'] or self.app.config['automatic'])
        self.assertEqual(409, self.request('watch',mode='local',framework='unittest',
                                          automatic=True,auto_rollback=False)[0])
        self.assertEqual(409, self.request('local_models',engine='none')[0])

    def test_only_approved_session_can_receive_a_question(self):
        args = dict(engine='not-connected',model='example',prompt='Review the goal')
        self.assertEqual(403, self.request('local_question',False,**args)[0])
        self.assertEqual(409, self.request('local_question',**args)[0])
        self.assertEqual(0,self.app.activity.read()['requests'])

    def test_incomplete_answer_is_not_marked_done_by_control(self):
        answer = dict(answer='Fragment', complete=False)
        with patch('vcpn.local_question.ask',return_value=answer) as ask:
            self.assertEqual((200,answer),self.request('local_question',engine='local',model='m',prompt='ask'))
            ask.assert_called_once_with(self.app,'local','m','ask')
        self.assertNotIn('Fragment',json.dumps(self.app.activity.read()))
