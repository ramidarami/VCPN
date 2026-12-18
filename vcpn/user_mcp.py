"""Reversible user-level MCP links. A host registration is never project trust."""
from __future__ import annotations

import base64
import json
import os
from pathlib import Path
import shutil
import sys
import time

from . import connections_config as formats, core, workspace as ws
from .connections import (Connections, _TOOLS, _UNSAFE, _directory, _present, _read,
                          _regular, _replace, _writer)
from .managed import Managed
from .progress import TOOL, serve_session


def _local_directory(path):
    if (not path.is_absolute() or path.anchor.startswith(('\\\\', '//')) or '..' in path.parts
            or ':' in str(path)[len(path.anchor):]):
        raise ValueError('Local user profile required')
    for parent in (*reversed(path.parents), path):
        if _present(parent) and core.is_linklike(parent):
            raise ValueError('Linked profile')
    _directory(path)


def _store(create=False):
    root = ws.home().parent
    store = root / 'universal'
    for path in (root, store):
        _directory(path)
        if create:
            path.mkdir(mode=0o700, exist_ok=True)
            _directory(path)
        if _present(path) and os.name != 'nt':
            info = path.stat()
            if info.st_uid != os.getuid() or info.st_mode & 0o077:
                raise ValueError('Use private storage with mode 0700.')
    return store


def _receipt(client):
    if client not in _TOOLS:
        raise ValueError('Unknown MCP client.')
    return _store() / f'user-mcp-{client}.json'


def _location(client):
    home = Path.home()
    _local_directory(home)
    if client == 'codex':
        default = home / _TOOLS[client][1]
        path = Path(os.environ.get('CODEX_HOME', default.parent)) / default.name
    elif client == 'claude':
        if os.environ.get('CLAUDE_CONFIG_DIR'):
            raise ValueError('Custom Claude profile')
        path = home / '.claude.json'
    elif client == 'opencode':
        if any(os.environ.get(k) for k in ('OPENCODE_CONFIG', 'OPENCODE_CONFIG_DIR', 'OPENCODE_CONFIG_CONTENT')):
            raise ValueError('Custom OpenCode profile')
        base = Path(os.environ.get('XDG_CONFIG_HOME', home / '.config')) / 'opencode'
        _local_directory(base)
        options = [base / 'opencode.json', base / 'opencode.jsonc']
        found = [p for p in options if _regular(p)]
        if len(found) > 1:
            raise ValueError('Ambiguous OpenCode profile')
        path = found[0] if found else options[0]
    elif client == 'cursor':
        if os.environ.get('CURSOR_CONFIG_DIR'):
            raise ValueError('Custom Cursor profile')
        path = home / _TOOLS[client][1]
    else:
        raise ValueError('Unknown MCP client.')
    _local_directory(path.parent)
    return path


def _entry(client):
    exe = str(Path(sys.executable).absolute())
    args = ['-I', '-B', '-m', 'vcpn', 'user-mcp', '--client', client]
    if client == 'opencode':
        return dict(type='local', command=[exe, *args])
    if client == 'codex':
        return dict(command=exe, args=args)
    return dict(type='stdio', command=exe, args=args)


def _edit(client, before, entry, *, remove=False):
    if client != 'codex':
        return formats.edit(b'{}\n' if before is None else before, client, entry, remove=remove)
    # Project adapters use a PATH launcher. A user link must pin this interpreter.
    raw = before or b''
    text = raw.decode('utf-8-sig')
    block = ('[mcp_servers.vcpn]\ncommand = ' + json.dumps(entry['command'], ensure_ascii=False)
             + '\nargs = ' + json.dumps(entry['args']) + '\n')
    if not text.strip() and not remove:
        return raw + block.encode()
    if formats.tomllib is None:
        raise ValueError('Reading existing TOML requires Python 3.11+ or tomli.')
    data = formats.tomllib.loads(text)
    group = data.setdefault('mcp_servers', {})
    if type(group) is not dict:
        raise ValueError('Unexpected MCP server configuration')
    if remove:
        if group.get('vcpn') != entry or text.count(block) != 1:
            raise ValueError('Changed MCP entry')
        del group['vcpn']
        result = text.replace(block, '', 1)
    else:
        if any(k.casefold() == 'vcpn' for k in group):
            raise ValueError('Existing MCP entry')
        group['vcpn'] = entry
        result = text + ('' if text.endswith('\n') else '\n') + block
    parsed = formats.tomllib.loads(result)
    parsed.setdefault('mcp_servers', {})
    if parsed != data:
        raise ValueError('Unexpected configuration change')
    return (b'\xef\xbb\xbf' if raw.startswith(b'\xef\xbb\xbf') else b'') + result.encode()


def _load(client, path):
    raw = _read(_receipt(client))
    if raw is None:
        return None
    item = json.loads(raw)
    if type(item) is not dict:
        raise ValueError('Invalid backup')
    checksum = item.pop('checksum')
    if (checksum != core.digest(core.canon(item)) or item['client'] != client
            or item['path'] != str(path) or type(item['created']) is not int
            or not 0 <= item['created'] <= 2 or item['entry'] != _entry(client)):
        raise ValueError('Invalid backup or different environment')
    if item['before'] is not None:
        item['before'] = base64.b64decode(item['before'], validate=True)
    return item


def _seen(client):
    return _store() / f'user-seen-{client}.json'


def _scope(rows, root, project_clients):
    """A user registration can be masked by this folder's own host settings."""
    workspace = ws.identity(root if root is not None else Path.cwd())
    overrides = {row['id'] for row in project_clients
                 if row['registered'] or row['status'] in ('conflict', 'changed')}
    for row in rows:
        client = row['id']
        row['seen'] = None
        row['project_override'] = client in overrides
        if row['project_override']:
            row['reason'] = 'A project registration already exists or conflicts here.'
            if not row.get('registered', True):
                row['status'] = 'conflict'
        elif row.get('registered', True):
            # Legacy records without a workspace cannot prove activity here.
            try:
                records = ws.load(_seen(client), {})
            except _UNSAFE:
                continue
            seen = records.get(workspace) if type(records) is dict else None
            if (type(seen) is dict and seen.get('stage') in ('initialized', 'requested')
                    and type(seen.get('at')) is int):
                row['seen'] = dict(stage=seen['stage'], at=seen['at'])
    return rows


def _row(client):
    row = dict(id=client, label=_TOOLS[client][0], detected=bool(shutil.which(client)),
               registered=False, status='unavailable', reason='', fingerprint='', seen=None)
    try:
        path = _location(client)
        saved = _load(client, path)
        current = _read(path)
        profile = Path.home() / '.claude' if client == 'claude' else path.parent
        if not row['detected'] and (profile.is_dir() or current is not None):
            row['profile_only'] = True
            row['reason'] = 'Profile found. Executable not confirmed. Only settings can be verified.'
        row['detected'] |= current is not None or profile.is_dir() or saved is not None
        if not row['detected']:
            row['reason'] = 'No client or user profile detected.'
            return row
        if saved:
            if current is None:
                raise ValueError('Missing configuration')
            if core.digest(current) != saved['after']:
                _edit(client, current, saved['entry'], remove=True)
            row.update(registered=True, status='registered')
        else:
            _edit(client, current, _entry(client))
            row['status'] = 'available'
        row['fingerprint'] = _fingerprint(client, path, current)
    except _UNSAFE:
        row.update(status='conflict', reason='Existing link, changed file or unsupported profile. Check settings.')
    return row


def _fingerprint(client, path, data):
    old = core.digest(data) if data is not None else None
    return core.digest(core.canon([client, str(path), old, _entry(client)]))


def scan(root=None, project_clients=()):
    """Inspect without creating profiles, exporting their contents or running clients."""
    return _scope([_row(client) for client in _TOOLS], root, project_clients)


def registered():
    """Conflicted receipts must remain visible to uninstall."""
    return [client for client in _TOOLS if _present(_receipt(client))]


def contacts(root=None, project_clients=()):
    """Only summarize our own receipts. Never reread host profiles on each HUD tick."""
    rows = [dict(id=k, label=_TOOLS[k][0]) for k in registered()]
    return _scope(rows, root, project_clients)


def connect(client, fingerprint):
    """Only called after explicit selection. Refuse any drift after inspection."""
    receipt = _receipt(client)
    try:
        with _writer(_store(True)):
            row = _row(client)
            if row['status'] != 'available' or row['fingerprint'] != fingerprint:
                raise ValueError
            path = _location(client)
            before = _read(path)
            if _fingerprint(client, path, before) != fingerprint:
                raise ValueError
            entry = _entry(client)
            after = _edit(client, before, entry)
            created = 0
            parent = path.parent
            while not parent.exists():
                created += 1
                parent = parent.parent
            if created > 2:
                raise ValueError
            item = dict(client=client, path=str(path), entry=entry, created=created,
                        before=None if before is None else base64.b64encode(before).decode(),
                        after=core.digest(after))
            item['checksum'] = core.digest(core.canon(item))
            _replace(receipt, None, core.canon(item).encode())
            for n in reversed(range(created)):
                path.parents[n].mkdir(mode=0o700)
            if _location(client) != path:
                raise ValueError
            _replace(path, before, after)
            return True
    except _UNSAFE:
        raise ValueError('MCP profile changed or conflicts with this registration. Rescan before retrying.') from None


def disconnect(client):
    """Restore byte-for-byte when untouched, otherwise remove only the exact owned entry."""
    receipt = _receipt(client)
    if not _present(receipt):
        return False
    try:
        with _writer(_store()):
            path = _location(client)
            item = _load(client, path)
            current = _read(path)
            if current != item['before']:
                if current is None:
                    raise ValueError
                if core.digest(current) == item['after']:
                    replacement = item['before']
                else:
                    replacement = _edit(client, current, item['entry'], remove=True)
                _replace(path, current, replacement)
            for n in range(item['created']):
                try:
                    path.parents[n].rmdir()
                except OSError:
                    break
            ws.private(_seen(client)).unlink(missing_ok=True)
            receipt.unlink()
            return True
    except _UNSAFE:
        raise ValueError('User MCP restoration blocked. Keep the backup and inspect the changed profile.') from None


class UserSession(Managed):
    """Expose counts only for an explicitly enrolled, unchanged working directory."""
    def __init__(self, client):
        self.root = Path.cwd()
        self.client = client
        self.folder = ws.home() / ws.identity(self.root)
        self.sharing = False
        self.state = 'initial'
        self.tools = []
        try:
            self._validate()
            self.tools = [TOOL]
        except _UNSAFE:
            pass

    def _validate(self):
        if not self.tools and self.state != 'initial':
            raise ValueError
        cfg = ws.settings(self.root, self.folder)
        if cfg.get('disconnected') or not _row(self.client)['registered']:
            raise ValueError
        # A project-owned or ambiguous entry has precedence. Never serve it twice.
        Connections(self.root, self.folder)._prepare(self.client, False)
        return cfg

    def _seen(self, stage):
        with _writer(_store()):
            if not _present(_receipt(self.client)):
                raise ValueError('User registration removed.')
            path = _seen(self.client)
            records = ws.load(path, {})
            if type(records) is not dict or 'stage' in records:
                records = {}
            records[self.folder.name] = dict(at=int(time.time()), stage=stage)
            ws.save(path, records)


def run(client):
    if client not in _TOOLS:
        raise ValueError('Unsupported MCP client.')
    serve_session(UserSession(client))
