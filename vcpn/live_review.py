"""Advisory checks on streamed BODY replies. Never evaluate model text.

Only complete physical statements are inspected on the wire. The final pass
rebuilds scope from the normalized module, discarding all provisional marks.
Neither pass is evidence that a candidate passes (or fails) a test.
"""
import ast
import builtins
import json
import symtable

from .body import split_function
from .shape_review import inspect_order


_FUNCTIONS = (ast.FunctionDef, ast.AsyncFunctionDef)
_SCOPES = _FUNCTIONS + (ast.ClassDef, ast.Lambda, ast.ListComp, ast.SetComp,
                         ast.DictComp, ast.GeneratorExp)
_PARSE_ERRORS = (SyntaxError, ValueError, RecursionError, OverflowError)


def _scope_nodes(statements):
    pending = list(reversed(statements))
    while pending:
        node = pending.pop()
        if not isinstance(node, _SCOPES):
            yield node
            pending.extend(reversed(list(ast.iter_child_nodes(node))))


def _bad_call(call, args):
    if any(isinstance(a, ast.Starred) for a in call.args) or any(
            kw.arg is None for kw in call.keywords):
        return False  # unpacking makes arity unknowable
    positional = args.posonlyargs + args.args
    count = len(call.args)
    names = {kw.arg for kw in call.keywords}
    allowed = {a.arg for a in args.args + args.kwonlyargs}
    if not args.vararg and count > len(positional):
        return True
    if not args.kwarg and names - allowed:
        return True
    if any(a.arg in names for a in positional[len(args.posonlyargs):count]):
        return True
    required = len(positional) - len(args.defaults)
    if any(i < len(args.posonlyargs) or positional[i].arg not in names
           for i in range(count, required)):
        return True
    return any(default is None and arg.arg not in names
               for arg, default in zip(args.kwonlyargs, args.kw_defaults))


def _index(module, symbol):
    tree = ast.parse(module)
    table = symtable.symtable(module, '<review>', 'exec')
    target, = [n for n in tree.body if isinstance(n, _FUNCTIONS) and n.name == symbol]
    names = {s.get_name() for s in table.get_symbols() if s.is_assigned() or s.is_imported()}
    names.update(vars(builtins))
    names.update(('__file__', '__cached__', '__builtins__'))
    unknown_imports = any(isinstance(n, ast.ImportFrom) and n.names[0].name == '*'
                          for n in ast.walk(tree))
    calls = {n.name: n.args for n in tree.body if isinstance(n, _FUNCTIONS) and not n.decorator_list}
    for node in _scope_nodes(tree.body):
        if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store):
            calls.pop(node.id, None)
    return target, table, names, calls, unknown_imports


def _marks(statements, offset, names, calls, unknown_imports, local):
    seen = set()
    for node in _scope_nodes(statements):
        if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load):
            if unknown_imports or node.id in names or node.id in local:
                continue
            kind, name = 'unresolved_name', node.id
        elif isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
            name = node.func.id
            if name in local or name not in calls or not _bad_call(node, calls[name]):
                continue
            kind = 'invalid_call'
        else:
            continue
        key = (offset + node.lineno, kind, name)
        if key not in seen:
            seen.add(key)
            yield dict(line=key[0], kind=kind, name=name)


class LiveReview:
    def __init__(self, module: str, symbol: str):
        self.symbol = symbol
        self._shapes = {}
        self._prefix = iter('{"body":')
        self._state = 'prefix'
        self._line = []
        self._escaped = False
        try:
            fn, _, self._names, self._calls, self._star = _index(module, symbol)
            declaration, _ = split_function(ast.get_source_segment(module, fn))
            self._offset = declaration.count('\n') + 1
            self._locals = {a.arg for a in ast.walk(fn.args) if isinstance(a, ast.arg)}
        except _PARSE_ERRORS:
            self._state = 'done'

    def _statement(self):
        encoded = ''.join(self._line)
        self._line.clear()
        offset = self._offset
        try:
            text = json.loads('"' + encoded + '"')
            self._offset += text.count('\n')
            code = text.strip()
            if not code or code.startswith('#'):
                return []
            if code.startswith(('elif ', 'else:', 'except', 'finally:')):
                return []
            tree = ast.parse(code + ('\n    pass' if code.endswith(':') else ''))
            for node in _scope_nodes(tree.body):
                if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store):
                    self._locals.add(node.id)
                if isinstance(node, ast.alias):
                    self._locals.add(node.asname or node.name.split('.')[0])
            marks = list(_marks(tree.body, offset, self._names, self._calls, self._star, self._locals))
            marks.extend(inspect_order(_scope_nodes(tree.body),offset,self._shapes))
            return marks
        except _PARSE_ERRORS:
            # A continuation may contain strings that resemble runnable code.
            # Defer the remaining stream to the normalized whole-module pass.
            self._state = 'done'
            return []

    def feed(self, delta: str) -> list[dict]:
        marks = []
        for char in delta:
            if self._state == 'done':
                break
            if self._state == 'prefix':
                if char.isspace():
                    continue
                if char != next(self._prefix):
                    self._state = 'done'
                elif char == ':':
                    self._state = 'value'
                continue
            if self._state == 'value':
                if not char.isspace():
                    self._state = 'body' if char == '"' else 'done'
                continue
            if char == '"' and not self._escaped:
                marks.extend(self._statement())
                self._state = 'done'
                break
            self._line.append(char)
            if self._escaped:
                self._escaped = False
                if char == 'n':
                    marks.extend(self._statement())
            elif char == '\\':
                self._escaped = True
        return marks

    def finish(self, module: str) -> list[dict]:
        self._state = 'done'
        self._line.clear()
        try:
            fn, table, names, calls, star = _index(module, self.symbol)
            scopes = [s for s in table.get_children() if s.get_name() == self.symbol]
            if len(scopes) != 1:
                return []
            local = {s.get_name() for s in scopes[0].get_symbols() if not s.is_global()}
            marks = list(_marks(fn.body, 1 - fn.lineno, names, calls, star, local))
            marks.extend(inspect_order(_scope_nodes(fn.body),1-fn.lineno,{}))
            return marks
        except _PARSE_ERRORS:
            return []  # syntax and target validation belong to the patch gate
