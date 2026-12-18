"""Public repair guidance shared by the navigator and paired replay."""
from dataclasses import dataclass

from . import core, navigation
from .interfaces import orientation
from .repair_observation import improves_checks, preserves_checks
from .state_transition import observe


@dataclass(frozen=True)
class Draft:
    source: dict
    receipt: dict

    def __post_init__(self):
        if self.receipt.get('revision')!=core.revision(self.source):
            raise core.VCPNError('Strategy trial requires a receipt for the exact source')
        if self.receipt.get('outcome') not in ('PASS','SEMANTIC'):
            raise core.VCPNError('No verified behavior for this draft')

    def evidence(self,node):
        return dict(revision=self.receipt['revision'],content=self.source[node['file']].decode(),
                    checks=self.receipt['checks'],facts=self.receipt.get('facts',[]),
                    development=self.receipt.get('development',[]))


def fresh_context(data, node, committed, record, transition=None):
    """No line references or draft text when the edit starts from committed code."""
    failed,passed=navigation.active_check_names(record['checks'],node)
    guidance = orientation(data,node,committed)
    guidance += ('\nImplement from the public contract using a different approach. '
                 'Derive the required result and invariants before choosing the implementation. '
                 'For each helper, verify the current inputs, outputs, and state transitions. '
                 'Check all cases before emitting only the body.')
    if failed:
        guidance += '\nPreviously failing public checks: '+', '.join(failed)
    if passed:
        guidance += '\nPreserve previously passing public checks: '+', '.join(passed)
    if record.get('development'):
        guidance += '\nPrior public failure evidence: '+'\n'.join(record['development'])
    if transition is not None:
        guidance += '\n'+transition.fresh_guidance()
    return guidance


def first_repair(data,node,committed,edited,record):
    """Prefer a witnessed state discrepancy. Re-plan only unlocalized helper failures."""
    if navigation.diagnostic_kind(record)!='behavior' or not node.get('depends'):
        return None
    draft=Draft(edited,dict(record,outcome='SEMANTIC'))
    failed,_=navigation.active_check_names(record['checks'],node)
    if not failed:
        return None
    transition=observe(data,node,draft)
    if transition:
        _,body,_=core.find_symbol(edited[node['file']].decode(),node['symbol'])
        return 'reconcile_transition',transition.guidance(body.splitlines())
    from .call_contracts import observed_helpers
    from .diagnostics import valid_fact
    flow=navigation.field_flow(record,node)
    boundaries=[f for f in record['facts'] if isinstance(f,dict)
                and f.get('event')=='call_boundaries' and valid_fact(f)]
    if len(boundaries)>1:
        return None
    paths=[f for f in record['facts'] if isinstance(f,dict)
           and f.get('event')=='return_path' and valid_fact(f)]
    direct=flow and any(c[1] in flow['lines'] for f in boundaries for p in paths
                        if f['executed']==p['executed'] and f.get('check_ref',p.get('check_ref'))==p.get('check_ref')
                        for c in f['calls'])
    if not direct and observed_helpers(record,node,data['plan'],edited):
        return 'new_implementation',fresh_context(data,node,committed,record)
    return None


def prompt_for(data,node,committed,retained,alternative,mode,attempt,issue,transition=None):
    if mode=='D' and attempt==1 and transition is not None:
        visible = {key:retained.source[key] for key in navigation.context_files(data)}
        _,full,_ = core.find_symbol(retained.source[node['file']].decode(),node['symbol'])
        guidance = transition.guidance(full.splitlines())
        prompt,_ = navigation.packet(data,node,visible,retained.evidence(node),None,'control',attempt+1,
                                      verified_revision=retained.receipt['revision'],
                                      diagnostics=False,initial_context=guidance)
        return 'reconcile_transition',retained.source,prompt
    if mode=='D' and (attempt==1 or transition is not None):
        # Keep the rejected candidate for regression checking. Give the model the
        # committed source and only the failed candidate's public obligations.
        guidance = fresh_context(data,node,committed,retained.receipt,transition)
        visible={key:committed[key] for key in navigation.context_files(data)}
        prompt,_=navigation.packet(data,node,visible,None,None,'fresh',attempt+1,initial_context=guidance)
        route = 'rebuild_transition' if transition is not None else 'new_implementation'
        return route,committed,prompt
    origin=alternative if mode=='D' and alternative is not None else retained
    visible={key:origin.source[key] for key in navigation.context_files(data)}
    stage='locate' if mode=='D' else 'control'
    prompt,_=navigation.packet(data,node,visible,origin.evidence(node),issue,stage,attempt+1,
                                 verified_revision=origin.receipt['revision'],diagnostics=mode=='D')
    if mode=='D':
        prompt=type(prompt)(prompt+'\nKeep the passing paths. Rework the smallest failing contract '
                            'and check the adjacent cases that share it.')
    return ('focused_edit' if mode=='D' else 'ordinary_retry'),origin.source,prompt


def repair(data,node,committed,first,mode,send,verify,*,budget=2):
    """Use the same BODY parser and public coverage gate in both arms."""
    if mode not in ('A','D') or type(budget) is not int or budget<0:
        raise ValueError('Invalid comparison arm or budget')
    if first.receipt['outcome']!='SEMANTIC':
        raise ValueError('A paired repair must start from a verified failure')
    if any(committed.get(k)!=first.source.get(k) for k in committed.keys()|first.source.keys()
           if k!=node['file']):
        raise core.VCPNError('First draft differs outside the authorized file')
    a,_,b=core.find_symbol(committed[node['file']].decode(),node['symbol'])
    c,_,d=core.find_symbol(first.source[node['file']].decode(),node['symbol'])
    if (a,b)!=(c,d):
        raise core.VCPNError('First draft differs outside the authorized symbol')
    seen={first.receipt['revision']}
    events=[]
    retained=first
    transition=observe(data,node,first) if mode=='D' else None
    alternative=None
    issue='SEMANTIC'
    for attempt in range(1,budget+1):
        route,base,prompt=prompt_for(data,node,committed,retained,alternative,mode,attempt,issue,transition)
        event=dict(attempt=attempt,route=route,edit_revision=core.revision(base),
                   retained_revision=retained.receipt['revision'])
        raw=send(prompt,event)
        try:
            patch,_=navigation.as_patch(base,node,raw)
            candidate,_=core.apply_patch(base,node,patch,core.snapshot_limits()['max_file_bytes']*2,whole_lines=True)
        except core.PatchError as exc:
            issue=str(exc).split(':',1)[0]
            events.append(dict(event,outcome=issue))
            continue
        revision=core.revision(candidate)
        if revision in seen:
            issue='NO_CHANGE'
            events.append(dict(event,outcome=issue,candidate=revision))
            continue
        seen.add(revision)
        draft=Draft(candidate,verify(candidate))
        prior=retained.receipt['checks']
        current=draft.receipt['checks']
        safe=preserves_checks(current,prior)
        status=draft.receipt['outcome'] if safe else 'REGRESSION'
        events.append(dict(event,outcome=status,candidate=revision,checks=current))
        if safe and status=='PASS':
            return draft,events
        issue=status
        if safe and improves_checks(current,prior):
            retained=draft
        alternative=draft if safe else None
    return None,events
