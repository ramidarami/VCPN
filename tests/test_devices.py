"""Exercise the setup wizard through the service using two isolated local APIs."""
import http.client
import json
import os
from pathlib import Path
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest.mock import patch

from vcpn import devices, engine_discovery, service, workspace as ws, user_mcp


class LocalAPI(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        token = self.headers.get('Authorization')
        self.server.auth.append(token)
        if self.server.protected and token != 'Bearer test-session':
            self.send_error(401)
            return
        if self.path == '/v1/models':
            raw=json.dumps(dict(data=[dict(id=self.server.server_port)])).encode()
            self.send_response(200)
            self.send_header('Content-Type','application/json')
            self.send_header('Content-Length',str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)
        else:
            self.send_error(404)


class Devices(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base=Path(tmp.name).resolve()
        self.root=self.base/'demo'
        self.root.mkdir()
        self.home=self.base/'account'
        self.home.mkdir()
        for overlay in (patch.dict(os.environ, VCPN_HOME=str(self.base/'private'),
                                   CODEX_HOME=str(self.home/'profile')),
                        patch.object(Path,'home',return_value=self.home),
                        patch('vcpn.user_mcp.shutil.which',return_value='example')):
            overlay.start()
            self.addCleanup(overlay.stop)
        for k in ('CLAUDE_CONFIG_DIR','OPENCODE_CONFIG','OPENCODE_CONFIG_DIR','OPENCODE_CONFIG_CONTENT',
                  'CURSOR_CONFIG_DIR','XDG_CONFIG_HOME','OLLAMA_HOST'):
            os.environ.pop(k,None)
        self.apis=[]
        for _ in range(2):
            api=ThreadingHTTPServer(('127.0.0.1',0),LocalAPI)
            api.auth=[]
            api.protected=False
            self.apis.append(api)
            worker=threading.Thread(target=api.serve_forever,args=(.03,),daemon=True)
            worker.start()
            self.addCleanup(worker.join,2)
            self.addCleanup(api.server_close)
            self.addCleanup(api.shutdown)
        profiles=[dict(label='Example',origin='http://127.0.0.1:'+str(s.server_port)) for s in self.apis]
        self.ids=['engine-'+str(s.server_port) for s in self.apis]
        original=engine_discovery.probe
        allowed={row['origin'] for row in profiles}
        def local(origin,*args):
            return original(origin,*args) if origin in allowed else ('','')
        for overlay in (patch('vcpn.user_apps.engine_origins',return_value=profiles),
                        patch('vcpn.engine_discovery.probe',local)):
            overlay.start()
            self.addCleanup(overlay.stop)
        folder=ws.open_store(self.root,create=True)
        ws.settings(self.root,folder,create=True)
        self.app=service.Service(self.root,folder)
        self.addCleanup(self.app.stop)

    def rows(self):
        return {r['id']:r for r in self.app.action('devices',{})['items']}

    def pick(self,*names):
        rows=self.rows()
        return dict(consent=True,selected=[dict(id=k,fingerprint=rows[k]['fingerprint']) for k in names])

    def fetch(self,port,key):
        conn=http.client.HTTPConnection('127.0.0.1',port,timeout=4)
        try:
            conn.request('GET','/v1/models',headers={'Authorization':'Bearer '+key})
            res=conn.getresponse()
            return res.status,res.read()
        finally:
            conn.close()

    def test_multi_engine_keys_routes_primary_and_restore(self):
        req=self.pick(*self.ids)
        self.assertFalse(devices._registry().exists())
        reply=self.app.action('apply_devices',req)
        self.assertEqual(reply['active'],self.ids[0])
        self.assertEqual(self.app.status()['engine_count'],2)
        keys=[]
        for idx,k in enumerate(self.ids):
            port=self.app.devices.sessions[k]['relay'].port
            key=self.app.action('device_key',dict(id=k))['key']
            keys.append(key)
            self.assertNotIn(key,json.dumps(reply)+json.dumps(self.app.status()))
            code,body=self.fetch(port,key)
            self.assertEqual(code,200)
            self.assertEqual(json.loads(body)['data'][0]['id'],self.apis[idx].server_port)
            self.assertTrue(all(x is None for x in self.apis[idx].auth))
        self.assertNotEqual(*keys)
        self.assertEqual(self.fetch(port,keys[0])[0],401)
        self.app.action('select_engine',dict(id=self.ids[1],consent=True))
        self.assertEqual(self.app.status()['proxy'],port)
        self.app.action('remove_devices',self.pick(*self.ids))
        self.assertFalse(self.app.status()['proxy'])
        self.assertFalse(devices._registry().exists())

    def test_no_consent_no_writes_and_no_duplicate(self):
        req=self.pick(self.ids[0])
        for consent in (False,1,None):
            with self.assertRaises(ValueError):
                self.app.action('apply_devices',dict(req,consent=consent))
        with self.assertRaises(ValueError):
            self.app.action('apply_devices',dict(req,selected=req['selected']*2))
        self.assertFalse(devices._registry().exists())
        self.assertFalse(self.app.devices.sessions)
        self.assertEqual(self.app.status()['guard']['mode'],'off')

    def test_protected_engine_key_is_scoped_and_not_persisted(self):
        self.apis[0].protected=True
        req=self.pick(self.ids[0])
        with self.assertRaises(ValueError):
            self.app.action('apply_devices',req)
        req['selected'][0]['credential']='test-session'
        self.app.action('apply_devices',req)
        key=self.app.action('key',{})['key']
        self.assertEqual(self.fetch(self.app.status()['proxy'],key)[0],200)
        self.assertEqual(self.apis[0].auth[-1],'Bearer test-session')
        all_data=devices._registry().read_text()+json.dumps(self.app.status())+json.dumps(self.rows())
        self.assertNotIn('test-session',all_data)
        self.assertNotIn(key,all_data)

    def test_listener_replacement_and_reapproval(self):
        k=self.ids[0]
        self.app.action('apply_devices',self.pick(k))
        port=self.app.status()['proxy']
        key=self.app.action('key',{})['key']
        with patch.object(engine_discovery,'listener',return_value='different'):
            self.assertEqual(self.fetch(port,key)[0],503)
        self.app.action('disable',{})
        self.assertEqual(self.rows()[k]['status'],'available')
        self.assertFalse(self.app.status()['proxy'])
        self.app.action('apply_devices',self.pick(k))
        self.assertNotEqual(key,self.app.action('key',{})['key'])

    def test_stale_profile_blocks_whole_selection(self):
        req=self.pick(self.ids[0],'claude')
        path=user_mcp._location('claude')
        path.write_bytes(b'{"changed":true}')
        with self.assertRaises(ValueError):
            self.app.action('apply_devices',req)
        self.assertEqual(path.read_bytes(),b'{"changed":true}')
        self.assertFalse(self.app.devices.sessions)
        self.assertFalse(user_mcp.registered())

    def test_late_failure_undoes_other_writes(self):
        req=self.pick(self.ids[0],'claude','cursor')
        before=user_mcp.connect
        def fail(client,fingerprint):
            if client=='cursor':
                raise PermissionError
            return before(client,fingerprint)
        with patch.object(user_mcp,'connect',fail),self.assertRaises(ValueError):
            self.app.action('apply_devices',req)
        self.assertFalse(user_mcp._location('claude').exists())
        self.assertFalse(user_mcp.registered())
        self.assertFalse(self.app.devices.sessions)

    def test_uninstall_restores_only_managed_profiles(self):
        path=user_mcp._location('claude')
        raw=b'{ "unrelated" : true }\r\n'
        path.write_bytes(raw)
        self.app.action('apply_devices',self.pick('claude','cursor',self.ids[0]))
        self.app.stop()
        devices.disconnect_profiles()
        self.assertEqual(path.read_bytes(),raw)
        self.assertFalse(user_mcp._location('cursor').exists())
        self.assertFalse(user_mcp.registered())
        self.assertFalse(devices._registry().exists())
