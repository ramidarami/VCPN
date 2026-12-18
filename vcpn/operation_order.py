"""Compare candidate filters with guards on a single helper result.

A failed return trace is line coverage. It cannot show values, the order of
loop iterations or which terms of a boolean expression ran. Report syntax
on one such path at a time. Never run the draft or prescribe an ordering.
"""
import ast

from .call_contracts import helpers
from .diagnostics import valid_fact


def _name(expr):
    return expr.id if isinstance(expr, ast.Name) else None


def _target(stmt):
    if isinstance(stmt, ast.Assign) and len(stmt.targets) == 1:
        return _name(stmt.targets[0])
    if isinstance(stmt, ast.AnnAssign) and stmt.value is not None:
        return _name(stmt.target)


def _bindings(tree):
    """Only unconditional module definitions and explicit absolute imports."""
    bound = {}
    for stmt in tree.body:
        if isinstance(stmt, ast.FunctionDef):
            names = [(stmt.name, ('', stmt.name))]
        elif isinstance(stmt, ast.ImportFrom) and not stmt.level:
            names = [(a.asname or a.name, (stmt.module, a.name)) for a in stmt.names]
        elif isinstance(stmt, ast.Import):
            names = [(a.asname or a.name.split('.')[0], None) for a in stmt.names]
        elif _target(stmt) and not any(isinstance(n, ast.NamedExpr) for n in ast.walk(stmt)):
            names = [(_target(stmt), None)]
        elif isinstance(stmt, ast.Expr) and isinstance(stmt.value, ast.Constant):
            continue
        else:
            return {}
        for name, identity in names:
            if name == '*':
                return {}
            bound[name] = identity if name not in bound else None
    return bound


def _resolve(plan, node, source, tree, fn):
    """Bind direct calls without importing modules or guessing aliases."""
    bound = _bindings(tree)
    if bound.get(fn.name) != ('', fn.name):
        return {}
    local = {n.arg for n in ast.walk(fn) if isinstance(n, ast.arg)}
    local.update(n.id for n in ast.walk(fn) if isinstance(n, ast.Name)
                 and not isinstance(n.ctx, ast.Load))
    indexed = {}
    modules = {}
    for i, (spec, _) in enumerate(helpers(plan, node, source)):
        path, symbol = spec['file'], spec['symbol']
        module = ''
        if path != node['file']:
            module = path[:-3].replace('/', '.')
            if path not in modules:
                modules[path] = _bindings(ast.parse(source[path]))
            if modules[path].get(symbol) != ('', symbol):
                continue
        key = module, symbol
        indexed[key] = (i, f'{path}::{symbol}') if key not in indexed else None
    return {name: indexed[ref] for name, ref in bound.items()
            if name not in local and indexed.get(ref)}


def _field(expr):
    """Only field identifiers in the draft, never literal operands or values."""
    if isinstance(expr, ast.Attribute):
        return expr.value, expr.attr
    if isinstance(expr, ast.Subscript):
        owner, key = expr.value, expr.slice
    elif (isinstance(expr, ast.Call) and isinstance(expr.func, ast.Attribute)
          and expr.func.attr == 'get' and 1 <= len(expr.args) <= 2 and not expr.keywords):
        owner, key = expr.func.value, expr.args[0]
    else:
        return None, None
    if isinstance(key, ast.Constant) and isinstance(key.value, str) and key.value.isidentifier():
        return owner, key.value
    return None, None


def _conditions(test):
    if isinstance(test, ast.BoolOp) and isinstance(test.op, ast.And):
        for value in test.values:
            yield from _conditions(value)
    else:
        yield test


def _fields(term):
    if isinstance(term, ast.UnaryOp) and isinstance(term.op, ast.Not):
        term = term.operand
    operands = [term.left, *term.comparators] if isinstance(term, ast.Compare) else [term]
    for expr in operands:
        owner, field = _field(expr)
        if field:
            yield owner, field, expr.lineno


def _match(term, item, result, visited):
    if isinstance(term, ast.Compare) and len(term.ops) == 1 and isinstance(term.ops[0], ast.Eq):
        a, b = term.left, term.comparators[0]
        for left, right in ((a, b), (b, a)):
            owner, field = _field(left)
            if (_name(owner) == item and _name(right) == result
                    and left.lineno in visited and right.lineno in visited):
                return field


def _collection(expr):
    # Eager projections only. A generator's predicate may run inside the helper.
    if not isinstance(expr, (ast.ListComp, ast.SetComp, ast.DictComp)) or len(expr.generators) != 1:
        return
    gen = expr.generators[0]
    item = _name(gen.target)
    value = expr.value if isinstance(expr, ast.DictComp) else expr.elt
    if item and not gen.is_async and _name(value) == item and _name(gen.iter):
        return item, gen


def _statements(fn, seen, end):
    """Keep the enclosing loop for matches. Never sort repeated assignments into a flow."""
    if end > fn.end_lineno or max(seen) > end:
        return
    rows = {}

    def walk(body, loop=None):
        for stmt in body:
            if stmt.lineno not in seen:
                continue
            if stmt.lineno in rows:
                raise ValueError('Ambiguous statement line')
            rows[stmt.lineno] = (stmt, loop)
            if isinstance(stmt, ast.If):
                walk(stmt.body, loop)
                walk(stmt.orelse, loop)
            elif isinstance(stmt, ast.For) and loop is None:
                walk(stmt.body, stmt)

    walk(fn.body)
    if end in rows and isinstance(rows[end][0], ast.Return):
        return rows


def _stable(rows, names, start, stop, *, ignore=()):
    """Decline intermediate writes, aliases and calls on tracked names."""
    for line, (stmt, _) in rows.items():
        if not start < line < stop or stmt in ignore:
            continue
        part = stmt.test if isinstance(stmt, ast.If) else stmt
        for term in ast.walk(part):
            if isinstance(term, ast.Name) and term.id in names and not isinstance(term.ctx, ast.Load):
                return False
            if isinstance(term, (ast.Subscript, ast.Attribute)) and not isinstance(term.ctx, ast.Load):
                if any(_name(n) in names for n in ast.walk(term.value)):
                    return False
            if (isinstance(term, ast.Call) and not _field(term)[1]
                    and any(_name(n) in names for n in ast.walk(term))):
                return False
            if _target(term) and _name(term.value) in names:
                return False
    return True


def _loop_checks(rows, stmt, item, result, visited):
    """A guard must be conjoined with the key match or inside its true arm."""
    match = None
    for term in _conditions(stmt.test):
        if not match:
            match = _match(term, item, result, visited)
            continue
        for owner, field, line in _fields(term):
            if _name(owner) == item and field != match:
                yield line, field, match
    if match:
        for child in stmt.body:
            if isinstance(child, ast.If) and child.lineno in rows:
                for term in _conditions(child.test):
                    for owner, field, line in _fields(term):
                        if _name(owner) == item and field != match:
                            yield line, field, match


def _lookups(test, result):
    for term in _conditions(test):
        if (isinstance(term, ast.Compare) and len(term.ops) == 1
                and isinstance(term.ops[0], (ast.In, ast.NotIn)) and _name(term.left) == result):
            yield _name(term.comparators[0]), None, term.lineno
        for owner, field, line in _fields(term):
            if isinstance(owner, ast.Subscript) and _name(owner.slice) == result:
                yield _name(owner.value), field, line
            if (isinstance(owner, ast.Call) and isinstance(owner.func, ast.Attribute)
                    and owner.func.attr == 'get' and len(owner.args) == 1 and not owner.keywords
                    and _name(owner.args[0]) == result):
                yield _name(owner.func.value), field, line


def _exit_writes(body, result):
    """Straight-line writes ending in a loop exit cannot feed the next iteration."""
    for stmt in body:
        if isinstance(stmt, ast.If):
            yield from _exit_writes(stmt.body, result)
            yield from _exit_writes(stmt.orelse, result)
    if not body or not isinstance(body[-1], (ast.Break, ast.Return, ast.Raise)):
        return
    for stmt in reversed(body[:-1]):
        if not _target(stmt):
            break
        if _target(stmt) == result:
            yield stmt


def _orders(rows, call_stmt, inputs, visited):
    """Yield the field, statement, collection and relation to the assignment."""
    result, site = _target(call_stmt), call_stmt.lineno
    indices = {name: (site, name, None) for name in inputs}
    for line, (stmt, loop) in rows.items():
        target = _target(stmt)
        if not target or loop or not (collection := _collection(stmt.value)):
            continue
        item, gen = collection
        if target in inputs and line < site and _stable(rows, {target}, line, site):
            for test in gen.ifs:
                for term in _conditions(test):
                    for owner, field, guard in _fields(term):
                        if _name(owner) == item:
                            yield 'before', guard, target, field, f'filters {target} by {field!r}'
        if isinstance(stmt.value, ast.DictComp) and _name(gen.iter) in inputs:
            owner, key = _field(stmt.value.key)
            if _name(owner) == item and target != result and target not in inputs:
                indices[target] = (line, gen.iter.id, key)

    for line, (stmt, loop) in rows.items():
        if not isinstance(stmt, ast.If) or line <= site:
            continue
        if loop:
            item, group = _name(loop.target), _name(loop.iter)
            if (group not in inputs or not item or item in (group, result)
                    or stmt not in loop.body
                    or not _stable(rows, {result, group}, site, loop.lineno)
                    or not _stable(rows, {result, group, item}, loop.lineno, loop.end_lineno+1,
                                   ignore=tuple(n for n in _exit_writes(loop.body,result)
                                                if n.lineno > line))):
                continue
            for guard, field, match in _loop_checks(rows, stmt, item, result, visited):
                relation = f'tests {field!r} under a match between the result and member field {match!r}'
                yield 'after', guard, group, field, relation
            continue
        for index, field, guard in _lookups(stmt.test, result):
            if index not in indices:
                continue
            origin, group, key = indices[index]
            if (origin < line and _stable(rows, {group}, min(origin, site), line, ignore=(call_stmt,))
                    and _stable(rows, {index}, origin, line, ignore=(call_stmt,))
                    and _stable(rows, {result}, site, line)):
                if field:
                    yield 'after', guard, group, field, f'tests {field!r} using the result as a key in {index}'
                else:
                    detail = f' keyed by {key!r}' if key else ''
                    yield 'after', guard, group, key, f'tests result membership in {index}{detail}'


def _evidence(record, node, plan, source):
    from .core import revision
    from .interfaces import _public_module
    path = node['file']
    if (not _public_module(path) or record.get('revision') != revision(source)
            or record.get('receipt', record['revision']) != record['revision']
            or record.get('binding', {}).get('node', node['id']) != node['id']
            or record.get('content') != source[path].decode()
            or record.get('outcome', 'SEMANTIC') != 'SEMANTIC'):
        return
    if 'checks' in record and not any(
            mark in ('F', 'E') for group in ('methods', 'subtests')
            for mark in record['checks'].get(group, {}).values()):
        return
    facts = [f for f in record['facts'] if isinstance(f, dict)]
    if any(not valid_fact(f) for f in facts if f.get('event') in ('return_path', 'call_boundaries')):
        return
    paths = [f for f in facts if f.get('event') == 'return_path']
    if not paths:
        return
    tree = ast.parse(record['content'])
    fn, = [n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == node['symbol']]
    if fn.decorator_list or any(isinstance(n, (
            ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda, ast.ClassDef, ast.Global,
            ast.Nonlocal, ast.NamedExpr, ast.Import, ast.ImportFrom, ast.Yield, ast.YieldFrom,
            ast.With, ast.Match, ast.Try, ast.While)) for n in ast.walk(fn) if n is not fn):
        return
    if any(isinstance(n, ast.Call) and _name(n.func) in ('exec', 'eval', 'globals', 'locals')
           for n in ast.walk(fn)):
        return
    resolved = _resolve(plan, node, source, tree, fn)
    offset = fn.lineno - 1
    for fact in paths:
        visited = {offset + line for line in fact['executed']}
        rows = _statements(fn, visited, offset + fact['line'])
        if not rows:
            continue
        logs = [f for f in facts if f.get('event') == 'call_boundaries'
                and f.get('check_ref',fact.get('check_ref')) == fact.get('check_ref')
                and f['executed'] == fact['executed']]
        for line, (stmt, loop) in rows.items():
            if loop or not _target(stmt) or not isinstance(stmt.value, ast.Call):
                continue
            call = stmt.value
            ref = resolved.get(_name(call.func))
            if (not ref or call.lineno != line or any(isinstance(arg, ast.Starred) for arg in call.args)
                    or any(kw.arg is None for kw in call.keywords)):
                continue
            idx, helper = ref
            site = line - offset
            if any(c[0] != idx for log in logs for c in log['calls'] if c[1] == site):
                continue
            inputs = {_name(a) for a in (*call.args, *(kw.value for kw in call.keywords))}
            inputs -= {None, _target(stmt)}
            for stage, guard, group, field, relation in _orders(rows, stmt, inputs, visited):
                if guard not in visited:
                    continue
                label = guard - offset
                message = (f'On a failing path, line {label} {relation} '
                           f'{stage} the call to {helper} with {group} at line {site}. '
                           'Coverage does not establish which terms ran.')
                yield dict(helper=helper, field=field, call=site, guard=label, stage=stage,
                           collection=group, message=message)


def evidence(record, node, plan, source):
    """Return distinct, revision-bound observations about public production code."""
    try:
        return list({row['message']: row for row in _evidence(record, node, plan, source)}.values())
    except (AttributeError, KeyError, TypeError, ValueError, SyntaxError, RecursionError, OverflowError):
        return []
