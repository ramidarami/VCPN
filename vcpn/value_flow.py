"""Locate local producers of an observed return field. Never evaluate source.

A return_path contains a set of lines, not an opcode trace. Only use it where
statement order follows source order. Call inputs are potential dependencies.
The trace cannot identify which arguments the callee actually used.
"""
import ast
from dataclasses import dataclass, field


def _key(node):
    if isinstance(node, ast.Constant) and type(node.value) in (str, int):
        return node.value
    if (isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub)
            and isinstance(node.operand, ast.Constant) and type(node.operand.value) is int):
        return -node.operand.value
    raise ValueError


def _inputs(call):
    if isinstance(call.func, ast.Attribute):
        yield call.func.value
    yield from call.args
    yield from (kw.value for kw in call.keywords)


@dataclass
class _Ref:
    # Assignment lines travel with the selected field, not its siblings.
    lines: frozenset = frozenset()
    fields: object = None
    writes: dict = field(default_factory=dict)

    def via(self, lines):
        return _Ref(self.lines | lines, self.fields, self.writes)

    def components(self):
        # An assertion may identify a whole tuple but not a unique index.
        # Include each possible component producer without inventing one.
        if isinstance(self.fields, tuple):
            return self.lines.union(*(entry.components() for entry in self.fields))
        return self.lines

    def index(self, key):
        if isinstance(self.fields, (list, tuple)):
            if type(key) is not int or not -len(self.fields) <= key < len(self.fields):
                raise ValueError
            return key % len(self.fields)
        return key

    def read(self, key):
        key = self.index(key)
        if key in self.writes:
            site, child = self.writes[key]
            # The write supersedes the original container binding. Preserve
            # forwarding assignments made after the write, including aliases.
            return child.via({i for i in self.lines if i > site})
        if self.fields is None:
            if type(key) is int and key < 0 and self.writes:
                raise ValueError  # Unknown length makes a negative alias ambiguous.
            return _Ref(self.lines)
        return self.fields[key].via(self.lines)


def _origins(fn, path, fact):
    start = fn.lineno - 1
    seen, end = fact['executed'], fact['line']
    if (fn.decorator_list or not isinstance(seen, list) or type(end) is not int
            or not all(type(i) is int and 0 < i <= fn.end_lineno-start for i in seen)
            or seen != sorted(set(seen)) or end not in seen
            or (fact.get('branch') is not None and
                (type(fact['branch']) is not int or fact['branch'] not in seen))):
        return []
    rows = {}
    for node in ast.walk(fn):
        if node is fn:
            continue
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef,
                             ast.NamedExpr, ast.Yield, ast.YieldFrom)):
            return []
        if isinstance(node, ast.stmt) and node.lineno-start in seen:
            line = node.lineno-start
            if line in rows:
                return []
            rows[line] = node

    env = {}
    def read(expr):
        if isinstance(expr, ast.Name):
            return env.setdefault(expr.id, _Ref())
        if isinstance(expr, ast.Subscript):
            return read(expr.value).read(_key(expr.slice))
        if isinstance(expr, ast.Dict):
            keys = [_key(k) for k in expr.keys]
            if len(keys) != len(set(keys)):
                raise ValueError
            return _Ref(fields={k: read(v) for k, v in zip(keys, expr.values)})
        if isinstance(expr, (ast.List, ast.Tuple)):
            items = [read(v) for v in expr.elts]
            return _Ref(fields=tuple(items) if isinstance(expr, ast.Tuple) else items)
        if isinstance(expr, ast.BinOp):
            return _Ref(read(expr.left).lines | read(expr.right).lines)
        if isinstance(expr, ast.UnaryOp):
            return _Ref(read(expr.operand).lines)
        if isinstance(expr, ast.Compare) and len(expr.ops) == 1:
            return _Ref(read(expr.left).lines | read(expr.comparators[0]).lines, fields={})
        if isinstance(expr, ast.Constant):
            return _Ref(fields={})
        if isinstance(expr, ast.Call):
            # Read the previous version before binding a new result to the
            # same name. Never infer a component mapping across a call.
            def dependencies(arg):
                if isinstance(arg, (ast.List, ast.Tuple)):
                    return frozenset().union(*(dependencies(v) for v in arg.elts))
                if isinstance(arg, ast.Dict):
                    return frozenset().union(*(dependencies(v) for v in arg.values))
                return read(arg).lines
            return _Ref(frozenset().union(*(dependencies(arg) for arg in _inputs(expr))))
        raise ValueError

    def write(target, value, line):
        if isinstance(target, ast.Name):
            env[target.id] = value.via({line})
        elif isinstance(target, (ast.List, ast.Tuple)) and all(isinstance(t, ast.Name) for t in target.elts):
            if value.fields is not None and (not isinstance(value.fields, (list, tuple))
                                              or len(value.fields) != len(target.elts)):
                raise ValueError
            for i, t in enumerate(target.elts):
                write(t, value.read(i), line)
        elif isinstance(target, ast.Subscript) and isinstance(target.value, (ast.Name, ast.Subscript)):
            obj = read(target.value)
            key = obj.index(_key(target.slice))
            if obj.fields is None and (not isinstance(target.value, ast.Name)
                                       or (type(key) is int and key < 0)):
                raise ValueError
            obj.writes[key] = (line, value.via({line}))
        else:
            raise ValueError

    for line, stmt in sorted(rows.items()):
        # A call that receives a tracked mutable container can change it
        # through an alias. An executed line alone cannot disprove this.
        expression = stmt.test if isinstance(stmt, ast.If) else stmt
        for call in (n for n in ast.walk(expression) if isinstance(n, ast.Call)):
            for n in _inputs(call):
                if isinstance(n, ast.Name) and n.id in env:
                    ref = env[n.id]
                    if ref.writes or (isinstance(ref.fields, (list, dict)) and ref.fields):
                        return []
        if line == end:
            if not isinstance(stmt, ast.Return):
                return []
            value = read(stmt.value)
            for key in path:
                value = value.read(key)
            return sorted(value.components())
        if isinstance(stmt, ast.Assign) and len(stmt.targets) == 1:
            write(stmt.targets[0], read(stmt.value), line)
        elif isinstance(stmt, ast.AnnAssign) and stmt.value:
            write(stmt.target, read(stmt.value), line)
        elif isinstance(stmt, ast.AugAssign) and isinstance(stmt.target, ast.Name):
            write(stmt.target, _Ref(read(stmt.target).lines | read(stmt.value).lines), line)
        elif not isinstance(stmt, (ast.If, ast.Pass)):
            # Repeated, exceptional and otherwise unordered writes cannot
            # safely be reconstructed from sorted line coverage.
            return []
    return []


def trace_value(content: str, symbol: str, path: list, fact: dict) -> list[int]:
    """Return def-relative producer and possible input lines for one field, or abstain."""
    if (not isinstance(content, str) or not isinstance(path, list)
            or not all(type(k) in (str, int) for k in path)
            or not isinstance(fact, dict) or fact.get('event') != 'return_path'):
        return []
    try:
        tree = ast.parse(content)
        fn, = (n for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))
               and n.name == symbol)
        return _origins(fn, path, fact)
    except (SyntaxError, KeyError, ValueError, RecursionError, OverflowError):
        return []
