"""Generate single-site edits only on the failing return path or its producers."""
import ast
from collections import Counter
from copy import copy
import re

from . import core
from .diagnostics import valid_fact
from .edit_policy import POLICY
from .verified_repair import _replace


OPERATORS = {
    '<': ast.Lt, '<=': ast.LtE, '>': ast.Gt, '>=': ast.GtE,
    '==': ast.Eq, '!=': ast.NotEq, '+': ast.Add, '-': ast.Sub,
    '*': ast.Mult, '//': ast.FloorDiv, '%': ast.Mod,
    'and': ast.And, 'or': ast.Or,
}
TOKENS = {operator: token for token, operator in OPERATORS.items()}


def _targets(facts):
    """Line numbers are relative to the exact function under test."""
    exits, branches, executed = set(), set(), set()
    for fact in facts:
        if not isinstance(fact, str):
            continue
        if match := re.match(r'Failing path exited at function line ([1-9]\d*) ', fact):
            exits.add(int(match[1]))
            if split := re.search(r'Path split after function line ([1-9]\d*):', fact):
                branches.add(int(split[1]))
        elif match := re.fullmatch(r'Failed execution lines ([\d,]+)\.', fact):
            executed.update(map(int, match[1].split(',')))
    return exits, branches, executed


def _paths(facts):
    # New receipts bind producers to the particular failing execution. Text parsing
    # is retained only for archived observations without a structured path.
    paths = [f for f in facts if isinstance(f, dict) and f.get('event') == 'return_path']
    if not paths:
        yield _targets(facts)
        return
    for path in paths:
        if valid_fact(path):
            yield {path['line']}, {path['branch']} if path['branch'] else set(), set(path['executed'])


def _expressions(function, facts):
    yielded = set()
    for exits, branches, executed in _paths(facts):
        for expr in _reachable(function, exits, branches, executed):
            if expr not in yielded:
                yielded.add(expr)
                yield expr


def _reachable(function, exits, branches, executed):
    if not exits:
        return
    # A local with several definitions has no unique producer. Never guess at a reaching definition.
    nodes = list(ast.walk(function))
    writes = Counter(part.id for part in nodes if isinstance(part, ast.Name) and isinstance(part.ctx, ast.Store))
    producers = {}
    pending = []
    for part in nodes:
        if isinstance(part, ast.Return) and part.lineno in exits and part.value is not None:
            pending.append((part.value, part.lineno))
        if isinstance(part, ast.If) and part.lineno in branches:
            pending.append((part.test, part.lineno))
        if (isinstance(part, ast.Assign) and part.lineno in executed and len(part.targets) == 1
                and isinstance(part.targets[0], ast.Name) and writes[part.targets[0].id] == 1):
            producers[part.targets[0].id] = part
    visited = set()
    while pending:
        root, site = pending.pop()
        if root in visited:
            continue
        visited.add(root)
        for part in ast.walk(root):
            if isinstance(part, ast.Name) and part.id in producers:
                binding = producers[part.id]
                if binding.lineno < site:
                    pending.append((binding.value, binding.lineno))
        yield root


def _scalar_expression(root):
    for part in ast.walk(root):
        if isinstance(part, ast.Constant) and type(part.value) not in (int, bool):
            return False
        if isinstance(part, ast.Call):
            if (not isinstance(part.func, ast.Name) or part.func.id not in ('min', 'max')
                    or len(part.args) != 2 or part.keywords):
                return False
        elif not isinstance(part, (ast.BinOp, ast.BoolOp, ast.Compare, ast.UnaryOp, ast.IfExp,
                                   ast.Name, ast.Load, ast.Constant, ast.operator, ast.unaryop,
                                   ast.boolop, ast.cmpop)):
            return False
    return True


def _alternatives(part, missing, reads, shadowed):
    if isinstance(part, ast.Name):
        if missing and reads[part.id] > 1:
            yield 'unused_parameter', missing
        return
    if isinstance(part, ast.Call):
        if not shadowed:
            replacement, = POLICY['operations'][part.func.id]
            revised = copy(part)
            revised.func = ast.Name(id=replacement, ctx=ast.Load())
            yield 'extremum', ast.unparse(revised)
        return
    if isinstance(part, ast.Compare) and len(part.ops) == 1:
        operator = part.ops[0]
    elif isinstance(part, ast.BinOp) or isinstance(part, ast.BoolOp) and len(part.values) == 2:
        operator = part.op
    else:
        return
    token = TOKENS.get(type(operator))
    for alternative in POLICY['operations'].get(token, ()):
        changed = copy(part)
        if isinstance(part, ast.Compare):
            changed.ops = [OPERATORS[alternative]()]
        else:
            changed.op = OPERATORS[alternative]()
        yield 'operator', '(' + ast.unparse(changed) + ')'


def proposals(source, node, facts):
    """Use declared parameters and observed execution, never examples or hidden labels."""
    text = source[node['file']].decode('utf-8')
    _, body, _ = core.find_symbol(text, node['symbol'])
    function, = ast.parse(body).body
    if not node.get('tests') or not isinstance(function, ast.FunctionDef):
        return
    # Avoid scope capture, changing loop progression and arguments with unknown binding.
    excluded = (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda, ast.comprehension,
                ast.While, ast.For, ast.AsyncFor, ast.NamedExpr, ast.Global, ast.Nonlocal,
                ast.Match, ast.ExceptHandler, ast.Import, ast.ImportFrom, ast.Delete)
    if any(isinstance(item, excluded) and item is not function for item in ast.walk(function)):
        return
    args = function.args
    parameters = {arg.arg for arg in args.posonlyargs + args.args + args.kwonlyargs}
    statements = [part for stmt in function.body for part in ast.walk(stmt)]
    reads = Counter(item.id for item in statements if isinstance(item, ast.Name) and isinstance(item.ctx, ast.Load))
    writes = {item.id for item in statements if isinstance(item, ast.Name) and isinstance(item.ctx, ast.Store)}
    if args.vararg or args.kwarg or writes & parameters:
        return
    callees = {item.func for item in statements if isinstance(item, ast.Call)}
    unused = parameters - reads.keys()
    missing = next(iter(unused)) if len(unused) == 1 else None
    module = ast.parse(text)
    shadowed = bool({'min', 'max'} & parameters) or any(
        isinstance(part, ast.Name) and isinstance(part.ctx, (ast.Store, ast.Del)) and part.id in ('min', 'max')
        or isinstance(part, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.ExceptHandler,
                             ast.MatchAs, ast.MatchStar)) and part.name in ('min','max')
        or isinstance(part, ast.MatchMapping) and part.rest in ('min', 'max')
        or isinstance(part, ast.alias) and (part.asname or part.name.split('.')[0]) in ('min','max','*')
        for part in ast.walk(module))
    for root in _expressions(function, facts):
        if not _scalar_expression(root) or shadowed and any(isinstance(p, ast.Call) for p in ast.walk(root)):
            continue
        for part in ast.walk(root):
            if part in callees:
                continue
            if not isinstance(part, (ast.BinOp, ast.BoolOp, ast.Compare, ast.Call, ast.Name)):
                continue
            if part.lineno != part.end_lineno:
                continue
            replacement_arg = missing if isinstance(part, ast.Name) and part.id in parameters else None
            for rule, replacement in _alternatives(part, replacement_arg, reads, shadowed):
                fixed = _replace(body, [(part, replacement)])
                if fixed is not None:
                    yield rule, part.lineno, part.col_offset, fixed
