"""Compare approved Python declarations and explicit rules without executing project code."""
from __future__ import annotations
import ast
import io
import tokenize
import unicodedata
from collections import defaultdict
from copy import copy
from dataclasses import dataclass
from pathlib import PurePosixPath

from . import architecture, core, js_structural, watch_checks

DECL = (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)
PARSE_ERRORS = (SyntaxError, ValueError, UnicodeError, RecursionError, OverflowError)


def _empty(stmt):
    if isinstance(stmt, ast.Pass):
        return True
    if isinstance(stmt, ast.Return):
        return stmt.value is None
    if isinstance(stmt, ast.Expr):
        return isinstance(stmt.value, ast.Constant) and stmt.value.value is Ellipsis
    if isinstance(stmt, ast.Raise):
        target = stmt.exc.func if isinstance(stmt.exc, ast.Call) else stmt.exc
        return isinstance(target, ast.Name) and target.id == 'NotImplementedError'
    return False


def _stub(node):
    body = node.body[1:] if ast.get_docstring(node, clean=False) is not None else node.body
    return all(map(_empty, body))


def _signature(node):
    fields = [node.decorator_list, getattr(node, 'type_params', [])]
    if isinstance(node, ast.ClassDef):
        fields.extend([node.bases, node.keywords,
                       [n for n in node.body if isinstance(n, ast.AnnAssign)]])
    else:
        fields.extend([[node.args], [node.returns] if node.returns else []])
    return (type(node).__name__, *(tuple(ast.dump(n) for n in row) for row in fields))


def _members(tree, prefix=''):
    # Module/class declarations only. Keep repeated definitions (properties/overloads).
    for node in tree.body:
        if isinstance(node, DECL):
            key = prefix + node.name
            yield key, node
            if isinstance(node, ast.ClassDef):
                yield from _members(node, key + '.')


@dataclass(frozen=True)
class Declaration:
    signature: tuple
    stub: bool
    line: int
    calls: frozenset
    forwarding: tuple = ()
    boundaries: tuple = ()
    span: tuple = ()
    keyword_contract: tuple = ()
    advisory_calls: tuple = ()


def _keyword_contract(node):
    if isinstance(node, ast.ClassDef) or node.args.kwarg is not None:
        return ()
    args = copy(node.args)
    args.kwonlyargs, args.kw_defaults = [], []
    items = [(arg.arg, ast.dump(arg), ast.dump(default) if default is not None else None)
             for arg, default in zip(node.args.kwonlyargs, node.args.kw_defaults)]
    return ast.dump(args), items


def _optional_keywords(before, after):
    if not before.keyword_contract or not after.keyword_contract:
        return False
    if before.signature[:3]+before.signature[4:] != after.signature[:3]+after.signature[4:]:
        return False
    old_shell, old_items = before.keyword_contract
    new_shell, new_items = after.keyword_contract
    old_names = {item[0] for item in old_items}
    added = [item for item in new_items if item[0] not in old_names]
    return (old_shell==new_shell and bool(added) and all(item[2] is not None for item in added)
            and [item for item in new_items if item[0] in old_names]==old_items)


def _index(path, content, allowed, need_calls):
    tree = ast.parse(content, filename=path)
    # ast.parse alone accepts e.g. a return outside a function. Never exec this code.
    compile(tree, path, 'exec', dont_inherit=True)
    return _analyze(tree, allowed, need_calls)


def _analyze(tree, allowed, need_calls):
    imports = frozenset(architecture._imports(tree))
    symbols = defaultdict(list)
    for name, node in _members(tree):
        calls = (frozenset(architecture._calls(node))
                 if name in need_calls and not isinstance(node, ast.ClassDef) else frozenset())
        symbols[name].append(Declaration(_signature(node), _stub(node), node.lineno, calls,
                                         keyword_contract=_keyword_contract(node)))
        if name in allowed and not isinstance(node, ast.ClassDef):
            # Compare the remaining syntax including the declaration, decorators and defaults.
            node.body = [ast.Pass()]
    rest = core.digest(ast.dump(tree)) if allowed else None
    return dict(symbols), imports, rest


def partial_tree(path, content):
    """Read independent top-level statements. Partial evidence can never clear syntax."""
    tree = ast.Module(body=[], type_ignores=[])
    hidden = set()
    try:
        # Respect the file's Python encoding. Do not guess at undecodable text.
        if isinstance(content, bytes):
            encoding, _ = tokenize.detect_encoding(io.BytesIO(content).readline)
            content = content.decode(encoding)
        text = content.replace('\r\n', '\n').replace('\r', '\n')
    except (LookupError, *PARSE_ERRORS):
        return tree, hidden, False
    lines = text.split('\n')
    starts = []
    beginning = True
    decorated = False
    complete = True
    header = {}
    names = set()
    previous = None
    try:
        for token in tokenize.generate_tokens(io.StringIO(text).readline):
            t, word, (line, col), _, _ = token
            if t in (tokenize.INDENT, tokenize.DEDENT, tokenize.NL, tokenize.COMMENT, tokenize.ENDMARKER):
                continue
            if t == tokenize.ERRORTOKEN:
                complete = False
            if previous in ('def', 'class'):
                if t == tokenize.NAME:
                    names.add((line, unicodedata.normalize('NFKC', word)))
                else:
                    complete = False
            if t == tokenize.NEWLINE:
                if starts and previous == ':' and starts[-1] not in header:
                    header[starts[-1]] = line
                beginning = True
            else:
                if beginning and col == 0:
                    if not decorated:
                        starts.append(line)
                    decorated = word == '@'
                beginning = False
            previous = word
    except (tokenize.TokenError, *PARSE_ERRORS):
        # An open string/bracket or a broken dedent may conceal later declarations.
        complete = False
    for start, end in zip(starts, starts[1:]+[len(lines)+1]):
        chunk = '\n'.join(lines[start-1:end-1])
        try:
            part = ast.parse(chunk, filename=path)
        except PARSE_ERRORS:
            # A complete header is still evidence about the calling convention.
            # Never check stub or call obligations against the synthetic body.
            if start not in header:
                continue
            try:
                part = ast.parse('\n'.join(lines[start-1:header[start]])+'\n    pass\n', filename=path)
            except PARSE_ERRORS:
                continue
            if len(part.body)!=1 or not isinstance(part.body[0], DECL):
                continue
            hidden.add(part.body[0].name)
        ast.increment_lineno(part, start-1)
        tree.body.extend(part.body)
    # A method with the same name as a missing function cannot replace it.
    # Names in unparsed regions remain ambiguous, including unfinished headers.
    recovered = {(n.lineno, n.name) for n in ast.walk(tree) if isinstance(n, DECL)}
    return tree, hidden | {name for _, name in names - recovered}, complete


def _lines(value):
    if not isinstance(value, str):
        raise ValueError('Expected rules as text.')
    return [t.strip() for t in value.splitlines() if t.strip()]


def _reference(text):
    path, sep, name = text.partition(':')
    if not path or (sep and not architecture._valid_name(name)):
        raise ValueError('Use a relative Python path and a dotted name.')
    return path, name


def python_file(name):
    return PurePosixPath(name).suffix.lower() == '.py' and not watch_checks.protected(name)


def js_file(name):
    return js_structural.is_js_file(name) and not watch_checks.protected(name)


def supported_file(name):
    return python_file(name) or js_file(name)


class Contract:
    def __init__(self, source, rules, *, approved_index=None):
        if not isinstance(rules, dict) or set(rules) != {'scope','imports','calls','lock'} or type(rules['lock']) is not bool:
            raise ValueError('Invalid structural policy.')
        self.rules = rules.copy()
        self.scope = defaultdict(set)
        for line in _lines(rules['scope']):
            path, name = _reference(line)
            if path not in source or (name and not supported_file(path)):
                raise ValueError('Choose an existing file or method from this folder.')
            self.scope[path].add(name)
        self.banned = sorted(set(_lines(rules['imports'])))
        if not all(architecture._valid_name(s) for s in self.banned):
            raise ValueError('Use one absolute import prefix per line.')
        self.calls = {}
        for line in _lines(rules['calls']):
            selector, _, call = line.partition('->')
            path, name = _reference(selector.strip())
            call = call.strip()
            forbidden = call.startswith('!')
            key = call[1:] if forbidden else call
            if not name or not architecture._valid_name(key) or path not in source or not supported_file(path):
                raise ValueError('Use file.py:function -> call or file.py:Class.method -> !call.')
            self.calls.setdefault(path, {}).setdefault(name, set()).add((key, forbidden))
        self.base = {}
        self.hashes = {path:core.digest(blob) for path, blob in source.items()}
        supported = [path for path in source if supported_file(path)]
        if approved_index is not None and set(approved_index) != set(supported):
            raise ValueError('Incomplete approved index.')
        js = self._js_index(source) if approved_index is None else {}
        for path in supported:
            try:
                item = (self._read(path, source[path], js) if approved_index is None
                        else self._load_index_entry(path, approved_index[path]))
            except PARSE_ERRORS as exc:
                raise ValueError('Baseline requires valid Python or JavaScript/TypeScript source.') from exc
            names = set(self.calls.get(path, {})) | (self.scope.get(path, set()) - {''})
            for name in names:
                entries = item[0].get(name, [])
                if len(entries) != 1 or entries[0].signature[0] in ('ClassDef','TypeDef','ReExport'):
                    raise ValueError('Choose a unique module function or class method.')
            self.base[path] = item
            if self._rules(path, item):
                raise ValueError('The proposed baseline already violates an import or call rule.')
        if not self.base:
            raise ValueError('No supported Python or JavaScript/TypeScript source found outside test folders.')

    def approved_index(self):
        return {path: ({name: [(d.signature, d.stub, d.line, sorted(d.calls), d.forwarding, d.boundaries,
                               d.span,d.keyword_contract,d.advisory_calls)
                              for d in entries] for name, entries in symbols.items()}, sorted(imports), rest)
                for path, (symbols, imports, rest) in self.base.items()}

    @staticmethod
    def _load_index_entry(path, item):
        symbols, imports, rest = item
        python = python_file(path)
        return ({name: [Declaration((sig[0], *(tuple(row) for row in sig[1:])) if python else tuple(sig),
                                    stub, line, frozenset(calls), tuple(forwarding), tuple(boundaries),tuple(span),
                                    tuple(keywords) if not keywords else (keywords[0],[tuple(row) for row in keywords[1]]),
                                    tuple(advisory))
                        for sig, stub, line, calls, forwarding, boundaries, span, keywords, advisory in entries]
                 for name, entries in symbols.items()}, frozenset(imports), rest)

    def _js_index(self, source):
        return js_structural.index_many({
            path: (blob, self.scope.get(path, set()) - {''} if '' not in self.scope.get(path, ()) else (),
                   self.calls.get(path, {}))
            for path, blob in source.items() if js_file(path)
        })

    def _read(self, path, blob, js):
        if js_file(path):
            return js_structural.declarations(path, js[path], Declaration)
        allowed = self.scope.get(path, set())
        scoped = set() if '' in allowed else allowed
        return _index(path, blob, scoped, self.calls.get(path, {}))

    def _rules(self, path, item, partial=None):
        symbols, imports, _ = item
        out = []
        for prefix in self.banned:
            if any(s == prefix or s.startswith(prefix+'.') for s in imports):
                out.append(('forbidden_import', prefix, None))
        for name, checks in self.calls.get(path, {}).items():
            entries = symbols.get(name, [])
            if partial is not None and (not entries or name.split('.')[0] in partial):
                continue
            for call, forbidden in sorted(checks):
                if len(entries) != 1 or ((call in entries[0].calls) == forbidden):
                    out.append(('forbidden_call' if forbidden else 'missing_call', name+' → '+call,
                                entries[0].line if entries else None))
        return out

    def compare(self, source, *, js_advice=None, js_symbols=None):
        issues = []
        changed = sorted(path for path in set(source) | self.hashes.keys()
                         if path not in source or core.digest(source[path]) != self.hashes.get(path))
        try:
            js = self._js_index({path: source[path] for path in changed if path in source})
        except js_structural.ParserUnavailable:
            js = {}
        def issue(code, symbol='', line=None, *, explicit=True, **details):
            issues.append(dict(code=code, path=path, symbol=symbol, line=line,
                               level='violation' if explicit or self.rules['lock'] else 'review', **details))
        for path in changed:
            if self.scope and path not in self.scope:
                issue('scope')
            if watch_checks.protected(path):
                issue('protected_file')
                continue
            if not supported_file(path):
                continue
            if path not in source:
                issue('file_removed', explicit=False)
                continue
            if js_file(path) and path not in js:
                issue('parser_unavailable')
                continue
            partial = None
            try:
                current = self._read(path, source[path], js)
            except PARSE_ERRORS as exc:
                issue('syntax', line=getattr(exc, 'lineno', None))
                if not isinstance(exc, SyntaxError) or not python_file(path):
                    continue
                tree, partial, complete = partial_tree(path, source[path])
                current = _analyze(tree, set(), self.calls.get(path, {}))
            for finding in self._rules(path, current, partial):
                issue(*finding)
            if js_symbols is not None and js_file(path):
                js_symbols[path] = current[0]
            if path not in self.base:
                continue
            symbols, _, remainder = current
            original, _, fixed = self.base[path]
            if partial is None and fixed != remainder:
                issue('scope')
            for name, entries in original.items():
                newer = symbols.get(name, ())
                if partial is not None and (not complete or name.split('.')[0] in partial) and not newer:
                    continue
                if len(newer) < len(entries):
                    if partial is None or not newer:
                        issue('removed', name, explicit=False)
                elif len(newer) > len(entries):
                    issue('signature', name, newer[-1].line, explicit=False)
                for before, after in zip(entries, newer):
                    if js_file(path):
                        broken, options = js_structural.contract_change(before.signature, after.signature)
                        if broken:
                            details = {'keep_optional_options': options} if options else {}
                            issue('signature', name, after.line, explicit=False, **details)
                        if len(entries) == len(newer) == 1:
                            for loss in js_structural.forwarding_losses(before.forwarding, after.forwarding):
                                issue('forwarding', name, explicit=False, **loss)
                            # Optional agent observations never become restore targets
                            # or hold the watcher's automatic test loop.
                            if js_advice is not None:
                                for note in js_structural.review_changes(before, after):
                                    js_advice.append(dict(path=path, symbol=name, level='review', **note))
                    elif before.signature != after.signature and not _optional_keywords(before, after):
                        issue('signature', name, after.line, explicit=False)
                    if after.stub and not before.stub and (partial is None or name.split('.')[0] not in partial):
                        issue('stub', name, after.line, explicit=False)
        state = ('violation' if any(x['level']=='violation' for x in issues)
                 else 'review' if issues else 'intact')
        return dict(state=state, issues=issues, changed=changed)
