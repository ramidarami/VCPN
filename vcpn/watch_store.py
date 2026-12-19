"""Private last-green and pre-restore slots. Neither slot writes capsule progress."""
from contextlib import closing, contextmanager
from dataclasses import dataclass
import json
import os
from pathlib import Path, PureWindowsPath
import sqlite3
import stat

from . import core, progress


def capsule_contract(root):
    cap = root / '.vcpn'
    if not os.path.lexists(cap):
        return '', []
    path = progress.check_capsule(root)
    data, summary = progress.read_capsule(root, path.stat())
    if summary['pending']:
        raise ValueError('pending_promotion')
    # The watcher may check external changes without certifying them in the plan.
    selectors = sorted({s for n in data['plan']['nodes'] for s in n['tests']})
    return core.digest(core.canon([data['id'], data['revision'], data['identity_sha256'],
                                   data['plan_hash']])), selectors


def capsule_key(root):
    return capsule_contract(root)[0]


@contextmanager
def _writer(root, key):
    if capsule_key(root) != key:
        raise ValueError('capsule_changed')
    if not key:
        yield
        return
    state = core.State(root)
    with closing(state.db), state.writer():
        if capsule_key(root) != key:
            raise ValueError('capsule_changed')
        yield


@dataclass(frozen=True)
class Snapshot:
    revision: str
    capsule: str
    checks: frozenset
    files: dict


def _valid(name):
    win = PureWindowsPath(name)
    return (not win.drive and not win.root and not win.is_reserved()
            and all(p and not p.startswith('.') and p not in core.SKIP
                    and p.lower() not in core.SECRET_NAMES and not p.endswith((' ', '.'))
                    and ':' not in p and '\\' not in p for p in name.split('/'))
            and Path(name).suffix.lower() in core.ASSET_EXTS | core.SOURCE_EXTS)


class Store:
    def __init__(self, root, store):
        root = Path(root)
        store = Path(store)
        if (core.is_linklike(root) or not root.is_dir() or root.resolve() == store.resolve()
                or root.resolve() in store.resolve().parents):
            raise ValueError('unsafe_watch_location')
        self.root = root.resolve(strict=True)
        self.pinned = self.root.stat()
        store.mkdir(mode=0o700, parents=True, exist_ok=True)
        if core.is_linklike(store):
            raise ValueError('unsafe_watch_location')
        self.path = store.resolve() / 'guard.sqlite3'
        self.identity = core.digest(core.canon([str(self.root), self.pinned.st_dev, self.pinned.st_ino]))

    def check_root(self):
        if (core.is_linklike(self.root) or self.root.resolve(strict=True) != self.root or
                not os.path.samestat(self.pinned, self.root.stat())):
            raise ValueError('workspace_replaced')

    def stamp(self):
        """An idle poll hint. Verification and restoration always re-read the content."""
        self.check_root()
        items = []
        todo = [self.root]
        while todo:
            with os.scandir(todo.pop()) as directory:
                for entry in directory:
                    name = entry.name
                    if name.startswith('.') or name in core.SKIP or name.lower() in core.SECRET_NAMES:
                        continue
                    info = entry.stat(follow_symlinks=False)
                    if stat.S_ISDIR(info.st_mode):
                        if not (getattr(info, 'st_file_attributes', 0) & getattr(stat, 'FILE_ATTRIBUTE_REPARSE_POINT', 0x400)):
                            todo.append(entry.path)
                    elif Path(name).suffix.lower() in core.ASSET_EXTS | core.SOURCE_EXTS:
                        items.append((entry.path, info.st_size, info.st_mtime_ns,
                                      info.st_ctime_ns, info.st_ino, info.st_mode))
                        if len(items) > core.DEFAULT_LIMITS['max_files']:
                            raise ValueError('snapshot_limit')
        return sorted(items)

    def scan(self):
        self.check_root()
        return core.sources(self.root)

    @contextmanager
    def _database(self):
        if self.path.parent != self.path.parent.resolve():
            raise ValueError('unsafe_watch_location')
        for suffix in ('', '-journal', '-wal', '-shm'):
            path = self.path.with_name(self.path.name + suffix)
            if os.path.lexists(path) and (core.is_linklike(path) or not path.is_file()
                                         or path.stat().st_nlink != 1):
                raise ValueError('unsafe_watch_location')
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute('PRAGMA trusted_schema=OFF')
            db.execute('CREATE TABLE IF NOT EXISTS slots('
                       'slot TEXT PRIMARY KEY, binding TEXT, rev TEXT, capsule TEXT, checks TEXT, seal TEXT)')
            db.execute('CREATE TABLE IF NOT EXISTS blobs('
                       'slot TEXT, path TEXT, data BLOB, PRIMARY KEY(slot,path))')
            yield db

    def load(self, binding):
        if not self.path.exists():
            return None
        with self._database() as db:
            db.execute('BEGIN')
            row = db.execute("SELECT rev, capsule, checks, seal FROM slots WHERE slot='green' AND binding=?",
                             (binding,)).fetchone()
            if not row:
                return None
            rev, key, ids, seal = row
            files = dict(db.execute("SELECT path, data FROM blobs WHERE slot='green'"))
        if (not files or not all(_valid(path) for path in files) or core.revision(files) != rev
                or core.digest(core.canon([binding, rev, key, ids])) != seal or not json.loads(ids)):
            raise ValueError('corrupt_snapshot')
        return Snapshot(rev, key, frozenset(json.loads(ids)), files)

    def save(self, binding, slot, snapshot):
        ids = core.canon(sorted(snapshot.checks))
        seal = core.digest(core.canon([binding, snapshot.revision, snapshot.capsule, ids]))
        if not all(_valid(path) for path in snapshot.files):
            raise ValueError('unsafe_name')
        with self._database() as db:
            db.execute('INSERT OR REPLACE INTO slots VALUES(?,?,?,?,?,?)',
                       (slot, binding, snapshot.revision, snapshot.capsule, ids, seal))
            db.execute('DELETE FROM blobs WHERE slot=?', (slot,))
            db.executemany('INSERT INTO blobs VALUES(?,?,?)',
                           ((slot, k, v) for k, v in snapshot.files.items()))

    def _target(self, name, before):
        if not _valid(name):
            raise ValueError('unsafe_restore_path')
        p = self.root / name
        for part in p.relative_to(self.root).parents:
            if core.is_linklike(self.root / part):
                raise ValueError('unsafe_restore_path')
        if p.resolve().relative_to(self.root) != Path(name):
            raise ValueError('unsafe_restore_path')
        info = p.lstat()
        if (core.is_linklike(p) or info.st_nlink != 1 or not stat.S_ISREG(info.st_mode)
                or p.read_bytes() != before):
            raise ValueError('changed_during_restore')
        return p

    def restore(self, binding, expected, good):
        """Roll back only the exact reviewed edits. Never delete a new file."""
        self.check_root()
        with _writer(self.root, good.capsule):
            current = self.scan()
            if current.keys() != good.files.keys() or core.revision(current) != expected:
                raise ValueError('changed_since_check')
            changed = [k for k in current if good.files[k] != current[k]]
            for name in changed:
                self._target(name, current[name])
            if not changed or self.load(binding) != good:
                raise ValueError('snapshot_changed')
            self.save(binding, 'before_rollback', Snapshot(expected, good.capsule, frozenset(), current))
            if self.scan() != current:
                raise ValueError('changed_during_restore')
            for name in changed:
                path = self._target(name, current[name])
                core.atomic_write(path, good.files[name])
            if self.scan() != good.files or capsule_key(self.root) != good.capsule:
                raise ValueError('changed_during_restore')
