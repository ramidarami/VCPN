"""Bridge an observed helper result to an incompatible consumer on a failed path.

Only direct, unambiguous calls on the exact verified draft qualify. Neither
source nor error text is executed. No assertion values or guessed fixes.
"""
import ast

from . import core
from .call_contracts import helpers
from .diagnostics import operation_label, valid_fact
from .interfaces import _public_module
from .operation_order import _resolve


def _arguments(call, fn):
    """Bind direct, positional and keyword arguments, rejecting ambiguous arity."""
    args = fn.args
    positional = [a.arg for a in (*args.posonlyargs, *args.args)]
    named = {a.arg for a in (*args.args, *args.kwonlyargs)}
    required = set(positional[:len(positional)-len(args.defaults)])
    required.update(a.arg for a, default in zip(args.kwonlyargs, args.kw_defaults) if default is None)
    if (args.vararg or args.kwarg or len(call.args) > len(positional)
            or any(isinstance(a, ast.Starred) for a in call.args)):
        return {}
    bound = dict(zip(positional, call.args))
    for kw in call.keywords:
        if kw.arg not in named or kw.arg in bound:
            return {}
        bound[kw.arg] = kw.value
    return bound if required <= bound.keys() else {}


def _unpack(stmt):
    if isinstance(stmt, ast.Assign) and len(stmt.targets) == 1:
        target = stmt.targets[0]
        if isinstance(target, (ast.Tuple, ast.List)) and all(isinstance(t, ast.Name) for t in target.elts):
            return [t.id for t in target.elts]
    return []


def _diagnose(record, node, plan, source):
    from .navigation import _active_methods

    path = node['file']
    if (not _public_module(path) or record['binding']['node'] != node['id']
            or record.get('outcome', 'SEMANTIC') != 'SEMANTIC'
            or record.get('receipt', record['revision']) != record['revision']
            or record['revision'] != core.revision(source)
            or source[path] != record['content'].encode()):
        return
    errors = {core.digest(k) for k, mark in _active_methods(record['checks'], node).items() if mark == 'E'}
    if not errors:
        return
    facts = [f for f in record['facts'] if isinstance(f, dict)]
    error, = (f for f in facts if f.get('event') == 'exception')
    logs = [f for f in facts if f.get('event') == 'call_boundaries']
    if (not valid_fact(error) or not logs or error['type'] != 'TypeError'
            or any(f.get('event') == 'return_path' for f in facts)
            or not error['operation'] or not all(valid_fact(log) for log in logs)):
        return
    # A single error site may be deduplicated across several failing methods.
    # Never select a convenient trace if any method disagrees on this edge.
    if (len(logs) > 1 and (len(logs) != len(errors) or {log.get('check_ref') for log in logs} != errors)):
        return

    tree = ast.parse(record['content'])
    fn, = (n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == node['symbol'])
    if fn.decorator_list or any(isinstance(n, (ast.ImportFrom, ast.Import, ast.NamedExpr, ast.Global,
            ast.Nonlocal, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef, ast.ExceptHandler,
            ast.Match)) for n in ast.walk(fn) if n is not fn):
        return
    start, end = error['previous_line'], error['line']
    # Distinct adjacent statements at function scope. No loop iterations,
    # later rebindings, nested calls or ambiguous same-line statements.
    block = [s for s in fn.body if start <= s.lineno-fn.lineno+1 <= end]
    producer, consumer = block
    names = _unpack(producer)
    if (not names or not isinstance(consumer, (ast.Assign, ast.Return, ast.Expr))
            or any(s.lineno != s.end_lineno for s in block)
            or any(s.lineno-fn.lineno+1 != i for s,i in zip(block,(start,end)))
            or any(not isinstance(s.value, ast.Call) or not isinstance(s.value.func, ast.Name)
                   or sum(isinstance(n, ast.Call) for n in ast.walk(s)) != 1 for s in block)
            or operation_label(consumer.value) != error['operation']):
        return

    calls = _resolve(plan, node, source, tree, fn)
    index, origin = calls[producer.value.func.id]
    dest_index, dest = calls[consumer.value.func.id]
    dependencies = helpers(plan, node, source)
    producing = dependencies[index][1]
    target = dependencies[dest_index][1]
    if any(isinstance(n, (ast.Yield, ast.YieldFrom)) for n in ast.walk(target)):
        return
    params = producing.args
    if not _arguments(producer.value, producing) and (producer.value.args or producer.value.keywords):
        return
    # First real statement requires a fixed-size iterable before any branch.
    stmt = target.body[int(ast.get_docstring(target) is not None)]
    parts = _unpack(stmt)
    if not parts or not isinstance(stmt.value, ast.Name):
        return
    param = stmt.value.id
    arg = _arguments(consumer.value, target).get(param)
    if not isinstance(arg, ast.Name) or names.count(arg.id) != 1:
        return
    position = names.index(arg.id)
    observed = set()
    for log in logs:
        row, = (row for row in log['calls'] if row[1] == start)
        if (('check_ref' in log and log['check_ref'] not in errors)
                or log['executed'][-2:] != [start, end]
                or row[0] != index or row[3] != 'tuple' or len(row[4]) != len(names)
                or len(row[2]) != min(12, len(params.posonlyargs + params.args + params.kwonlyargs))
                or any(c[1] == end for c in log['calls'])):
            return
        observed.add(row[4][position])
    kind, = observed
    if kind not in ('int', 'bool', 'float', 'NoneType'):
        return
    line = stmt.lineno - target.lineno + 1
    message = (f'At line {start}, {origin} returned a tuple. Component {position} (zero-based) '
               f'bound to {arg.id} was {kind}. Line {end} uses it in the call to '
               f'{dest} as {param}. That parameter is unpacked into {len(parts)} items '
               f'at consumer line {line}. Check the component and container passed across this boundary.')
    return dict(producer=origin, consumer=dest, name=arg.id, component=position, observed_type=kind,
                arity=len(parts), producer_line=start, consumer_line=end, unpack_line=line,
                parameter=param, message=message)


def evidence(record, node, plan, source):
    """Return only public names, types and relative locations, or abstain."""
    try:
        result = _diagnose(record, node, plan, source)
        return [result] if result else []
    except (AttributeError, KeyError, IndexError, TypeError, ValueError, SyntaxError,
            RecursionError, OverflowError):
        return []

