"""A private browser window with an independent, authenticated control channel."""
from http.client import HTTPConnection, HTTPException
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import secrets
import subprocess
import sys
import threading
import time
import webbrowser

from . import workspace as ws, core
from .board import _hash
from .progress import unique_keys


def _equal(a,b):
    return secrets.compare_digest(a.encode(), b.encode())


class Control(BaseHTTPRequestHandler):
    timeout = 5

    def log_message(self, *args):
        pass

    def _send(self, code, data=b'', kind='application/json'):
        if not isinstance(data,bytes):
            data = json.dumps(data).encode()
        self.send_response_only(code)
        for k,v in [('Content-Type',kind), ('Cache-Control','no-store'), ('Content-Length',str(len(data))),
                    ('Referrer-Policy','no-referrer'), ('X-Content-Type-Options','nosniff'),
                    ('Content-Security-Policy',self.server.policy), ('X-Frame-Options','DENY')]:
            self.send_header(k,v)
        self.end_headers()
        self.wfile.write(data)

    def _source(self):
        return (self.headers.get_all('Host') == [self.server.address] and
                self.headers.get('Sec-Fetch-Site','none') in ('same-origin','none') and
                self.headers.get_all('Origin',[]) in ([],[self.server.origin]))

    def do_GET(self):
        if not self._source() or not _equal(self.path,self.server.route):
            return self._send(403)
        self._send(200,self.server.page,'text/html; charset=utf-8')

    def do_POST(self):
        server = self.server
        headers = self.headers
        if (not self._source() or not _equal(self.path,server.route+'api')
                or headers.get_all('X-VCPN') != ['local']
                or headers.get('Transfer-Encoding') is not None
                or headers.get_content_type() != 'application/json'
                or len(headers.get_all('Content-Length',[])) != 1):
            return self._send(403)
        try:
            size = int(headers['Content-Length'])
            if not 0<size<=1024*1024:
                return self._send(413)
            data = json.loads(self.rfile.read(size).decode(),object_pairs_hook=unique_keys)
            if not isinstance(data,dict):
                raise TypeError
            action = data.pop('action')
            if action=='ping':
                return self._send(200,dict(id=server.service.folder.name))
            if action=='stop':
                self._send(200,{'ok':True})
                server.shutdown()
                return
            if action=='status':
                result = server.service.status()
            elif action in ('local_models','local_question'):
                # Never hold the status lock during model generation.
                from . import local_question
                if action=='local_models':
                    result = local_question.models(server.service, data['engine'])
                else:
                    result = local_question.ask(server.service, data['engine'], data['model'], data['prompt'])
            elif action=='guard':
                result = server.service.guard.status()
            elif action=='listen':
                return self._events()
            else:
                result = server.service.action(action,data)
        except (KeyError,TypeError,UnicodeError,RecursionError,json.JSONDecodeError):
            return self._send(400,{'error':'Invalid command.'})
        except ValueError as error:
            return self._send(409,{'error':str(error)})
        except Exception:
            return self._send(409,{'error':'Operation blocked. Check the project, permissions and capsule.'})
        self._send(200,result)

    def _events(self):
        # Browser uses fetch with a private same-origin header. No query token.
        self.send_response_only(200)
        self.send_header('Content-Type','text/event-stream')
        self.send_header('Cache-Control','no-store')
        self.send_header('Connection','close')
        self.end_headers()
        previous = None
        for count in range(100):
            if self.server.closing.wait(.25):
                break
            current = self.server.service.activity.read()['seq']
            if previous!=current or count%12==0:
                self.wfile.write(('data: '+str(current)+'\n\n').encode())
                self.wfile.flush()
                previous=current


class Server(ThreadingHTTPServer):
    allow_reuse_address = False
    daemon_threads = True

    def __init__(self,service):
        from ._console_page import PAGE, STYLE, SCRIPT
        self.service = service
        self.page = PAGE
        self.closing = threading.Event()
        self.policy = ("default-src 'none'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'; "
                       f"connect-src 'self'; style-src {_hash(STYLE)}; script-src {_hash(SCRIPT)}")
        self.route = '/'+secrets.token_urlsafe(32)+'/'
        super().__init__(('127.0.0.1',0), Control)
        self.address = '127.0.0.1:'+str(self.server_port)
        self.origin = 'http://'+self.address

    def handle_error(self, *args):
        pass

    def server_close(self):
        self.closing.set()
        super().server_close()


def signal(folder, action):
    """Control only a known instance in a private directory, never a recorded PID."""
    record = ws.load(folder/'session.json')
    if not record:
        return None
    port,route = record['port'],record['route']
    if type(port) is not int or not 1<=port<=65535 or not route.startswith('/'):
        raise ValueError('Invalid console session.')
    http = HTTPConnection('127.0.0.1',port,timeout=3)
    try:
        http.request('POST',route+'api',body=json.dumps({'action':action}),
                     headers={'X-VCPN':'local','Content-Type':'application/json'})
        resp = http.getresponse()
        if resp.status!=200:
            return None
        data = json.loads(resp.read(1024*1024))
        if action=='ping':
            if data.get('id')==folder.name:
                return 'http://127.0.0.1:'+str(port)+route
            return None
        return data
    except (OSError, ValueError, HTTPException):
        return None
    finally:
        http.close()


def open_window(url):
    """Use installed browsers in app mode. Never edit their settings or profile."""
    if sys.platform=='win32':
        for key in ('ProgramFiles(x86)','ProgramFiles'):
            if not os.environ.get(key):
                continue
            for path in ('Microsoft/Edge/Application/msedge.exe','Google/Chrome/Application/chrome.exe'):
                browser = Path(os.environ[key])/path
                if browser.is_file():
                    try:
                        subprocess.Popen([browser,'--app='+url],stdin=subprocess.DEVNULL,
                                         stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
                        return
                    except OSError:
                        pass
    webbrowser.open(url, new=1)


def show(url,no_open):
    print('VCPN · Private console URL. Keep this link private.',flush=True)
    print(url,flush=True)
    if not no_open:
        try:
            open_window(url)
        except (OSError,webbrowser.Error):
            print('Open the URL in a local browser.')


def host(service,no_open):
    session = service.folder/'session.json'
    with Server(service) as http:
        ws.save(session,dict(port=http.server_port,route=http.route))
        try:
            wizard = getattr(service, 'setup_page', False) and not no_open
            show(http.origin+http.route+('#setup' if wizard else ''),no_open)
            http.serve_forever(poll_interval=.2)
        except KeyboardInterrupt:
            pass
        finally:
            http.closing.set()
            ws.private(session).unlink(missing_ok=True)


def stop(folder):
    if signal(folder,'ping'):
        signal(folder,'stop')
        for _ in range(80):
            if not (folder/'session.json').exists():
                break
            time.sleep(.1)
    for _ in range(60):
        try:
            with ws.exclusive(folder):
                ws.private(folder/'session.json').unlink(missing_ok=True)
            return
        except ValueError:
            time.sleep(.1)
    raise ValueError('The console is still running. Close it before continuing.')
