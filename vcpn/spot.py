"""Review a verified draft without letting the model choose the write location."""
import ast
import copy
import json
from dataclasses import dataclass

from . import core, diagnostics, navigation
from .repair_observation import covers_selection, preserves_checks


@dataclass(frozen=True)
class Target:
    revision: str
    line: int
    start: int
    end: int
    expression: str


def locate(source, node, record):
    if not record or record['revision'] != core.revision(source):
        return None
    facts = record['facts']
    if not facts or not all(isinstance(f, dict) and f.get('event')=='exception'
                            and diagnostics.valid_fact(f) for f in facts):
        return None
    sites = {(f['line'], f['operation']) for f in facts}
    if len(sites) != 1:
        return None
    line, op = sites.pop()
    _, text, _ = core.find_symbol(source[node['file']].decode(), node['symbol'])
    fn = ast.parse(text).body[0]
    if all(f['type']=='NameError' for f in facts):
        names = {m['name'] for m in record.get('review_marks', [])
                 if m['kind']=='unresolved_name' and m['line']==line}
        hits = [e for stmt in fn.body for e in ast.walk(stmt) if isinstance(e, ast.Name)
                and isinstance(e.ctx, ast.Load) and e.lineno==line and e.id in names]
        if len(hits)!=1:
            return None
        hit=hits[0]
        return Target(record['revision'],line,hit.col_offset,hit.end_col_offset,hit.id)
    if not op:
        return None
    hits = [e for stmt in fn.body for e in ast.walk(stmt)
            if isinstance(e, (ast.Compare, ast.BinOp, ast.UnaryOp, ast.Subscript,
                              ast.Call, ast.Attribute, ast.BoolOp))
            and e.lineno == line == e.end_lineno and isinstance(getattr(e, 'ctx', ast.Load()), ast.Load)
            and diagnostics.operation_label(e) == op]
    if len(hits) != 1:
        return None
    hit = hits[0]
    return Target(record['revision'], line, hit.col_offset, hit.end_col_offset,
                  ast.get_source_segment(text, hit))


def prompt_for(prompt, spot):
    return navigation.ProjectPrompt(prompt + f'\nModify ONLY the expression at function line {spot.line}: '
                            + json.dumps(spot.expression, ensure_ascii=False)
                            + '\nReturn only {"expression":"..."} with its replacement. No statement or declaration.')


def replace(source, node, target, raw):
    if core.revision(source) != target.revision:
        raise core.PatchError('SCOPE: stale spot revision')
    try:
        pairs = json.loads(raw, object_pairs_hook=lambda fields: tuple(fields))
        if not isinstance(pairs, tuple) or len(pairs) != 1 or pairs[0][0] != 'expression':
            raise ValueError()
        expr = pairs[0][1]
        if not isinstance(expr, str) or len(expr.splitlines()) != 1 or '\n' in expr or '\r' in expr:
            raise ValueError()
        repl = ast.parse(expr.strip(), mode='eval').body
    except (ValueError, SyntaxError, TypeError, RecursionError):
        raise core.PatchError('FORMAT: expected one expression') from None
    old = core.find_symbol(source[node['file']].decode(), node['symbol'])[1]
    tree = ast.parse(old)
    lines = old.encode().splitlines(keepends=True)
    row = lines[target.line - 1]
    if row[target.start:target.end] != target.expression.encode():
        raise core.PatchError('SCOPE: stale expression')
    matched = [n for n in ast.walk(tree) if isinstance(n, ast.expr)
               and n.lineno == target.line == n.end_lineno and n.col_offset == target.start
               and n.end_col_offset == target.end]
    if len(matched) != 1:
        raise core.PatchError('SCOPE: ambiguous expression')
    if ast.dump(matched[0]) == ast.dump(repl):
        raise core.PatchError('NO_CHANGE: same expression')

    class Substitute(ast.NodeTransformer):
        def visit(self, item):
            return repl if item is matched[0] else super().visit(item)

    expected = Substitute().visit(tree)
    lines[target.line - 1] = row[:target.start] + b'(' + expr.strip().encode() + b')' + row[target.end:]
    new = b''.join(lines).decode()
    try:
        if ast.dump(ast.parse(new)) != ast.dump(expected):
            raise core.PatchError('SCOPE: edit changed surrounding syntax')
    except SyntaxError:
        raise core.PatchError('SYNTAX: invalid expression in context') from None
    return core.canon({'file': node['file'], 'old': old, 'new': new})


def project_guard(verifier, original, candidate, selectors):
    """Compare all discovered tests, including green tests outside the current DAG prefix."""
    def snapshot(source):
        ok, kind, _ = verifier(source, selectors, True)
        checks = copy.deepcopy(getattr(verifier, 'last_checks', None))
        if (kind not in ('PASS', 'SEMANTIC') or ok != (kind == 'PASS')
                or getattr(verifier, 'last_revision', None) != core.revision(source)
                or not covers_selection(checks, selectors, getattr(verifier, 'last_selections', None))
                or ok != all(status=='P' for group in checks.values() for status in group.values())):
            raise core.VCPNError('Incomplete project review receipt')
        return checks
    before = snapshot(original)
    after = snapshot(candidate)
    return preserves_checks(after, before), before, after
