"""Project-bound HTTP relay. No system proxy, forwarding of client credentials or redirects."""
from http.client import HTTPConnection, HTTPException
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import re
import secrets
import select
import socket
import threading
import time

from .relay_frames import Observer, decode, insert, latest_user


_GET = {'/v1/models', '/api/tags', '/api/ps', '/api/version'}
_GENERATE = {'/v1/chat/completions', '/v1/responses', '/api/chat', '/api/generate'}
_POST = _GENERATE | {'/api/show'}
_TYPES = {'application/json', 'application/x-ndjson', 'application/ndjson',
          'text/event-stream', 'text/plain'}
# Request envelope only. Never truncate a prompt, a generation or its history.
_MAX_BYTES = 64 * 1024 * 1024


def upstream_port(origin):
    """Only a literal IPv4 loopback origin. No DNS, URL rewriting or ambient routing."""
    match = re.fullmatch(r'http://127\.0\.0\.1:([1-9][0-9]{0,4})/?', origin or '')
    if not match or int(match[1]) > 65535:
        raise ValueError('Expected http://127.0.0.1:PORT')
    return int(match[1])


class Relay:
    def __init__(self, port, key, settings, context, emit, *, relevant=None):
        if type(port) is not int or not 0 <= port <= 65535:
            raise ValueError('Invalid relay port')
        if not isinstance(key, str) or not re.fullmatch(r'[A-Za-z0-9._~+/=-]+', key):
            raise ValueError('Set a project access key')
        self.port = port
        self.key = key.encode('ascii')
        self.settings, self.context, self.emit = settings, context, emit
        self._server = None
        self.relevant = relevant

    def notify(self, kind, **fields):
        try:
            self.emit(kind, **fields)
        except Exception:
            # A progress consumer must not break transport or leak request data.
            pass

    def start(self):
        if self._server is None:
            server = _Server(('127.0.0.1', self.port), _Handler)
            self.port = server.server_port
            server.relay = self
            server.stopping = threading.Event()
            self._thread = threading.Thread(target=server.serve_forever, args=(0.1,), daemon=True)
            self._thread.start()
            self._server = server
        return self

    def stop(self):
        server = self._server
        if server is not None:
            server.stopping.set()
            server.shutdown()
            server.server_close()
            self._thread.join()
            self._server = None


class _Server(ThreadingHTTPServer):
    allow_reuse_address = False

    def handle_error(self, request, client_address):
        # Do not log raw exception strings or client headers.
        pass


def _cancel_on_disconnect(stop, finished, client, upstream):
    """Propagate cancellation even when a generator has not sent its first byte."""
    try:
        while not finished.wait(0.15) and not stop.is_set():
            readable, _, _ = select.select([client], [], [], 0)
            if readable and not client.recv(1, socket.MSG_PEEK):
                break
        else:
            if finished.is_set():
                return
    except (ValueError, OSError):
        pass
    try:
        upstream.shutdown(socket.SHUT_RDWR)
    except OSError:
        pass


class _Handler(BaseHTTPRequestHandler):
    timeout = 15  # Idle local client headers/body only. Generation has no wall-time cap.
    protocol_version = 'HTTP/1.1'

    def log_message(self, *args):
        pass

    def send_error(self, code, *args, **kwargs):
        self.close_connection = True
        self.send_response_only(code)
        self.send_header('Content-Length', '0')
        self.send_header('Connection', 'close')
        self.end_headers()

    def _authorized(self):
        auth = self.headers.get_all('Authorization', [])
        api = self.headers.get_all('X-API-Key', [])
        if len(auth) + len(api) != 1:
            return False
        if auth:
            scheme, _, value = auth[0].partition(' ')
            if scheme.lower() != 'bearer':
                return False
        else:
            value = api[0]
        return secrets.compare_digest(value.encode('latin1'), self.server.relay.key)

    def _body(self):
        sizes = self.headers.get_all('Content-Length', [])
        codings = self.headers.get_all('Transfer-Encoding', [])
        if self.headers.get('Content-Encoding', 'identity').lower() != 'identity':
            raise ValueError
        if self.command == 'GET':
            if codings or sizes not in ([], ['0']):
                raise ValueError
            return None
        if self.headers.get_content_type() != 'application/json':
            raise ValueError
        if len(sizes) + len(codings) != 1:
            raise ValueError
        if sizes:
            if not re.fullmatch('[0-9]{1,16}', sizes[0]):
                raise ValueError
            length = int(sizes[0])
            if length > _MAX_BYTES:
                raise OverflowError
            body = self.rfile.read(length)
            if len(body) != length:
                raise ValueError
            return body
        if codings[0].lower() != 'chunked':
            raise ValueError
        body = bytearray()
        while True:
            header = self.rfile.readline(20)
            if not re.fullmatch(b'[a-fA-F0-9]{1,16}\r\n', header):
                raise ValueError
            size = int(header, 16)
            if len(body) + size > _MAX_BYTES:
                raise OverflowError
            chunk = self.rfile.read(size)
            if len(chunk) != size or self.rfile.read(2) != b'\r\n':
                raise ValueError
            if not chunk:
                return bytes(body)
            body.extend(chunk)

    def _dispatch(self):
        server = self.server
        relay = server.relay
        self.close_connection = True
        host = self.headers.get_all('Host', [])
        if (len(host) != 1 or host[0] not in (f'127.0.0.1:{relay.port}', f'localhost:{relay.port}')
                or self.headers.get_all('Origin', []) not in ([], ['http://' + host[0]])
                or self.headers.get('Sec-Fetch-Site', 'none') not in ('none', 'same-origin')
                or 'X-VCPN-Relay' in self.headers):
            return self.send_error(403)
        if not self._authorized():
            return self.send_error(401)
        if (self.path not in (_GET if self.command == 'GET' else _POST)
                or self.requestline.split()[1] != self.path):
            return self.send_error(404)
        try:
            body = self._body()
            if body is not None:
                text, packet = decode(body)
        except OverflowError:
            return self.send_error(413)
        except (ValueError, RecursionError, TypeError):
            return self.send_error(400)
        try:
            options = dict(relay.settings())
            port = upstream_port(options.get('upstream'))
            if port == relay.port or server.stopping.is_set():
                return self.send_error(503)
        except Exception:
            return self.send_error(503)
        request_id = None
        if self.path in _GENERATE:
            request_id = secrets.token_hex(8)
            injected = None
            skip = None
            mode = options.get('context_mode','on' if options.get('inject') is True else 'off')
            try:
                if mode=='auto' and not (relay.relevant and relay.relevant(latest_user(packet,self.path))):
                    skip = 'unrelated'
                elif mode in ('auto','on'):
                    note = relay.context(options['strength'])
                    injected, skip = insert(text, packet, self.path, note)
            except Exception:
                skip = 'context_unavailable'
            if injected is not None and len(injected) > _MAX_BYTES:
                injected, skip = None, 'request_capacity'
            relay.notify('relay_request', request_id=request_id, route=self.path,
                         injected=injected is not None)
            if injected is not None:
                body = injected
            if skip:
                relay.notify('relay_skip', request_id=request_id, reason=skip)
        self._forward(port, body, request_id)

    do_GET = _dispatch
    do_POST = _dispatch

    def _forward(self, port, body, request_id):
        relay = self.server.relay
        client = HTTPConnection('127.0.0.1', port, timeout=5)
        started = time.monotonic()
        finished = threading.Event()
        sent = False
        observer = None
        status, outcome = 502, 'unavailable'
        try:
            # Context assembly may outlive the operator's upstream selection.
            try:
                latest = self.server.relay.settings()
                confirmed = upstream_port(latest.get('upstream')) == port
            except Exception:
                confirmed = False
            if not confirmed or self.server.stopping.is_set():
                status = 503
                return self.send_error(status)
            client.connect()
            client.sock.settimeout(None)
            threading.Thread(target=_cancel_on_disconnect, daemon=True,
                             args=(self.server.stopping, finished, self.connection, client.sock)).start()
            headers = {'Accept-Encoding': 'identity', 'X-VCPN-Relay': '1'}
            # Never forward the caller's key. A protected engine can have a
            # separate operator-provided credential for this session only.
            if latest.get('upstream_credential'):
                headers['Authorization'] = 'Bearer ' + latest['upstream_credential']
            if body is not None:
                headers['Content-Type'] = 'application/json'
            client.request(self.command, self.path, body, headers)
            with client.getresponse() as response:
                if not 200 <= response.status <= 599 or 300 <= response.status < 400:
                    return self.send_error(502)
                mime = response.headers.get_content_type()
                if mime not in _TYPES or response.getheader('Content-Encoding', 'identity') != 'identity':
                    return self.send_error(502)
                status = response.status
                if request_id and status < 300:
                    observer = Observer(mime, lambda **kw: relay.notify(
                        'relay_usage', request_id=request_id, **kw))
                sent = True
                self.send_response_only(status)
                self.send_header('Content-Type', mime + '; charset=utf-8')
                self.send_header('Cache-Control', 'no-store')
                self.send_header('X-Content-Type-Options', 'nosniff')
                self.send_header('Connection', 'close')
                chunked = self.request_version == 'HTTP/1.1' and status not in (204, 205)
                if chunked:
                    self.send_header('Transfer-Encoding', 'chunked')
                self.end_headers()
                while block := response.read1(65536):
                    if chunked:
                        self.wfile.write(b'%X\r\n' % len(block) + block + b'\r\n')
                    else:
                        self.wfile.write(block)
                    if observer:
                        observer.feed(block)
                if response.length:
                    raise HTTPException('Incomplete body')
                if observer:
                    observer.finish()
                if chunked:
                    self.wfile.write(b'0\r\n\r\n')
                if status >= 400 or observer and observer.error:
                    outcome = 'upstream'
                elif observer and not observer.complete:
                    outcome = 'interrupted'
                else:
                    outcome = 'done'
        except (OSError, HTTPException):
            if sent:
                outcome = 'interrupted'
            else:
                self.send_error(502)
        finally:
            finished.set()
            client.close()
            if request_id:
                counts = observer.counts if observer else dict(input_tokens=None, output_tokens=None, code_blocks=0)
                relay.notify('relay_response', request_id=request_id, status=status, outcome=outcome,
                             seconds=round(time.monotonic() - started, 4), **counts)
