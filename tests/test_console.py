"""Exercise the user-facing service with disposable registrations, no model or host app."""
import contextlib
import http.client
import io
import json
import os
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch

from vcpn import cli, console, launcher, workspace as ws
from vcpn.managed import Managed, NEXT
from vcpn.service import Service


class Project(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        base = Path(temp.name).resolve()
        self.root = base / 'example'
        self.root.mkdir()
        env = patch.dict(os.environ, VCPN_HOME=str(base/'private'))
        env.start()
        self.addCleanup(env.stop)
        self.folder = ws.open_store(self.root, create=True)
        ws.settings(self.root, self.folder, create=True)
        self.service = Service(self.root, self.folder)
        self.addCleanup(self.service.stop)

    def command(self, *args):
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            return cli.main(['--project', str(self.root), *args])

    def test_no_test_execution_before_consent(self):
        self.service.start()
        self.assertEqual(self.service.status()['guard']['mode'], 'off')
        with self.assertRaises(ValueError):
            self.service.action('check', {})
        with self.assertRaises(ValueError):
            self.service.action('watch',dict(mode='local',framework='unittest',automatic=True,auto_rollback=False))
        self.assertEqual(self.command('setup','--configure-only','--automatic'),2)

    def test_consent_tied_to_interpreter_and_rollback_separate(self):
        self.assertEqual(self.command('setup','--configure-only','--trust-local','--automatic'),0)
        cfg = ws.settings(self.root,self.folder)
        self.assertEqual(cfg['mode'],'local')
        self.assertTrue(cfg['automatic'])
        self.assertFalse(cfg['auto_rollback'])
        with patch.object(ws,'interpreter',return_value='different'):
            self.assertEqual(ws.settings(self.root,self.folder)['mode'],'off')
        with self.assertRaises(ValueError):
            self.service.action('watch',dict(mode='local',framework='unittest',trust=True,
                                             automatic=True,auto_rollback=True))

    def test_isolated_runner_selection(self):
        self.assertEqual(self.command('setup','--configure-only','--hyperv','--framework','pytest'),2)
        self.assertEqual(self.command('setup','--configure-only','--hyperv'),0)
        self.assertEqual(ws.settings(self.root,self.folder)['mode'],'hyperv')

    def test_local_store_not_a_project_trust_file(self):
        with patch.dict(os.environ,VCPN_HOME=str(self.root/'config')):
            with self.assertRaises(ValueError):
                ws.open_store(self.root,create=True)
        with ws.exclusive(self.folder):
            with self.assertRaises(ValueError):
                with ws.exclusive(self.folder):
                    self.fail('Duplicate writer')

    def test_workspace_replacement_requires_new_consent(self):
        self.root.rename(self.root.with_name('old'))
        self.root.mkdir()
        with self.assertRaises(ValueError):
            self.service.status()
        with self.assertRaises(ValueError):
            ws.registered(self.folder.name)

    def test_engine_and_context_are_separate_opt_ins(self):
        s=self.service
        for endpoint in ('https://example.org','http://localhost:8020/v1','http://0.0.0.0:9000'):
            with self.assertRaises(ValueError):
                s.action('engine',{'upstream':endpoint,'trust':True})
        with self.assertRaises(ValueError):
            s.action('engine',{'upstream':'http://localhost:8020'})
        with self.assertRaises(ValueError):
            s.action('context',dict(strength='standard',inject=True))
        s.action('memory',dict(goal='A',decisions='B'))
        s.action('engine',dict(upstream='http://localhost:8020',trust=True))
        self.assertFalse(s.status()['config']['inject'])
        s.action('context',dict(strength='strict',inject=True))
        self.assertEqual(json.loads(s.context('minimal')),dict(goal='A'))
        self.assertEqual(json.loads(s.context('standard')),dict(goal='A',decisions='B'))
        self.assertNotIn(s.action('key',{})['key'],json.dumps(s.status()))
        s.action('engine',dict(upstream='http://localhost:8021',trust=True))
        self.assertFalse(s.status()['config']['inject'])
        s.action('disable',{})
        self.assertIsNone(s.status()['proxy'])

    def test_discovery_no_inference(self):
        with patch.object(ws,'detect_engines',return_value=[dict(label='local')]) as probe:
            self.service.action('discover',{})
        probe.assert_called_once()
        self.assertFalse(self.service.status()['engines_confirmed'])
        self.assertEqual(self.service.status()['activity']['requests'],0)

    def test_chat_diagnostic_opt_in_uses_saved_source_and_disconnect_clears_it(self):
        from vcpn import core
        source=self.root/'example.py'
        good=b'def split(amount, width):\n    return (amount + width // 2) // width\n'
        source.write_bytes(good)
        s=self.service
        s.start()
        s.action('memory',dict(goal='Preserve the approved allocation rule',decisions=''))
        s.action('engine',dict(upstream='http://127.0.0.1:8020',trust=True))
        s.action('context',dict(inject=True,strength='standard'))
        with self.assertRaises(ValueError):
            s.action('chat_diagnostics',dict(enabled=True,consent=True))
        with s.guard._lock:
            reference=s.guard._reference
            before=s.guard._store.scan()
            reference.enable(before,core.revision(before),dict(lock=True,scope='',imports='',calls=''))
        with self.assertRaises(ValueError):
            s.action('chat_diagnostics',dict(enabled=True))
        changed=good.replace(b'(amount + width // 2)',b'amount')
        source.write_bytes(changed)
        self.assertNotIn('feedback',s.context('standard'))
        s.action('chat_diagnostics',dict(enabled=True,consent=True))
        current=json.loads(s.context('standard'))['saved_source_feedback']
        self.assertIn('return_comparison',current)
        self.assertNotIn('verified_return_restore',current)
        self.assertEqual(source.read_bytes(),changed)
        source.write_bytes(good)
        self.assertEqual(json.loads(s.context('standard'))['saved_source_feedback']['state'],'intact')
        s.action('disable',{})
        self.assertNotIn('feedback',s.context('standard'))

    def test_cli_cancel_before_disconnecting(self):
        with patch.object(launcher, '_installed',return_value=str(Path(launcher.__file__).resolve())), \
                patch('importlib.metadata.distribution') as package, \
                patch('sys.stdin.isatty',return_value=False),patch.object(launcher,'_discard') as discard:
            package.return_value.locate_file.return_value=launcher.__file__
            self.assertEqual(self.command('uninstall'),2)
            discard.assert_not_called()

    def test_cli_rejects_other_installation(self):
        with patch.object(launcher,'_installed',return_value=''), \
                patch('importlib.metadata.distribution') as package,patch.object(launcher,'_discard') as discard:
            package.return_value.locate_file.return_value=launcher.__file__
            self.assertEqual(self.command('uninstall','--yes'),2)
            discard.assert_not_called()

    def test_console_settings_drive_real_relay(self):
        from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
        captured=[]
        class Engine(BaseHTTPRequestHandler):
            def log_message(self,*args):
                pass
            def do_POST(self):
                captured.append(self.rfile.read(int(self.headers['Content-Length'])))
                self.send_response(200)
                self.send_header('Content-Type','application/json')
                self.end_headers()
                self.wfile.write(b'{"done":true,"prompt_eval_count":15,"eval_count":6}')
        with ThreadingHTTPServer(('127.0.0.1',0),Engine) as engine:
            thread=threading.Thread(target=engine.serve_forever, args=(.05,))
            thread.start()
            try:
                s=self.service
                s.action('engine',dict(upstream='http://localhost:'+str(engine.server_port),trust=True))
                s.action('memory',dict(goal='goal',decisions='history'))
                obj=b'{"messages":[{"role":"system","content":"stable"},{"role":"user","content":"question"}]}'
                for value in (False,True,False):
                    s.action('context',dict(strength='standard',inject=value))
                    conn=http.client.HTTPConnection('127.0.0.1',s.relay.port,timeout=3)
                    try:
                        conn.request('POST','/api/chat',obj,{'Content-Type':'application/json',
                                    'Authorization':'Bearer '+s.action('key',{})['key']})
                        response=conn.getresponse()
                        self.assertEqual(response.status,200)
                        self.assertTrue(json.loads(response.read())['done'])
                    finally:
                        conn.close()
                self.assertEqual(captured[::2],[obj,obj])
                self.assertTrue(captured[1].startswith(obj.split(b'{"role":"user"')[0]))
                self.assertIn('history',json.loads(captured[1])['messages'][1]['content'])
                counts=s.status()['activity']
                self.assertEqual((counts['requests'],counts['injected']),(3,1))
                self.assertEqual((counts['input_tokens'],counts['output_tokens']),(45,18))
                self.assertNotIn('question',str(counts))
            finally:
                engine.shutdown()
                thread.join()

    def test_mcp_permission_and_live_revocation(self):
        s=self.service
        s.action('memory',dict(goal='private objective',decisions='not shared'))
        s.action('connect',dict(id='claude',consent=True))
        obj=Managed(self.folder.name,'claude')
        with self.assertRaises(ValueError):
            Managed(self.folder.name,'claude',True)
        res=obj.call()
        self.assertFalse(res['isError'])
        self.assertNotIn('private objective',str(res))
        self.assertTrue(next(c for c in s.status()['clients'] if c['id']=='claude')['seen'])
        s.action('disconnect',dict(id='claude',consent=True))
        self.assertTrue(obj.call()['isError'])
        s.action('connect',dict(id='claude',share_task=True,consent=True))
        obj=Managed(self.folder.name,'claude',True)
        self.assertIn('private objective',str(obj.call(NEXT['name'])))
        self.assertEqual(self.command('disconnect'),0)
        self.assertTrue(obj.call()['isError'])

    def test_disconnect_all_restores_exact_config_and_revokes_trust(self):
        cfg=self.root/'.mcp.json'
        original=b'{ "mcpServers" : {} }\r\n'
        cfg.write_bytes(original)
        key=self.service.config['key']
        self.assertEqual(self.command('setup','--configure-only','--connect','claude','--trust-local'),0)
        self.assertNotEqual(cfg.read_bytes(),original)
        self.assertEqual(self.command('disconnect','--all'),0)
        self.assertEqual(cfg.read_bytes(),original)
        self.assertEqual(launcher._all(),[])
        current=ws.settings(self.root,self.folder)
        self.assertEqual(current['mode'],'off')
        self.assertNotEqual(key,current['key'])

    def test_config_conflict_cannot_reenable_disconnected_workspace(self):
        self.assertEqual(self.command('setup','--configure-only','--connect','claude'),0)
        cfg=self.root/'.mcp.json'
        registered=cfg.read_bytes()
        cfg.write_bytes(b'not json')
        self.assertEqual(self.command('disconnect'),2)
        self.assertEqual(cfg.read_bytes(),b'not json')
        self.assertEqual(self.command('setup','--configure-only'),2)
        cfg.write_bytes(registered)
        with self.assertRaises(ValueError):
            Managed(self.folder.name,'claude')
        self.assertEqual(self.command('disconnect'),0)
        self.assertFalse(cfg.exists())

    def test_multi_connect_checks_all_before_writing(self):
        (self.root/'.mcp.json').write_bytes(b'not json')
        self.assertEqual(self.command('setup','--configure-only','--connect','cursor','--connect','claude'),2)
        self.assertFalse((self.root/'.cursor').exists())

    def test_orphan_receipt_blocks_removal(self):
        (self.folder/'settings.json').unlink()
        (self.folder/'mcp-cursor.json').write_bytes(b'{}')
        with self.assertRaises(ValueError):
            launcher._all()

    def test_monitor_reports_unknown_usage(self):
        a=self.service.activity
        a.emit('relay_request',request_id='one',injected=True)
        a.emit('relay_usage',request_id='one',code_blocks=2)
        self.assertEqual(a.read()['active'][0]['code_blocks'],2)
        a.emit('relay_response',request_id='one',outcome='done',code_blocks=2)
        self.assertEqual((a.read()['unknown'],a.read()['injected'],a.read()['completed']),(1,1,1))
        self.assertFalse(a.read()['active'])

    def test_control_channel(self):
        with console.Server(self.service) as server:
            thread=threading.Thread(target=server.serve_forever,kwargs={'poll_interval':.05})
            thread.start()
            try:
                def request(route,body=None,headers=None):
                    conn=http.client.HTTPConnection('127.0.0.1',server.server_port,timeout=3)
                    try:
                        conn.request('POST' if body else 'GET',route,body,headers or {})
                        response=conn.getresponse()
                        return response.status,response.read()
                    finally:
                        conn.close()
                self.assertEqual(request('/')[0],403)
                self.assertEqual(request(server.route)[0],200)
                path=server.route+'api'
                payload=json.dumps({'action':'status'})
                headers={'Content-Type':'application/json','X-VCPN':'local'}
                self.assertEqual(request(path,payload)[0],403)
                self.assertEqual(request(path,payload,dict(headers,Origin='https://example.org'))[0],403)
                self.assertEqual(request(path,payload,dict(headers,Host='localhost'))[0],403)
                code,body=request(path,payload,headers)
                self.assertEqual(code,200)
                self.assertNotIn('key',json.loads(body)['config'])
                ws.save(self.folder/'session.json',dict(port=server.server_port,route=server.route))
                self.assertEqual(console.signal(self.folder,'ping'),server.origin+server.route)
            finally:
                server.shutdown()
                thread.join()
