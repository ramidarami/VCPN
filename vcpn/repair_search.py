"""Revision-bound search. Only the verifier may establish a successful edit."""
import ast
import re
from dataclasses import dataclass

from . import core, navigation
from .edit_policy import POLICY
from .path_edits import proposals
from .repair_observation import passing_checks
from .verified_repair import correction_receipt, propose


@dataclass
class Draft:
    source: dict
    checks: dict
    facts: tuple
    log: str
    delta: int
    rule: str = ''


def _body(source, node):
    return core.find_symbol(source[node['file']].decode(), node['symbol'])[1]


def _identity(body):
    # Ignore parenthesis and formatting changes, retain the entire function structure.
    return core.digest(ast.dump(ast.parse(body)))


def _isolate_inputs(draft, node):
    """Only propose a defensive copy after a witnessed public mutation, never from name patterns."""
    from .properties import probes
    readonly = {key for key, _, _, spec in probes([node]) if spec['kind'] == 'readonly'}
    failed = {key for key, status in draft.checks['methods'].items() if status != 'P'}
    if (not failed or not failed <= readonly or any(draft.checks['methods'][k] != 'F' for k in failed)
            or any(mark != 'P' for mark in draft.checks['subtests'].values())):
        return
    text = _body(draft.source, node)
    fn = ast.parse(text).body[0]
    args = fn.args
    names = [arg.arg for arg in args.posonlyargs + args.args]
    if (not names or args.vararg or args.kwarg or args.kwonlyargs or '_vcpn_copy' in text
            or 'copy.py' in draft.source or 'copy/__init__.py' in draft.source):
        return
    statements = fn.body[int(ast.get_docstring(fn) is not None):]
    if not statements:
        return
    first = statements[0]
    lines = text.splitlines(keepends=True)
    offset = min([first.lineno] + [d.lineno for d in getattr(first, 'decorator_list', [])]) - 1
    indent = lines[offset][:len(lines[offset])-len(lines[offset].lstrip())]
    if not indent or (first.lineno == fn.body[0].lineno and first is not fn.body[0]):
        return
    sep = '\r\n' if lines[offset].endswith('\r\n') else '\n'
    pack = '(' + ', '.join(names) + ',)'
    lines[offset:offset] = [indent + 'from copy import deepcopy as _vcpn_copy' + sep,
                            indent + pack + ' = _vcpn_copy(' + pack + ')' + sep]
    yield 'isolate_inputs', None, None, ''.join(lines)


def _named_result(draft, node):
    """Only rewrap a single unambiguous exit after a witnessed public shape failure."""
    from .properties import probes
    specs = [(key, spec['fields']) for key, _, _, spec in probes([node])
             if spec['kind']=='mapping_keys']
    witnesses = [f for f in draft.facts if isinstance(f,dict) and f.get('event')=='consumer_index']
    if specs and any(draft.checks['methods'].get(k)!='F' or fields!=specs[0][1]
                     for k, fields in specs):
        return
    if not specs and len(witnesses)!=1:
        return
    text = _body(draft.source, node)
    fn = ast.parse(text).body[0]
    if (not isinstance(fn,ast.FunctionDef) or fn.decorator_list or
            any(isinstance(n,(ast.Yield,ast.YieldFrom,ast.ClassDef,ast.AsyncFunctionDef)) or
                (isinstance(n,ast.FunctionDef) and n is not fn) for n in ast.walk(fn))):
        return
    exits = [n for n in ast.walk(fn) if isinstance(n,ast.Return)]
    if len(exits)!=1 or exits[0] is not fn.body[-1]:
        return
    value = exits[0].value
    if not isinstance(value,(ast.Tuple,ast.List)) or not all(isinstance(n,ast.Name) for n in value.elts):
        return
    names = [n.id for n in value.elts]
    if not names or len(set(names))!=len(names) or value.lineno!=value.end_lineno:
        return
    rule = 'public_result_mapping'
    if specs:
        if names!=specs[0][1]:
            return
    else:
        # Hypothesize keys from the implementation and public goal only.
        # Explicit return annotations, conflicting goals or ambiguous exits abstain.
        from .diagnostics import valid_fact
        evidence = witnesses[0]
        declared = set(re.findall(r'\b\w+\b',node['goal']))
        if (fn.returns is not None or not valid_fact(evidence)
                or evidence['line']!=exits[0].lineno
                or evidence['container']!=type(value).__name__.lower()
                or not set(names)<=declared or {'tuple','list'} & {v.lower() for v in declared}
                or 'E' not in draft.checks['methods'].values()):
            return
        rule = 'observed_consumer_mapping'
    # AST column offsets are UTF-8 byte offsets. Leave surrounding text untouched.
    lines = text.encode().splitlines(keepends=True)
    line = lines[value.lineno-1]
    change = '{' + ', '.join(repr(name)+': '+name for name in names) + '}'
    lines[value.lineno-1] = line[:value.col_offset] + change.encode() + line[value.end_col_offset:]
    yield rule, value.lineno, value.col_offset, b''.join(lines).decode()


def _edits(draft, node, policy, public=()):
    if policy == 'navigate':
        # No speculative algorithm rewrites. Only an observed missing stdlib binding.
        from .verified_repair import missing_import
        fix = missing_import(draft.source, node, draft.facts, public=public)
        if fix:
            yield fix[0], None, None, fix[1]
        return
    if policy == 'adaptive':
        yield from _named_result(draft, node)
    if policy == 'adaptive' and node.get('properties'):
        yield from _isolate_inputs(draft, node)
    if policy == 'shadow':
        screens = [f for f in draft.facts if isinstance(f,dict) and f.get('event') == 'shadow']
        if screens:
            from .projection import screened_edits
            if len(screens) == 1:
                yield from screened_edits(draft.source, node, screens[0])
            return
    # Keep competing structural sites visible, including repeats of the same rule.
    found = False
    groups = [draft.facts]
    # Adaptive edits use the whole observation. A second hypothesis must have
    # fresh evidence from the newly verified revision, never a stale subset.
    if policy != 'adaptive' and len(draft.facts) > 1:
        groups.extend((fact,) for fact in draft.facts)
    for group in groups:
        repair = propose(draft.source, node, group)
        if repair:
            found = True
            yield repair[0], None, None, repair[1]
    if not found and policy == 'legacy':
        yield from proposals(draft.source, node, draft.facts)


def _exceptions(facts):
    # An inserted statement changes line numbers even when the same operation fails.
    return {(f.get('type'), f.get('operation'), tuple(f.get('operand_types', ())))
            for f in facts if isinstance(f, dict) and f.get('event') == 'exception'}


def _signals(facts):
    """Stable kind and operation, never concrete values or shifting line numbers."""
    from .diagnostics import valid_fact
    return {tuple(f.split()[:3]) for f in facts if isinstance(f, str)
            and ' observation ' in f and valid_fact(f)}


def coverage_floor(status, binding, checks):
    """Remember required IDs and any pass, separately from the editable retry draft."""
    key = core.digest(core.canon(binding))
    record = status.get('repair_contract')
    if not record or record['binding'] != key:
        record = {'binding':key, 'checks':{'methods':{}, 'subtests':{}}}
        status['repair_contract'] = record
    floor = record['checks']
    if checks is None:
        return floor
    for group in floor:
        for test, mark in checks[group].items():
            if floor[group].get(test) != 'P':
                floor[group][test] = mark
    return floor


def covers_floor(checks, floor):
    return (passing_checks(floor) <= passing_checks(checks)
            and all(floor[g].keys() <= checks[g].keys() for g in floor))


def _merge_blocks(base, left, right):
    """Select non-overlapping replacements against the committed text, or abstain."""
    from difflib import SequenceMatcher
    def boundaries(lines):
        # A hunk may include a complete compound statement, never part of its
        # header, a multiline literal, or a continued expression.
        tree = ast.parse(''.join(lines))
        return {s.lineno-1 for s in ast.walk(tree) if isinstance(s,ast.stmt)} | {len(lines)}
    anchors = boundaries(base)
    changes = []
    for lines in (left,right):
        points = boundaries(lines)
        for tag,i,j,k,l in SequenceMatcher(None,base,lines,autojunk=False).get_opcodes():
            if tag == 'equal':
                continue
            if i not in anchors or j not in anchors or k not in points or l not in points or i==0:
                return
            change = (i,j,lines[k:l])
            if change not in changes:
                changes.append(change)
    changes.sort(key=lambda c:c[:2])
    for (a,b,_),(c,d,_) in zip(changes,changes[1:]):
        if c<b or c==a or c==b and (a==b or c==d):
            return
    merged = list(base)
    for i,j,replacement in reversed(changes):
        merged[i:j] = replacement
    if merged!=left and merged!=right and merged!=base:
        yield 'complementary_edits',None,None,''.join(merged)


def _combine(original, node, binding, prior, current, ceiling, whole_lines):
    """Propose one merge of complementary edits. Never invent a line or use a test value."""
    if not prior or prior.get('binding') != binding or binding.get('base') != core.revision(original):
        return
    old, new = prior['checks'], current.checks
    for group in ('methods','subtests'):
        if old[group].keys()!=new[group].keys() or any(
                status not in ('P','F','E') for receipt in (old,new) for status in receipt[group].values()):
            return
    a, b = passing_checks(old), passing_checks(new)
    if not (a-b and b-a):
        return
    try:
        source = core.restore_partial(original,node,prior,ceiling,whole_lines)
    except (core.PatchError,KeyError,ValueError,SyntaxError):
        return
    base, left, right = (_body(src,node).splitlines(keepends=True)
                         for src in (original,source,current.source))
    # An error may mean the other draft supplied a missing guard. Use only
    # disjoint base-anchored hunks here, never infer line ownership from it.
    if len(left)!=len(right) or any('E' in marks.values() for r in (old,new) for marks in r.values()):
        yield from _merge_blocks(base,left,right)
        return
    # Reject line splices through multiline literals, expressions or comments.
    def statement_starts(lines):
        return {item.lineno for item in ast.walk(ast.parse(''.join(lines))) if isinstance(item,ast.stmt)}
    aligned = statement_starts(left) & statement_starts(right)
    # An exact base line resolves a one-sided change. With no common line
    # (e.g. an empty starter), require opposite failing paths as evidence.
    def failed_lines(facts):
        from .diagnostics import valid_fact
        producers = {f['producer'] for f in facts if isinstance(f,dict)
                     and f.get('event')=='return_origin' and valid_fact(f)}
        if producers:
            return producers
        return {line for fact in facts if isinstance(fact,dict) and fact.get('event')=='return_path'
                and valid_fact(fact) for line in fact['executed']}
    bad_left, bad_right = failed_lines(prior['facts']), failed_lines(current.facts)
    merged, sides = [], set()
    for i,(l,r) in enumerate(zip(left,right),1):
        if l==r:
            merged.append(l)
            continue
        if i not in aligned or l[:len(l)-len(l.lstrip())] != r[:len(r)-len(r.lstrip())]:
            return
        if len(base)==len(left) and base[i-1] in (l,r):
            side = int(l==base[i-1])
        elif (i in bad_left) != (i in bad_right):
            side = int(i in bad_left)
        else:
            return
        merged.append((l,r)[side])
        sides.add(side)
    if len(sides)==2:
        yield 'complementary_edits', None, None, ''.join(merged)


def _batch(base, node, original, scope, ceiling, whole_lines, limits, seen, remaining, policy,
           public=(), complement=()):
    old = _body(original, node)
    options = {}
    for rule, line, column, fixed in complement or _edits(base, node, policy, public):
        try:
            identity = _identity(fixed)
        except (SyntaxError, ValueError, RecursionError):
            return {}, 'malformed_hypothesis'
        if identity in seen or identity in options:
            continue
        patch = core.canon({'file': node['file'], 'old': old, 'new': fixed})
        try:
            source, delta = core.apply_patch(original, node, patch, scope, ceiling, whole_lines=whole_lines)
        except core.PatchError:
            return {}, 'scope'
        if (len(source[node['file']]) > limits['max_file_bytes']
                or sum(map(len, source.values())) > limits['max_bytes']):
            return {}, 'snapshot_capacity'
        options[identity] = (rule, line, column, source, delta)
        if len(options) > remaining:
            return {}, 'incomplete_search'
    return options, 'exhausted' if not options else None


def search(*, state, data, node, binding, original, draft, verifier, held, scope, ceiling,
           whole_lines, remaining_attempts, committed=frozenset(), progress=None):
    """Only a full pass may be returned. Partial progress is separate retry evidence."""
    status = data['nodes'][node['id']]
    key = core.digest(core.canon(binding))
    ledger = status.setdefault('repair_search', {})
    if ledger.get('binding') != key:
        ledger.clear()
        ledger.update(binding=key, used=0)
    # Earlier searches might have had ambiguous winners. Never remove one from a new contest.
    seen = set()
    if getattr(verifier, 'last_revision', None) != core.revision(draft.source):
        raise core.VCPNError('Correction request has stale evidence')

    def emit(kind, **fields):
        state.save(data, 'VERIFIED_REPAIR_' + kind, {
            'node': node['id'], 'remaining_attempts': remaining_attempts,
            'verification_trials': ledger['used'], **fields,
        })

    policy = binding.get('repair_policy', 'legacy')
    public = (tuple(path for path in navigation.context_files(data) if path != node['file'])
              if policy == 'navigate' else ())
    if policy == 'shadow':
        for fact in draft.facts:
            if isinstance(fact, dict) and fact.get('event') == 'shadow':
                emit('SCREEN', reason=fact['reason'], considered=fact['work'],
                     survivors=len(fact['selected']), base=core.revision(draft.source))
    base = draft
    while True:
        base_revision = core.revision(base.source)
        identity = _identity(_body(base.source, node))
        seen.add(identity)
        remaining = POLICY['max_trials'] - ledger['used']
        if remaining <= 0:
            emit('ABSTAINED', reason='verification_budget', base=base_revision)
            return None
        complement = ()
        if policy=='navigate' and base is draft:
            prior = status.get('partial_candidate')
            complement = tuple(_combine(original,node,binding,prior,draft,ceiling,whole_lines))
            if complement:
                emit('COMPLEMENT', base=base_revision, retained_revision=prior['revision'])
        options, stop = _batch(base, node, original, scope, ceiling, whole_lines,
                               data['snapshot_limits'], seen, remaining, policy, public, complement)
        if stop:
            emit('ABSTAINED', reason=stop, base=base_revision)
            return None
        choices = []
        failed = {(g, name) for g, group in base.checks.items()
                  for name, mark in group.items() if mark in ('E', 'F')}
        for signature, (rule, line, column, source, delta) in options.items():
            revision = core.revision(source)
            ledger['used'] += 1
            seen.add(signature)
            emit('TRIAL', rule=rule, base=base_revision, candidate_revision=revision,
                 line=line, column=column)
            verifier.trace_target = navigation.trace_target(data['plan'], node)
            old_feedback = getattr(verifier,'development_feedback',False)
            if policy == 'navigate':
                verifier.trace_target = navigation.navigate_target(data['plan'],node,source)
                verifier.development_feedback = True
            prior_receipt = getattr(verifier, 'last_checks', None)
            prior_revision = getattr(verifier, 'last_revision', None)
            try:
                outcome, checks, log = correction_receipt(
                    verifier, source, binding['tests'], binding['full'], base.checks, held)
                attested = getattr(verifier, 'last_revision', None)
            except (core.VCPNError, OSError):
                outcome, attested = 'INFRA', None
            finally:
                verifier.trace_target = None
                if policy == 'navigate':
                    verifier.development_feedback = old_feedback
            if outcome == 'INFRA':
                # A conflicting receipt is an integrity failure, not an unavailable probe.
                observed = getattr(verifier, 'last_checks', None)
                unchanged = attested == prior_revision and observed is prior_receipt
                if attested is not None and attested != revision and observed and not unchanged:
                    emit('DECLINED', rule=rule, reason='STALE', candidate_revision=revision)
                    raise core.VCPNError('Structural repair receipt belongs to another revision')
                emit('ABSTAINED', rule=rule, reason='infra', candidate_revision=revision)
                return None
            if outcome == 'PASS' and committed and not committed <= core._pass_ids(checks):
                outcome = 'REGRESSION'
            visits = getattr(verifier, 'last_visits', None)
            if visits is not None and attested == revision:
                state.save(data, 'PATH_OBSERVATION', {'node':node['id'], 'candidate_revision':revision,
                                                     'visits': visits, 'correction':rule})
            if outcome not in ('PASS', 'SEMANTIC'):
                emit('DECLINED', rule=rule, reason=outcome, candidate_revision=revision)
                continue
            facts = tuple(getattr(verifier, 'last_facts', ()))
            if policy == 'navigate':
                from .diagnostics import valid_fact
                facts = tuple(f for f in facts if valid_fact(f))
            gain = len(passing_checks(checks) & failed)
            if outcome == 'SEMANTIC':
                if rule in ('shadow_edit','complementary_edits'):
                    emit('DECLINED', rule=rule, reason='unverified', candidate_revision=revision)
                    continue
                # A typed repair may expose a second error without gaining a test yet.
                progressed = (line is None and bool(facts)
                              and bool(_exceptions(base.facts) - _exceptions(facts)))
                if policy == 'navigate':
                    progressed = navigation.reached_assertion(checks,base.checks)
                    if any(mark=='E' and base.checks[group].get(test)!='E'
                           for group,rows in checks.items() for test,mark in rows.items()):
                        emit('DECLINED', rule=rule, reason='new_exception', candidate_revision=revision)
                        continue
                if policy=='adaptive' and not progressed:
                    # Probe a next step only while a strict subset of observable
                    # faults remains. This does not grant a pass or edit the source.
                    signals = _signals(facts)
                    progressed = bool(signals and signals < _signals(base.facts)
                                      and not _exceptions(facts))
                if not gain and not progressed:
                    emit('DECLINED', rule=rule, reason='no_gain', candidate_revision=revision)
                    continue
            candidate = Draft(source, checks, facts, log, delta, rule)
            # Every complete pass has the same rank. Extra conditional checks never break ties.
            choices.append(((True, 0) if outcome == 'PASS' else (False, gain), candidate))
            emit('EVALUATED', rule=rule, outcome=outcome, gained=gain, candidate_revision=revision)
        if not choices:
            emit('ABSTAINED', reason='no_gain', base=base_revision)
            return None
        score = max(rank for rank, candidate in choices)
        winners = [candidate for rank, candidate in choices if rank == score]
        if len(winners) != 1:
            emit('ABSTAINED', reason='ambiguous', base=base_revision)
            return None
        base = winners[0]
        if score[0]:
            emit('ACCEPTED', rule=base.rule, revision=core.revision(base.source))
            return base
        if (policy=='navigate' and progress is not None and committed <= core._pass_ids(base.checks)
                and getattr(verifier,'last_revision',None)==core.revision(base.source)):
            # The next trial can overwrite the verifier. Snapshot this receipt now.
            progress.append((base,list(getattr(verifier,'last_development',()))))
        emit('PARTIAL', rule=base.rule, revision=core.revision(base.source))
