"""Inspect local metadata only. Never enumerate the network or load a model."""
from concurrent.futures import ThreadPoolExecutor
from http.client import HTTPConnection, HTTPException
import json
import os
from pathlib import Path
import shutil
import socket
import sys

from . import core, workspace as ws


def listener(port):
    """Bind approvals to a listening process (Windows) or socket (Linux)."""
    if os.name == 'nt':
        import ctypes as c
        size = c.c_uint32()
        table = c.windll.iphlpapi.GetExtendedTcpTable
        for _ in range(3):
            buf = c.create_string_buffer(size.value) if size.value else None
            result = table(buf, c.byref(size), False, socket.AF_INET, 3, 0)
            if result == 122:  # ERROR_INSUFFICIENT_BUFFER
                continue
            if result or not buf:
                break
            import struct
            count, = struct.unpack_from('<I', buf)
            owners = {pid for _, addr, local, _, _, pid in
                      struct.iter_unpack('<6I', buf.raw[4:4 + 24 * count])
                      if socket.ntohs(local & 65535) == port and addr in (0, 0x0100007f)}
            return str(next(iter(owners))) if len(owners) == 1 else ''
        return ''
    if sys.platform.startswith('linux') and Path('/proc/net/tcp').is_file():
        try:
            rows = [line.split() for line in Path('/proc/net/tcp').read_text().splitlines()[1:]]
            found = {r[9] for r in rows if len(r) > 9 and r[3] == '0A'
                     and r[1] in (f'0100007F:{port:04X}', f'00000000:{port:04X}')}
            if len(found) == 1:
                return next(iter(found))
        except OSError:
            pass
        return ''
    return 'session'  # Other platforms require explicit confirmation per session.


def probe(origin, credential='', timeout=0.6):
    port = int(ws.check_endpoint(origin).rsplit(':', 1)[1])
    owner = listener(port)
    if not owner:
        return '', ''
    protected = False
    for route in ('/api/version', '/v1/models', '/health'):
        conn = HTTPConnection('127.0.0.1', port, timeout=timeout)
        try:
            headers = {'Accept': 'application/json', 'Connection': 'close'}
            if credential:
                headers['Authorization'] = 'Bearer ' + credential
            conn.request('GET', route, headers=headers)
            response = conn.getresponse()
            if response.status in (401, 403):
                protected = True
                continue
            if response.status != 200:
                continue
            info = json.loads(response.read(524288))
            if not isinstance(info, dict):
                continue
            if route == '/api/version' and isinstance(info.get('version'),str):
                return 'ollama', owner
            if route == '/v1/models' and isinstance(info.get('data'),list):
                return 'openai', owner
            if route == '/health' and not protected and info.get('service') == 'basalt' and info.get('status') == 'ok':
                return 'openai', owner
        except (ValueError, OSError, HTTPException, RecursionError):
            pass
        finally:
            conn.close()
    return ('protected' if protected else ''), owner


def find(saved, extra, sessions, profiles):
    origins = {}
    def add(raw, label='', installed=False, auth=False):
        try:
            origin = ws.check_endpoint(raw)
        except (ValueError, TypeError):
            return
        if origin not in origins or installed:
            origins[origin] = (label,installed,auth)

    local = Path(os.environ.get('LOCALAPPDATA',str(Path.home())))
    ollama = bool(shutil.which('ollama') or (local/'Programs/Ollama/ollama.exe').is_file())
    add('http://127.0.0.1:11434', 'Ollama', ollama)
    host = os.getenv('OLLAMA_HOST', '')
    if host:
        add(host if '://' in host else 'http://'+host, 'Ollama', ollama)
    for port in (11466,11467,8080,1234):
        add('http://127.0.0.1:'+str(port))
    for profile in profiles:
        add(profile['origin'], profile['label'], True, profile.get('auth_required',False))
    if extra:
        add(extra)
    for row in saved.values():
        add(row['origin'],row['label'])
    for row in sessions.values():
        add(row['origin'],row['label'])

    def inspect(origin):
        label, installed, auth = origins[origin]
        method, owner = probe(origin)
        port = origin.rsplit(':',1)[1]
        name = 'engine-'+port
        old = saved.get(name)
        current = sessions.get(name)
        if not (installed or method or old or current):
            return None
        if method == 'ollama':
            label = 'Ollama' if label == 'Ollama' else 'Ollama compatible'
        elif method == 'openai' and (not label or label=='Ollama'):
            label = 'OpenAI compatible'
            if port in ('11466','11467'):
                conn = HTTPConnection('127.0.0.1',int(port),timeout=.6)
                try:
                    conn.request('GET','/health')
                    response=conn.getresponse()
                    if response.status==200 and json.loads(response.read(16384)).get('service')=='basalt':
                        label='Basalt'
                except (ValueError, OSError, HTTPException, AttributeError, RecursionError):
                    pass
                finally:
                    conn.close()
        label = label or 'Local API'
        if method == 'protected' and not installed and not old:
            return None
        auth = auth or method == 'protected'
        status,reason = 'available', 'Local API responded. Confirm ownership before use.'
        if not method:
            status,reason = ('conflict','Unexpected service on the configured port.') if owner else (
                'unavailable','Installed or saved. Start the local API and refresh.')
        elif method == 'protected' and not installed:
            status,reason = 'unavailable','Unknown protected API.'
        elif auth:
            reason='Protected engine. Enter its key for this session only.'
        if old and method and (old['label'] != label or old['method'] != method):
            status,reason = 'conflict','Service identity changed. Remove the saved link first.'
        if current:
            if method and current['owner']==owner and current['method']==method and current['label']==label:
                status,reason='registered','Connected to this project.'
            else:
                status,reason='conflict','Listener changed. Disconnect and confirm again.'
        active = current and status=='registered'
        return dict(id=name,kind='engine',label=label,origin=origin,detected=bool(installed or method),
                    registered=bool(current or old),status=status,reason=reason,auth_required=auth,
                    endpoint=current['endpoint'] if active else '',
                    fingerprint=core.digest(core.canon([name,label,origin,method,owner,auth,status,old])),
                    _owner=owner,_method=method)
    with ThreadPoolExecutor(max_workers=6) as pool:
        return [item for item in pool.map(inspect,origins) if item]
