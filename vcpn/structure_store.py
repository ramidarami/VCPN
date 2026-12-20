"""An explicitly accepted reference, independent of test receipts and capsule progress."""
import ast
from collections import Counter
import io
import json
import os
from pathlib import PurePosixPath
import tempfile
import tokenize
from . import core, structural, watch_checks
from .watch_store import _valid, _writer, capsule_key


def _seal(store, rev, key, policy):
    return core.digest(core.canon([1, store.identity, rev, key, policy]))


def _restore_owner(code, label):
    """Resolve the function internally, keeping the full caller → callee finding."""
    if code in ('missing_call', 'forbidden_call'):
        label, _, callee = label.partition(' → ')
        if not all(part.isidentifier() for part in callee.split('.')):
            return None
    elif code not in ('signature', 'stub'):
        return None
    return label if label.isidentifier() else None


def _functions(path, raw):
    """Only unambiguous, undecorated, top-level Python functions in a valid file."""
    tree = ast.parse(raw, filename=path)
    compile(tree, path, 'exec', dont_inherit=True)
    declarations = [node for node in tree.body if isinstance(node, structural.DECL)]
    counts = Counter(node.name for node in declarations)
    return {node.name: (node.lineno - 1, node.end_lineno) for node in declarations
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
            and not node.decorator_list and counts[node.name] == 1}


def _replace_function(path, current, approved, symbol):
    start, end = _functions(path, current)[symbol]
    saved_start, saved_end = _functions(path, approved)[symbol]
    encoding, _ = tokenize.detect_encoding(io.BytesIO(current).readline)
    approved_encoding, _ = tokenize.detect_encoding(io.BytesIO(approved).readline)
    if encoding != approved_encoding or b'\r' in current.replace(b'\r\n', b'') or b'\r' in approved.replace(b'\r\n', b''):
        raise ValueError('Incompatible source encoding or line endings.')
    bom = b'\xef\xbb\xbf' if encoding == 'utf-8-sig' else b''
    lines = current.removeprefix(bom).splitlines(keepends=True)
    saved_lines = approved.removeprefix(bom).splitlines(keepends=True)
    ending = b'\r\n' if lines[start].endswith(b'\r\n') else b'\n'
    replacement = ending.join(line.rstrip(b'\r\n') for line in saved_lines[saved_start:saved_end])
    if lines[end - 1].endswith(b'\n'):
        replacement += ending
    changed = bom + b''.join(lines[:start]) + replacement + b''.join(lines[end:])
    _functions(path, changed)
    return changed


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

    def inspect(self, source, *, js_advice=None):
        if not self.contract:
            return
        self.result = dict(state='unavailable')
        if capsule_key(self.store.root) != self.key:
            self.result = dict(state='stale')
            return
        summary = self.contract.compare(source, js_advice=js_advice)
        targets = self._targets(summary)
        self.result = dict(**summary, files=len(self.contract.base), targets=targets,
                           symbol_targets=self._symbol_targets(summary, source, targets),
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

    def _symbol_targets(self, summary, source, targets):
        eligible = {}
        for issue in summary['issues']:
            path = issue['path']
            if path in targets and path in source and structural.python_file(path):
                owner = _restore_owner(issue['code'], issue['symbol'])
                if owner is not None:
                    eligible.setdefault(path, set()).add(owner)
        result = {}
        for path, names in eligible.items():
            try:
                current = _functions(path, source[path])
            except structural.PARSE_ERRORS:
                continue
            approved = self.contract.base[path][0]
            symbols = []
            for name in sorted(names & current.keys()):
                declarations = approved.get(name, ())
                if len(declarations) == 1:
                    kind, decorators, *_ = declarations[0].signature
                    if kind in ('FunctionDef', 'AsyncFunctionDef') and not decorators:
                        symbols.append(name)
            if symbols:
                result[path] = symbols
        return result

    def restore(self, source, name, *, symbol=None):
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
            content = files[name]
            if symbol is not None:
                if symbol not in result.get('symbol_targets', {}).get(name, ()):
                    raise ValueError('No current structural restore for this function.')
                content = _replace_function(name, source[name], content, symbol)
                def findings(issues):
                    return Counter((x['path'], x['symbol'], x['code'], x['level']) for x in issues)
                def has_target(findings):
                    return any(path == name and _restore_owner(code, label) == symbol
                               for path, label, code, _ in findings)
                before = findings(result['issues'])
                after = findings(self.contract.compare({**source, name:content})['issues'])
                if after - before or not has_target(before) or has_target(after):
                    raise ValueError('Function restore does not safely resolve a current finding.')
            # Durably save the immediately preceding file, even if the process dies during replacement.
            db.execute('CREATE TABLE IF NOT EXISTS structure_backup(id INTEGER PRIMARY KEY, seal TEXT, rev TEXT, path TEXT, content BLOB)')
            db.execute('INSERT OR REPLACE INTO structure_backup VALUES(1,?,?,?,?)',
                       (self.seal, result['revision'], name, source.get(name)))
            db.commit()
            db.execute('BEGIN IMMEDIATE')
            self._require(db)
            if capsule_key(self.store.root) != self.key:
                raise ValueError('Capsule changed.')
            _write_file(self.store, name, source, content)
            actual = self.store.scan()
            if actual != {**source, name:content} or capsule_key(self.store.root) != self.key:
                raise ValueError('Concurrent change. Review the current files.')
        self.inspect(actual)
        return actual
