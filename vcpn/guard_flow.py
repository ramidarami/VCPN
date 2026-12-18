"""Correlate a skipped field update with a helper's public input roles."""
import ast

from . import core, navigation, state_transition
from .call_contracts import helpers
from .component_flow import _arguments
from .diagnostics import valid_fact
from .operation_order import _resolve, _target
from .strategy_trial import Draft


def _pairs(facts, failed):
    """Match both ways. Legacy traces without check ids require unique coverage."""
    paths = [f for f in facts if isinstance(f, dict) and f.get('event') == 'return_path']
    logs = [f for f in facts if isinstance(f, dict) and f.get('event') == 'call_boundaries']
    if not all(valid_fact(f) for f in paths + logs):
        return

    def compatible(p, c):
        return (p['executed'] == c['executed'] and
                ('check_ref' not in p or 'check_ref' not in c or p['check_ref'] == c['check_ref']))

    for path in paths:
        matches = [log for log in logs if compatible(path, log)]
        if 'source_key' not in path or len(matches) != 1:
            continue
        log = matches[0]
        if (sum(compatible(p, log) for p in paths) == 1 and
                all(f.get('check_ref') in failed for f in (path, log) if 'check_ref' in f)):
            yield path, log


def _flag(test):
    if isinstance(test, ast.UnaryOp) and isinstance(test.op, ast.Not):
        test = test.operand
    return test.id if isinstance(test, ast.Name) else None


def _roles(call, helper, types):
    """Only name independent bool inputs used together in an explicit condition."""
    actual = _arguments(call, helper)
    params = helper.args.posonlyargs + helper.args.args + helper.args.kwonlyargs
    if len(types) != min(12, len(params)):
        return
    bools = {p.arg for p, t in zip(params, types) if t == 'bool' and p.arg in actual}
    if len(bools) < 2 or any(isinstance(n, (ast.NamedExpr, ast.Import, ast.ImportFrom,
            ast.Global, ast.Nonlocal, ast.ClassDef, ast.Lambda, ast.AsyncFunctionDef,
            ast.FunctionDef, ast.ExceptHandler, ast.Match)) for n in ast.walk(helper) if n is not helper):
        return
    for branch in helper.body:
        if not isinstance(branch, ast.If) or not isinstance(branch.test, ast.BoolOp):
            continue
        jointly = {_flag(v) for v in branch.test.values}
        if not jointly <= bools or any(isinstance(n, ast.Name) and n.id in jointly
                and not isinstance(n.ctx, ast.Load) and n.lineno <= branch.lineno for n in ast.walk(helper)):
            continue
        for param in sorted(jointly):
            arg = actual[param]
            if not isinstance(arg, ast.Name):
                continue
            others = sorted(k for k in jointly - {param} if ast.dump(actual[k]) != ast.dump(arg)
                            and isinstance(actual[k], (ast.Name, ast.Subscript, ast.Attribute)))
            if others:
                yield arg.id, param, others


def _guarded_updates(fn, output, path, line, flag):
    visited = set(path['executed'])
    for branch in fn.body:
        if not (isinstance(branch, ast.If) and line < branch.lineno < path['line']
                and branch.lineno in visited and _flag(branch.test) == flag
                and branch.test.end_lineno == branch.lineno):
            continue
        if any(isinstance(n, ast.Name) and n.id == flag and not isinstance(n.ctx, ast.Load)
               and n.lineno in visited and line <= n.lineno < branch.lineno for n in ast.walk(fn)):
            break
        body = [s for first in branch.body for s in ast.walk(first) if isinstance(s, ast.stmt)]
        writes = sorted(s.lineno for s in body if _target(s) == output)
        if writes and not any(s.lineno in visited for s in body):
            yield branch.lineno, writes


def _explain(fn, resolved, deps, path, log, transition):
    line = transition.later_line
    stmt, = (s for s in fn.body if s.lineno == line and isinstance(s, ast.Assign))
    call = stmt.value
    if (not isinstance(call, ast.Call) or not isinstance(call.func, ast.Name)
            or stmt.end_lineno != line or sum(isinstance(n, ast.Call) for n in ast.walk(stmt)) != 1):
        return
    idx, name = resolved[call.func.id]
    logged, = (row for row in log['calls'] if row[1] == line)
    if idx != logged[0] or name != transition.helper:
        return
    ret, = (s.value for s in fn.body if isinstance(s, ast.Return) and s.lineno == path['line'])
    output, = (v for k, v in zip(ret.keys, ret.values)
               if isinstance(k, ast.Constant) and k.value == transition.field)
    if not isinstance(output, ast.Name):
        return
    for flag, param, others in _roles(call, deps[idx][1], logged[2]):
        sites = list(_guarded_updates(fn, output.id, path, line, flag))
        if not sites:
            continue
        defs = [n.lineno for n in ast.walk(fn) if _target(n) == flag
                and n.lineno in path['executed'] and n.lineno < line]
        if not defs:
            continue
        guards = [g for g, _ in sites]
        writes = [w for _, locations in sites for w in locations]
        msg = (f"On a failed path {transition.field!r} still comes from line {transition.prior_line}. "
               f"At line {line}, {name} receives {flag} (line {max(defs)}) as {param}. "
               f"Its source tests {param} together with {', '.join(others)}. "
               f"Guard lines {guards} reuse the unchanged input and skip writes at {writes}. "
               "Another write inside the same skipped arm cannot affect this path. "
               "Check which outcomes that input alone cannot distinguish.")
        yield dict(field=transition.field, prior=transition.prior_line, call=line, helper=name,
                   flag=flag, defined=max(defs), parameter=param, controls=others, guards=guards,
                   writes=writes, message=msg)


def evidence(record, node, plan, source):
    """Use one verified failing trajectory at a time. Do not infer branch values."""
    try:
        if (record['binding']['node'] != node['id'] or record.get('outcome', 'SEMANTIC') != 'SEMANTIC'
                or record.get('receipt', record['revision']) != record['revision']
                or record['revision'] != core.revision(source)
                or record['content'].encode() != source[node['file']]):
            return []
        failed = {core.digest(k) for k, v in navigation._active_methods(record['checks'], node).items() if v == 'F'}
        if not failed:
            return []
        pairs = list(_pairs(record['facts'], failed))
        if not pairs:
            return []
        tree = ast.parse(record['content'])
        target, = (n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == node['symbol'])
        if target.decorator_list:
            return []
        fn = ast.parse(core.find_symbol(record['content'], node['symbol'])[1]).body[0]
        if fn.decorator_list or any(isinstance(n, (ast.For, ast.AsyncFor, ast.While, ast.NamedExpr,
                ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Lambda, ast.Import, ast.ImportFrom,
                ast.Global, ast.Nonlocal, ast.Try, ast.Match, ast.With, ast.AsyncWith, ast.comprehension))
                for n in ast.walk(fn) if n is not fn):
            return []
        resolved = _resolve(plan, node, source, tree, fn)
        deps = helpers(plan, node, source)
        results = {}
        for path, log in pairs:
            draft = Draft(source, dict(record, outcome='SEMANTIC', facts=[path, log]))
            t = state_transition.observe({'plan': plan}, node, draft)
            if t:
                for row in _explain(fn, resolved, deps, path, log, t):
                    results[row['message']] = row
        return list(results.values())
    except (AttributeError, IndexError, KeyError, ValueError, TypeError, SyntaxError,
            RecursionError, OverflowError, core.VCPNError):
        return []

