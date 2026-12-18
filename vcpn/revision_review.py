"""Public, source-bound evidence for a retry. No candidate execution or scoring."""
import ast
from collections import Counter

from . import core, development, navigation, operation_order, component_flow, guard_flow
from .diagnostics import valid_fact

_INVALID = (AttributeError, KeyError, TypeError, ValueError, SyntaxError, RecursionError, OverflowError)


def _function(source, node):
    fn, = (n for n in ast.parse(source[node['file']]).body
           if isinstance(n, ast.FunctionDef) and n.name == node['symbol'])
    return fn


def _coupled(fn, facts, links):
    """A public check reads both outputs. Never attach a case identity to a line trace."""
    if not links or fn.decorator_list or any(isinstance(n, (ast.Lambda, ast.ClassDef,
            ast.FunctionDef, ast.AsyncFunctionDef, ast.Yield, ast.YieldFrom, ast.NamedExpr))
            for n in ast.walk(fn) if n is not fn):
        return
    offset = fn.lineno - 1
    statements = [n for n in ast.walk(fn) if isinstance(n, ast.stmt)]
    counts = Counter(n.lineno for n in statements)
    for fact in facts:
        if not isinstance(fact, dict) or fact.get('event') != 'return_path' or not valid_fact(fact):
            continue
        visited = {offset + i for i in fact['executed']}
        sites = [n for n in statements if n.lineno in visited]
        returns = [n for n in sites if isinstance(n, ast.Return) and n.lineno == offset + fact['line']]
        if len(returns) != 1 or counts[returns[0].lineno] != 1:
            continue
        value = returns[0].value
        if not isinstance(value, (ast.Tuple, ast.List)) or any(isinstance(n, ast.Starred) for n in value.elts):
            continue
        for group, field, pos, ref in sorted(links):
            if fact.get('check_ref',ref)!=ref:
                continue
            if not 0 <= pos < len(value.elts) or not 0 <= group < len(value.elts):
                continue
            slot = value.elts[pos]
            if not isinstance(slot, ast.Name):
                continue
            writes = [n for n in ast.walk(fn) if isinstance(n, ast.Subscript)
                      and isinstance(n.ctx, (ast.Store, ast.Del)) and isinstance(n.slice, ast.Constant)
                      and n.slice.value == field]
            if any(n.lineno in visited for n in writes):
                continue
            resets = [n for n in sites if isinstance(n, ast.Assign) and len(n.targets) == 1
                      and isinstance(n.targets[0], ast.Name) and n.targets[0].id == slot.id
                      and isinstance(n.value, ast.Constant) and n.value.value is None
                      and counts[n.lineno] == 1 and n.lineno < returns[0].lineno]
            for reset in resets:
                line = reset.lineno - offset
                yield dict(field=field, target=slot.id, line=line, exit=fact['line'],
                           method_bound='check_ref' in fact,
                           message=f"A failed path visits a reset of returned {slot.id} at line {line} "
                                   f"and return at {fact['line']}. No visited line directly writes subscript "
                                   f"{field!r}. Check both outputs, including aliases and helper updates.")


def analyse(record, node, plan, source):
    """Structural leads only. A predicate on a visited line need not have run."""
    empty = dict(reads=[], orders=[], coupled=[], guards=[], components=[])
    try:
        if (record.get('outcome', 'SEMANTIC') != 'SEMANTIC'
                or record['binding']['node'] != node['id']
                or record.get('receipt',record['revision']) != record['revision']
                or record['revision'] != core.revision(source)
                or record['content'].encode() != source[node['file']]
                or not navigation.active_check_names(record['checks'], node)[0]):
            return empty
        links = set()
        reads = development.nested_observations(record, node, source, links=links)
        refs = {core.digest(k) for k,m in navigation._active_methods(record['checks'],node).items()
                if m in ('F','E')}
        original = record
        record = dict(record,facts=[f for f in record['facts'] if not isinstance(f,dict)
                                    or 'check_ref' not in f or f['check_ref'] in refs])
        orders = operation_order.evidence(record, node, plan, source)
        paired = {row['message']: row for row in _coupled(_function(source, node), record['facts'], links)}
        return dict(reads=reads, orders=orders, coupled=list(paired.values()),
                    guards=guard_flow.evidence(original,node,plan,source),
                    components=component_flow.evidence(original,node,plan,source))
    except _INVALID:
        return empty


def _verified(status, binding, rev):
    return status.get('verified_candidates', {}).get(core.digest(core.canon([binding, rev]))) == 'SEMANTIC'


def _visible_conditions(fn):
    for n in ast.walk(fn):
        if isinstance(n, (ast.If, ast.While, ast.IfExp, ast.Assert)):
            yield n.test
        elif isinstance(n, ast.comprehension):
            yield from n.ifs


def _changes(rows, new_rows, other):
    # Report only a specific moved relation or the absence of a literal in
    # explicit guards. Mere absence of trace coverage proves neither.
    for r in rows:
        field = r['field']
        if not isinstance(field, str) or not field.isidentifier():
            continue
        positions = {s['stage'] for s in new_rows
                     if (s['helper'],s['field']) == (r['helper'],field)}
        if r['stage'] in positions:
            continue
        if len(positions) == 1:
            yield (field, r['stage'], next(iter(positions)))
        elif not any(isinstance(n, ast.Constant) and n.value == field
                     for test in _visible_conditions(other) for n in ast.walk(test)):
            yield (field, r['stage'], 'absent')


def remember(status, binding, node, plan, held, candidate, checks, facts):
    """Only comparable verified public outcomes. Do not save the rejected trace or draft."""
    status.pop('repair_experience', None)
    try:
        rev = core.revision(candidate)
        anchor = held['revision']
        original = {**candidate, node['file']: held['content'].encode()}
        if (anchor == rev or held['binding'] != binding or binding['node'] != node['id']
                or anchor != core.revision(original)
                or not all(_verified(status, binding, r) for r in (anchor,rev))
                or any(checks[k].keys()!=held['checks'][k].keys() for k in ('methods','subtests'))):
            return
        before = navigation._active_methods(held['checks'],node)
        after = navigation._active_methods(checks,node)
        names = Counter(key.rsplit('.',1)[-1] for key in before)
        if before.keys()!=after.keys():
            return
        def transition(old, new):
            return sorted(key.rsplit('.',1)[-1] for key in before
                          if before[key] in old and after[key] in new
                          and names[key.rsplit('.',1)[-1]] == 1 and key.rsplit('.',1)[-1].isidentifier()
                          and key.rsplit('.',1)[-1].isascii())
        lost, gained = transition('P','FE'), transition('FE','P')
        if not lost:
            return
        rejected = dict(content=candidate[node['file']].decode(), revision=rev,
                        checks=checks, facts=facts, binding=binding)
        rows = operation_order.evidence(held,node,plan,original)
        later = operation_order.evidence(rejected,node,plan,candidate)
        changes = sorted(set(_changes(rows,later,_function(candidate,node))))
        data = dict(binding=core.digest(core.canon(binding)), anchor=anchor, other=rev,
                    lost=lost, gained=gained, still_failed=transition('FE','FE'),
                    changes=[list(row) for row in changes])
        status['repair_experience'] = dict(data, seal=core.digest(core.canon(data)))
        return data
    except _INVALID:
        return


def recall(status, binding, record):
    try:
        data = dict(status['repair_experience'])
        if (data.pop('seal') != core.digest(core.canon(data))
                or data['binding'] != core.digest(core.canon(binding))
                or record['binding'] != binding or record['revision'] != data['anchor']
                or not all(_verified(status,binding,data[k]) for k in ('anchor','other'))):
            return
        return data
    except _INVALID:
        return


def lessons(record, node, plan, committed):
    """Public roles only. No old statements, line numbers or local bindings."""
    source = {**committed, node['file']: record['content'].encode()}
    review = analyse(record, node, plan, source)
    result = set()
    for row in review['guards']:
        result.add(f"Earlier failed path: a write to {row['field']!r} was skipped by a guard on "
                   f"the pre-call input {row['parameter']} of {row['helper']}. That helper also "
                   f"tests {', '.join(row['controls'])}. Check the output across those outcomes "
                   "instead of adding another write behind the same guard.")
    for row in review['components']:
        result.add(f"Earlier failed path: a scalar component from {row['producer']} reached "
                   f"{row['consumer']} as {row['parameter']}, which the consumer unpacks. "
                   "Verify the value shape at the call boundary.")
    return result


def render(review, experience, repeated):
    result = [r['message'] for k in ('orders','coupled','guards','components') for r in review.get(k,())]
    if any(r['stage']=='after' for r in review['orders']):
        result.append('Check whether the helper discards alternatives before all required conditions '
                      'are applied. Preserve each condition when reconsidering the order.')
    if experience:
        result.append('Rejected alternative lost: '+', '.join(experience['lost'])+
                      '. Gained: '+(', '.join(experience['gained']) or 'none')+'.')
        if experience['still_failed']:
            result.append('Failed in both drafts: '+', '.join(experience['still_failed'])+'.')
        for field, old, new in experience['changes']:
            detail = ('no longer appears as a literal in its explicit conditions' if new=='absent'
                      else f'appears {new} the helper instead of {old}')
            result.append(f'In the rejected draft {field!r} {detail}. Check the retained constraints.')
    if repeated:
        result.append('The last retry repeated a failed implementation structure. Change a relevant '
                      'operation or state transition, preserving passing checks.')
    return list(dict.fromkeys(result))

