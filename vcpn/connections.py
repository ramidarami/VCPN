"""Project-scoped MCP adapters. No host processes or profile-wide settings are edited."""
from __future__ import annotations

import base64
from contextlib import contextmanager
import json
import os
from pathlib import Path
import re
import shutil
import stat

from . import core
from .connections_config import edit


_TOOLS = {
    'codex': ('Codex', '.codex/config.toml'),
    'claude': ('Claude Code', '.mcp.json'),
    'opencode': ('OpenCode', '.opencode/opencode.json'),
    'cursor': ('Cursor', '.cursor/mcp.json'),
}
_OC = ('.opencode/opencode.json', '.opencode/opencode.jsonc')
_BARE = ('opencode.json', 'opencode.jsonc')


def _entry(tool, workspace, share):
    args = ['--workspace', workspace, 'mcp', '--client', tool]
    if share:
        args.append('--share-task')
    if tool == 'opencode':
        return dict(type='local', command=['vcpn', *args])
    result = dict(command='vcpn', args=args)
    if tool != 'codex':
        result['type'] = 'stdio'
    return result


def _present(p):
    try:
        p.lstat()
        return True
    except FileNotFoundError:
        return False


def _regular(p):
    if _present(p):
        info = p.lstat()
        if core.is_linklike(p) or not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
            raise ValueError('Linked or special file')
        return True
    return False


def _directory(p):
    if p.resolve() != p or (_present(p) and (core.is_linklike(p) or not p.is_dir())):
        raise ValueError('Unsafe directory')


def _read(path):
    _directory(path.parent)
    return path.read_bytes() if _regular(path) else None


def _root_key(root):
    _directory(root)
    identity = root.stat()
    if not stat.S_ISDIR(identity.st_mode):
        raise ValueError('Missing project directory')
    return core.digest(core.canon([os.path.normcase(str(root)), identity.st_dev, identity.st_ino]))


@contextmanager
def _writer(store):
    _directory(store)
    store.mkdir(mode=0o700, parents=True, exist_ok=True)
    path = store / 'mcp.lock'
    _regular(path)
    with path.open('a+b') as stream:
        if os.name == 'nt':
            import msvcrt
            stream.seek(0)
            msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(stream.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        # Closing the handle also releases the lock after process interruption.
        yield


def _replace(path, expected, value):
    if _read(path) != expected:
        raise ValueError('The file changed during setup')
    if value is None:
        path.unlink()
    else:
        core.atomic_write(path, value)
    if _read(path) != value:
        raise ValueError('Configuration write could not be verified')


_UNSAFE = (OSError, ValueError, RuntimeError, KeyError, TypeError, IndexError, OverflowError)


class Connections:
    """Only call connect and disconnect after explicit consent from the operator."""

    def __init__(self, root: Path, store: Path):
        self.root = Path(root).absolute()
        self.store = Path(store).absolute()
        self.workspace = self.store.name
        if not re.fullmatch(r'[a-zA-Z0-9][a-zA-Z0-9_-]{0,127}', self.workspace):
            raise ValueError('Invalid workspace ID')
        if self.store == self.root or self.root in self.store.parents:
            raise ValueError('Keep the workspace store outside the project')

    def _receipt(self, tool):
        if tool not in _TOOLS:
            raise ValueError('Unsupported client')
        return self.store / f'mcp-{tool}.json'

    def _load(self, tool):
        raw = _read(self._receipt(tool))
        if raw is None:
            return None
        item = json.loads(raw)
        if type(item) is not dict:
            raise ValueError('MCP backup is inconsistent')
        checksum = item.pop('checksum')
        if (checksum != core.digest(core.canon(item)) or item['tool'] != tool
                or item['workspace'] != self.workspace
                or item['root'] != _root_key(self.root)
                or item['path'] not in (_OC if tool == 'opencode' else (_TOOLS[tool][1],))
                or type(item['share_task']) is not bool or type(item['mkdir']) is not bool):
            raise ValueError('MCP backup is inconsistent')
        if item['before'] is not None:
            item['before'] = base64.b64decode(item['before'], validate=True)
        return item

    def _path(self, tool):
        if tool != 'opencode':
            return _TOOLS[tool][1]
        _directory(self.root / '.opencode')
        present = [p for p in _OC if _regular(self.root / p)]
        if len(present) > 1:
            raise ValueError('Multiple local configurations')
        return present[0] if present else _OC[0]

    def _prepare(self, tool, share_task):
        _directory(self.root)
        if not self.root.is_dir():
            raise ValueError('Missing project root')
        name = self._path(tool)
        entry = _entry(tool, self.workspace, share_task)
        if tool == 'opencode':
            # Direct files load first. Do not silently mask a competing server.
            for candidate in _BARE:
                raw = _read(self.root / candidate)
                if raw is not None:
                    edit(raw, tool, entry)
        path = self.root / name
        before = _read(path)
        empty = b'' if tool == 'codex' else b'{}\n'
        after = edit(before if before is not None else empty, tool, entry)
        return name, before, after

    def registered(self):
        """Include conflicted registrations so uninstall cannot skip an unresolved backup."""
        try:
            _directory(self.store)
            return [tool for tool in _TOOLS if _present(self._receipt(tool))]
        except _UNSAFE:
            raise ValueError('Cannot read the project connection index.') from None

    def scan(self):
        """Status is file registration only. Live contact must be observed separately."""
        rows = []
        for tool, (label, path) in _TOOLS.items():
            on_path = bool(shutil.which(tool))
            detected = on_path
            registered = share = saved = False
            try:
                _directory(self.root)
                _directory(self.store)
                saved = _present(self._receipt(tool))
                item = self._load(tool)
                path = self._path(tool)
                _directory((self.root / path).parent)
                detected |= _present(self.root / path)
                if tool == 'opencode':
                    detected |= any(_present(self.root / f) for f in _BARE)
                if item:
                    share = item['share_task']
                    current = _read(self.root / path)
                    if item['path'] != path or current is None:
                        raise ValueError('Missing configuration')
                    if core.digest(current) != item['after']:
                        edit(current, tool, _entry(tool, self.workspace, share), remove=True)
                    registered = True
                    status = 'registered'
                else:
                    self._prepare(tool, False)
                    status = 'available'
            except _UNSAFE:
                status = 'changed' if saved else 'conflict'
            rows.append(dict(id=tool, label=label, path=path, detected=detected, on_path=on_path, registered=registered,
                             status=status, share_task=share))
        return rows

    def connect(self, tool: str, share_task: bool = False):
        if type(share_task) is not bool:
            raise ValueError('Explicit true or false required.')
        receipt = self._receipt(tool)
        try:
            with _writer(self.store):
                if _present(receipt):
                    row = next(row for row in self.scan() if row['id'] == tool)
                    if row['registered'] and row['share_task'] == share_task:
                        return False
                    raise ValueError('Disconnect before replacing the existing registration')
                root_key = _root_key(self.root)
                name, before, after = self._prepare(tool, share_task)
                path = self.root / name
                item = dict(tool=tool, workspace=self.workspace, path=name, share_task=share_task,
                            root=root_key, mkdir=not path.parent.exists(),
                            before=base64.b64encode(before).decode() if before is not None else None,
                            after=core.digest(after))
                item['checksum'] = core.digest(core.canon(item))
                # Persist the original first. If interrupted, disconnect is safe on either side.
                _replace(receipt, None, core.canon(item).encode())
                if _root_key(self.root) != root_key:
                    raise ValueError('Project replaced during setup')
                if item['mkdir']:
                    path.parent.mkdir(mode=0o700)
                _replace(path, before, after)
                return True
        except _UNSAFE:
            raise ValueError('MCP settings conflict, changed, linked or unsupported. '
                             'Preserve the configuration and inspect it before retrying.') from None

    def disconnect(self, tool: str):
        receipt = self._receipt(tool)
        try:
            with _writer(self.store):
                item = self._load(tool)
                if item is None:
                    return False
                _directory(self.root)
                path = self.root / item['path']
                current = _read(path)
                if current is not None and current != item['before']:
                    if core.digest(current) == item['after']:
                        _replace(path, current, item['before'])
                    else:
                        # Preserve unrelated edits. Stop if an owner changed the VCPN entry.
                        entry = _entry(tool, self.workspace, item['share_task'])
                        try:
                            updated = edit(current, tool, entry, remove=True)
                        except ValueError:
                            edit(current, tool, entry)  # successful only if already absent
                        else:
                            _replace(path, current, updated)
                if item['mkdir'] and path.parent != self.root and _present(path.parent):
                    _directory(path.parent)
                    try:
                        path.parent.rmdir()  # only an empty directory created by this registration
                    except OSError:
                        pass
                receipt.unlink()
                return True
        except _UNSAFE:
            raise ValueError('MCP restoration blocked. Keep the private backup and inspect '
                             'the changed entry before uninstalling.') from None
