"""Reopen scoped functions together when public transition checks fail."""
import json

from . import core, navigation
from .repair_observation import improves_checks, preserves_checks


def _scope(data, source, receipt, bindings):
    methods = receipt['checks']['methods']
    if receipt.get('outcome') not in (None,'PASS','SEMANTIC'):
        raise core.VCPNError('No usable development verification')
    if receipt['revision'] != core.revision(source) or not bindings.keys() <= methods.keys():
        raise core.VCPNError('Public integration evidence is stale or incomplete')
    planned = {n['id']:n for n in data['plan']['nodes']}
    if not set(bindings.values()) <= planned.keys():
        raise core.VCPNError('Unknown public integration target')
    failed = {target:[] for target in bindings.values()}
    for check,target in sorted(bindings.items()):
        if methods[check] not in ('P','F','E'):
            raise core.VCPNError('Public integration check did not run')
        if methods[check]!='P':
            failed[target].append(check.rsplit('.',1)[-1])
    return {key:(planned[key],checks) for key,checks in failed.items() if checks}


def packet(data, source, receipt, bindings, attempt, issue=None):
    scope = _scope(data, source, receipt, bindings)
    if not scope:
        raise core.VCPNError('No failing public integration check')
    goals = '\n'.join(f"- {key} ({node['file']}::{node['symbol']}): {node['goal']}\n"
                      f"  Failed public checks: {', '.join(checks)}"
                      for key,(node,checks) in scope.items())
    strategy = ('Trace each failed transition across its producing function and its callers. '
                'Preserve the current successful behavior and correct the specific branches.'
                if attempt==1 else
                'Review the failing transitions from their public contracts. Use an implementation '
                'approach distinct from the rejected attempt and preserve the successful branches.')
    failure = f'\nPrior attempt outcome: {issue}.' if issue else ''
    return navigation.ProjectPrompt(
        f'{navigation.project_context(data,source)}\n\nPublic integration evidence:\n{goals}\n'
        f'{strategy}{failure}\n'
        'Make the affected function bodies consistent with each other in one proposal. '
        'Edit only the listed targets. Return only JSON '
        '{"bodies":{"target_id":"indented replacement function body"}}. '
        'Use the exact target IDs above and omit unchanged bodies.')


def _unique(pairs):
    result = {}
    for key,value in pairs:
        if key in result:
            raise ValueError('duplicate key')
        result[key] = value
    return result


def apply(source, scope, raw):
    """Stage the entire response against this revision, or return no change."""
    if not isinstance(raw,str):
        raise core.PatchError('FORMAT: invalid group proposal')
    raw = raw.strip()
    fence = chr(96)*3
    if raw.startswith((fence+'json\n',fence+'\n')) and raw.endswith('\n'+fence):
        raw = raw.split('\n',1)[1][:-4]
    try:
        result = json.loads(raw,object_pairs_hook=_unique)
    except ValueError as error:
        raise core.PatchError('FORMAT: invalid group proposal') from error
    if (not isinstance(result,dict) or result.keys()!={'bodies'}
            or not isinstance(result['bodies'],dict) or not result['bodies']
            or any(not isinstance(body,str) for body in result['bodies'].values())):
        raise core.PatchError('SCOPE: edits exceed confirmed public targets')
    # Resolve against the failing targets only. Do not guess by basename or suffix.
    names = {key:key for key in scope}
    for key,(node,_) in scope.items():
        alias = f"{node['file']}::{node['symbol']}"
        if alias in names:
            raise core.PatchError('SCOPE: ambiguous target')
        names[alias] = key
    edits = {}
    for name,body in result['bodies'].items():
        if name not in names or names[name] in edits:
            raise core.PatchError('SCOPE: unknown or repeated target')
        edits[names[name]] = body
    candidate = source
    limit = core.snapshot_limits()['max_file_bytes']*2
    for key,body in edits.items():
        node = scope[key][0]
        patch,_ = navigation.as_patch(candidate,node,core.canon({'body':body}))
        candidate,_ = core.apply_patch(candidate,node,patch,limit,whole_lines=True)
    return candidate


def repair(data, source, receipt, bindings, send, verify, *, budget=2):
    """Retain only strictly improving public results within the common budget."""
    if type(budget) is not int or not 0<=budget<=2:
        raise ValueError('Invalid integration retry budget')
    events = []
    issued = {core.revision(source)}
    issue = None
    for attempt in range(1,budget+1):
        scope = _scope(data,source,receipt,bindings)
        if not scope:
            break
        prompt = packet(data,source,receipt,bindings,attempt,issue)
        event = dict(attempt=attempt,route='repair_transitions' if attempt==1 else 'rethink_transitions',
                     revision=receipt['revision'],target_ids=list(scope),packet=core.digest(prompt))
        raw = send(prompt,event)
        try:
            candidate = apply(source,scope,raw)
        except core.PatchError as error:
            issue = str(error).split(':',1)[0]
            events.append(dict(event,outcome=issue))
            continue
        revision = core.revision(candidate)
        if revision in issued:
            issue = 'NO_CHANGE'
            events.append(dict(event,outcome=issue,candidate=revision))
            continue
        issued.add(revision)
        current = verify(candidate)
        _scope(data,candidate,current,bindings)
        if improves_checks(current['checks'],receipt['checks']):
            source,receipt = candidate,current
            complete = all(mark=='P' for group in current['checks'].values() for mark in group.values())
            issue = 'PASS' if complete and current.get('outcome','PASS')=='PASS' else 'PUBLIC_PROGRESS'
        else:
            issue = 'NO_PROGRESS' if preserves_checks(current['checks'],receipt['checks']) else 'REGRESSION'
        events.append(dict(event,outcome=issue,candidate=revision,checks=current['checks']))
        if issue=='PASS':
            break
    return source,receipt,events
