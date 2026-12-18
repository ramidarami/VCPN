import json, threading, unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from vcpn.models import LocalModel
from vcpn.core import VCPNError

class Handler(BaseHTTPRequestHandler):
    def log_message(self,*args): pass
    def do_POST(self):
        self.server.received=(self.path,json.loads(self.rfile.read(int(self.headers['Content-Length']))))
        if self.path=='/redirect/api/chat':
            self.send_response(302); self.send_header('Location','https://example.invalid'); self.end_headers(); return
        if self.path=='/api/chat': data={'message':{'content':'{}'},'prompt_eval_count':13,'eval_count':2}
        else: data={'choices':[{'message':{'content':'{}'}}],'usage':{'prompt_tokens':13,'completion_tokens':2}}
        body=json.dumps(data).encode(); self.send_response(200); self.send_header('Content-Length',str(len(body))); self.end_headers(); self.wfile.write(body)
class TransportTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server=ThreadingHTTPServer(('127.0.0.1',0),Handler); cls.thread=threading.Thread(target=cls.server.serve_forever,daemon=True);cls.thread.start();cls.url=f'http://127.0.0.1:{cls.server.server_port}'
    @classmethod
    def tearDownClass(cls):cls.server.shutdown();cls.server.server_close();cls.thread.join()
    def test_ollama_contract(self):
        m=LocalModel('ollama',self.url,'fake'); self.assertEqual(m.complete('test',{},1),('{}',(13,2)));path,payload=self.server.received;self.assertEqual(path,'/api/chat');self.assertFalse(payload['stream']);self.assertEqual(payload['format'],'json')
    def test_compatible_contract(self):
        m=LocalModel('compatible',self.url,'fake');self.assertEqual(m.complete('test',{},1),('{}',(13,2)));self.assertEqual(self.server.received[0],'/v1/chat/completions')
    def test_redirect_denied(self):
        m=LocalModel('ollama',self.url+'/redirect','fake');self.assertRaises(VCPNError,m.complete,'test',{},1)
