"""Private, user-owned workspace registrations. Project files never grant consent."""
from contextlib import contextmanager
import json
import os
from pathlib import Path
import re
import secrets
import stat
import sys

from . import core


def home():
    base = Path(os.environ.get('VCPN_HOME', Path.home() / '.vcpn-user-a13-dev13'))
    if not base.is_absolute() or base.resolve() != base:
        raise ValueError('Choose an absolute, non-linked private VCPN_HOME.')
    return base / 'projects'


def identity(root):
    return core.digest(os.path.normcase(str(root)))


def binding(root):
    current = root.stat()
    if not stat.S_ISDIR(current.st_mode) or core.is_linklike(root) or root.resolve() != root:
        raise ValueError('Project directory must be a local, non-linked directory.')
    return [current.st_dev, current.st_ino]


def private(path):
    if os.path.lexists(path) and (core.is_linklike(path) or not path.is_file() or path.stat().st_nlink != 1):
        raise ValueError('Unsafe workspace record.')
    return path


def load(path, fallback=None):
    if not private(path).exists():
        return fallback
    return core.read_json(path)


def save(path, data):
    core.write_json(private(path), data)
    if os.name != 'nt':
        path.chmod(0o600)


def open_store(root, *, create=False):
    folder = home() / identity(root)
    if folder.is_relative_to(root) or root.is_relative_to(home().parent):
        raise ValueError('Use a dedicated project and keep VCPN_HOME outside it.')
    if create:
        for d in (folder.parent.parent, folder.parent, folder):
            d.mkdir(exist_ok=True, mode=0o700)
            if d.resolve() != d or core.is_linklike(d):
                raise ValueError('Unsafe workspace directory.')
            if os.name != 'nt' and (d.stat().st_uid != os.getuid() or d.stat().st_mode & 0o077):
                raise ValueError('Use a private VCPN_HOME owned by you with permissions 0700.')
    if not folder.is_dir() or folder.resolve() != folder or core.is_linklike(folder):
        raise ValueError('Run vcpn setup in this project first.')
    return folder


@contextmanager
def exclusive(folder, *, agent_only=False):
    """One console or configuration writer per project. OS releases on exit."""
    with private(folder / ('agent.lock' if agent_only else 'service.lock')).open('a+b') as fh:
        if os.name == 'nt':
            import msvcrt
            if not fh.tell():
                fh.write(b'1')
                fh.flush()
            fh.seek(0)
            acquire = lambda: msvcrt.locking(fh.fileno(), msvcrt.LK_NBLCK, 1)
            release = lambda: msvcrt.locking(fh.fileno(), msvcrt.LK_UNLCK, 1)
        else:
            import fcntl
            acquire = lambda: fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
            release = lambda: fcntl.flock(fh, fcntl.LOCK_UN)
        try:
            acquire()
        except OSError as exc:
            raise ValueError('Workspace busy. Stop the running console first.') from exc
        try:
            yield
        finally:
            release()


def interpreter():
    return os.path.normcase(str(Path(sys.executable).absolute()))


def settings(root, folder, *, create=False):
    path = folder / 'settings.json'
    config = load(path)
    if config is None and create:
        config = dict(root=str(root), directory=binding(root), goal='', decisions='', framework='unittest',
                      mode='off', automatic=False, auto_rollback=False, strength='standard',
                      upstream='', inject=False, context_mode='auto', trusted_python=None, port=0, key=secrets.token_urlsafe(32))
        save(path, config)
    if (not config or Path(config['root']) != root or config['directory'] != binding(root)
            or folder != open_store(root)):
        raise ValueError('Workspace missing or directory replaced. Do not reuse its approvals.')
    if config['mode']=='local' and config.get('trusted_python') != interpreter():
        config.update(mode='off', automatic=False, auto_rollback=False, trusted_python=None)
    return config


def registered(name):
    if not isinstance(name,str) or not re.fullmatch('[a-f0-9]{64}', name):
        raise ValueError('Invalid workspace ID.')
    folder = home()/name
    if folder.resolve() != folder:
        raise ValueError('Unsafe workspace.')
    cfg = load(folder/'settings.json')
    if not cfg or not Path(cfg['root']).is_absolute() or identity(Path(cfg['root'])) != name:
        raise ValueError('Missing workspace.')
    root = Path(cfg['root'])
    return root, folder, settings(root, folder)


def capsule(root):
    """No capsule is valid for a watcher-only workspace. Never hide a corrupt one."""
    if not os.path.lexists(root/'.vcpn'):
        return dict(state='workspace', done=None, total=None, blocked=None, next=None)
    try:
        from .bridge import brief
        return dict(brief(root), state='current')
    except Exception:
        return dict(state='stale', done=None, total=None, blocked=None, next=None)


def memory(root, folder, cfg):
    """Read a shared record at request time. Never import existing private notes."""
    record=load(folder/'agent.json')
    if record and (record['project']!=identity(root) or record['directory']!=binding(root)):
        raise ValueError('Registration changed. Reopen the project.')
    linked=bool(record and record.get('shared'))
    result=dict(goal=cfg['goal'],decisions=cfg['decisions'],next_task='',
                shared_memory=linked, separate_notes=bool(record and not linked))
    if linked:
        result.update(goal=record['goal'],decisions='\n'.join(record['decisions']),next_task=record['next'])
    result['memory_version']=core.digest(core.canon([result,record.get('epoch') if record else None]))
    return result


def public_memory(cfg, cap, guard, strength):
    """No code, private assertions, test IDs, logs or arbitrary recent chat."""
    data = {}
    if cfg['goal']:
        data['goal'] = cfg['goal']
    if cap['state'] == 'current':
        if cap.get('objective'):
            data['objective'] = cap['objective']
        if cap.get('invariants'):
            data['constraints'] = cap['invariants']
    if strength in ('standard','strict'):
        if cfg.get('next_task'):
            data['next_task']=cfg['next_task']
        if cfg['decisions']:
            data['decisions'] = cfg['decisions']
        if cap.get('next'):
            step = cap['next']
            data['task'] = {k:step[k] for k in ('file','symbol','goal','prerequisites','decisions') if step.get(k)}
    if strength=='strict':
        if cap.get('next',{} ) and cap['next'].get('last_failure'):
            data['last_failure'] = cap['next']['last_failure']
        if guard.get('state') in ('failed','regression'):
            data['checks'] = {k:guard.get(k) for k in ('state','passed','total','lost')}
    return core.canon(data) if data else ''


def check_endpoint(value):
    result = re.fullmatch(r'http://(127\.0\.0\.1|localhost):([1-9][0-9]{0,4})/?', value or '', re.ASCII)
    if not result or int(result[2]) > 65535:
        raise ValueError('Use http://127.0.0.1:PORT without paths or credentials.')
    return 'http://127.0.0.1:' + result[2]


def detect_engines(extra=''):
    """Only known local ports and an operator-supplied origin. No prompts or weights."""
    import http.client
    from concurrent.futures import ThreadPoolExecutor
    origins = ['http://127.0.0.1:'+str(p) for p in (11434,11466,8080,1234)]
    if extra and check_endpoint(extra) not in origins:
        origins.append(check_endpoint(extra))

    def check(origin):
        port = int(origin.rsplit(':',1)[1])
        for route in ('/api/version','/v1/models','/health'):
            conn = http.client.HTTPConnection('127.0.0.1',port,timeout=0.45)
            try:
                conn.request('GET',route, headers={'Connection':'close'})
                res = conn.getresponse()
                if res.status!=200:
                    continue
                data = json.loads(res.read(131072))
                if not isinstance(data,dict):
                    continue
                if route=='/api/version' and isinstance(data.get('version'),str):
                    return dict(origin=origin,label='Ollama compatible')
                if route=='/v1/models' and isinstance(data.get('data'),list):
                    return dict(origin=origin,label='OpenAI compatible')
                if route=='/health' and data.get('status') in ('ok','ready','healthy'):
                    return dict(origin=origin,label='Health response')
            except (ValueError, OSError, http.client.HTTPException, RecursionError):
                pass
            finally:
                conn.close()
    with ThreadPoolExecutor(max_workers=len(origins)) as workers:
        return list(filter(None,workers.map(check, origins)))
