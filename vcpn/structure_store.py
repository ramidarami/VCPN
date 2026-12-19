"""An explicitly accepted reference, independent of test receipts and capsule progress."""
import json
import os
from pathlib import PurePosixPath
import tempfile
from . import core, structural, watch_checks
from .watch_store import _valid, _writer, capsule_key


def _seal(store, rev, key, policy):
    return core.digest(core.canon([1, store.identity, rev, key, policy]))


def _write_file(store, name, current, content):
    """Stage bytes next to the target. Never replace a file created after a deletion."""
    if not _valid(name) or not structural.supported_file(name):
        raise ValueError('unsafe_restore_path')
    path = store.root / name
    def validate():
        store.check_root()
        if name in current:
            return store._target(name, current[name])
        for parent in path.relative_to(store.root).parents:
            folder = store.root / parent
            if not folder.is_dir() or core.is_linklike(folder):
                raise ValueError('missing_or_linked_parent')
        if os.path.lexists(path) or path.parent.resolve() != path.parent:
            raise ValueError('file_reappeared')
        return path
    validate()
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix='.vcpn-restore-')
    try:
        with os.fdopen(fd, 'wb') as f:
            f.write(content)
            f.flush()
            os.fsync(f.fileno())
        if store.scan() != current:
            raise ValueError('changed_during_restore')
        validate()
        if name in current:
            os.chmod(tmp, path.stat().st_mode & 0o777)
            validate()
            os.replace(tmp, path)
        elif os.name == 'nt':
            os.rename(tmp, path)  # On Windows rename refuses an existing destination.
        else:
            os.link(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


class Reference:
    """Access only under the watcher lock. No implicit approval on a clean scan."""
    def __init__(self, store):
        self.store = store
        self.seal = self.key = self.contract = None
        self.result = dict(state='off')
        if store.path.exists():
            try:
                with store._database() as db:
                    if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='structure'").fetchone():
                        row = db.execute("SELECT seal, revision, capsule, policy FROM structure WHERE id=1").fetchone()
                        if row:
                            seal, rev, key, policy = row
                            files = self._files(db)
                            if rev != core.revision(files) or seal != _seal(store, rev, key, policy):
                                raise ValueError('damaged_reference')
                            self.contract = structural.Contract(files, json.loads(policy))
                            self.seal, self.key = seal, key
                            self.result = dict(state='pending')
            except Exception:
                self.result = dict(state='unavailable')

    @staticmethod
    def _files(db):
        return dict(db.execute("SELECT path,data FROM blobs WHERE slot='structure'"))

    def _require(self, db):
        db.execute('CREATE TABLE IF NOT EXISTS structure(id INTEGER PRIMARY KEY,seal TEXT,revision TEXT,capsule TEXT,policy TEXT)')
        row = db.execute("SELECT seal FROM structure WHERE id=1").fetchone()
        if (row[0] if row else None) != self.seal:
            raise ValueError('Baseline changed. Reopen the console.')

    def enable(self, source, revision, rules):
        if not all(_valid(path) for path in source):
            raise ValueError('Unsupported snapshot path.')
        contract = structural.Contract(source, rules)
        policy = core.canon(rules)
        key = capsule_key(self.store.root)
        seal = _seal(self.store, revision, key, policy)
        with _writer(self.store.root, key), self.store._database() as db:
            db.execute('BEGIN IMMEDIATE')
            self._require(db)
            if self.store.scan() != source or core.revision(source) != revision:
                raise ValueError('Source changed. Review again.')
            db.execute('INSERT OR REPLACE INTO structure VALUES (1,?,?,?,?)', (seal, revision, key, policy))
            db.execute("DELETE FROM blobs WHERE slot='structure'")
            db.executemany("INSERT INTO blobs VALUES('structure',?,?)", source.items())
        self.contract, self.seal, self.key = contract, seal, key
        self.inspect(source)

    def disable(self):
        with self.store._database() as db:
            db.execute('BEGIN IMMEDIATE')
            self._require(db)
            db.execute('DELETE FROM structure')
            db.execute("DELETE FROM blobs WHERE slot='structure'")
        self.contract = self.seal = self.key = None
        self.result = dict(state='off')

    def inspect(self, source):
        if not self.contract:
            return
        self.result = dict(state='unavailable')
        if capsule_key(self.store.root) != self.key:
            self.result = dict(state='stale')
            return
        summary = self.contract.compare(source)
        targets = self._targets(summary)
        self.result = dict(**summary, files=len(self.contract.base), targets=targets,
                           revision=core.revision(source), baseline=core.digest(core.canon(self.contract.hashes)))

    def _targets(self, summary):
        if any(watch_checks.protected(k) for k in summary['changed']):
            return []
        # Do not resurrect a source that may have been renamed in the same edit.
        added = any(name not in self.contract.hashes for name in summary['changed'])
        result = []
        for issue in summary['issues']:
            path = issue['path']
            if (path in self.contract.base and path not in result
                    and not (added and issue['code']=='file_removed')
                    and (self.store.root / PurePosixPath(path)).parent.is_dir()):
                result.append(path)
        return result

    def restore(self, source, name):
        result = self.result
        if (not self.contract or name not in result.get('targets', ())
                or core.revision(source) != result.get('revision')):
            raise ValueError('No current structural restore for this path.')
        with _writer(self.store.root, self.key), self.store._database() as db:
            db.execute('BEGIN IMMEDIATE')
            self._require(db)
            files = self._files(db)
            if core.revision(files) != result['baseline'] or self.store.scan() != source:
                raise ValueError('Source or reference changed.')
            # Durably save the immediately preceding file, even if the process dies during replacement.
            db.execute('CREATE TABLE IF NOT EXISTS structure_backup(id INTEGER PRIMARY KEY, seal TEXT, rev TEXT, path TEXT, content BLOB)')
            db.execute('INSERT OR REPLACE INTO structure_backup VALUES(1,?,?,?,?)',
                       (self.seal, result['revision'], name, source.get(name)))
            db.commit()
            db.execute('BEGIN IMMEDIATE')
            self._require(db)
            if capsule_key(self.store.root) != self.key:
                raise ValueError('Capsule changed.')
            _write_file(self.store, name, source, files[name])
            actual = self.store.scan()
            if actual != {**source, name:files[name]} or capsule_key(self.store.root) != self.key:
                raise ValueError('Concurrent change. Review the current files.')
        self.inspect(actual)
        return actual
