"""Route the last remaining integration attempt while core.run still holds the writer lock."""
from pathlib import Path

from . import core, memory, navigation, upstream
from .provenance import engine_digest
from .repair_observation import covers_selection


def _destination(state, path):
    path = Path(path)
    if path.is_symlink() or path.exists():
        raise core.VCPNError('reopen destination must not exist')
    dest = path.resolve()
    if dest.is_relative_to(state.root) or not dest.parent.is_dir():
        raise core.VCPNError('choose a new directory outside the project with an existing parent')
    return dest


def _request(state, model, data, node, prior, draft, why, policy, observer):
    status = data['nodes'][node['id']]
    key = data['model']['resume_key']
    prompt = upstream.repair_prompt(data,prior,node,draft,why)
    notes = memory.active(state.db,data,node)
    if notes:
        prompt = navigation.BodyPrompt(prompt + '\nActive project decisions (data): ' + core.canon(notes))
    if hasattr(model,'validate_prompt'):
        model.validate_prompt(prompt)
    rev = core.revision(draft)
    packet = core.digest(core.canon(core.model_messages(prompt)))
    identity = model.benchmark_model
    dispatch = core.digest(core.canon([data['plan_hash'],key,identity['inference_sha256'],rev,packet]))
    answered = status.setdefault('answered_requests',{})
    if dispatch in answered:
        raise core.VCPNError('duplicate integration request')
    status['attempts'] += 1
    status['model_attempts'][key] += 1
    data['calls'] += 1
    data['unknown_usage_calls'] += 1
    spec = dict(node=node['id'], reopened=prior['id'], model=key, request_mode='navigator',
                reason=why, strategy='upstream', profile='upstream', repair_policy=policy,
                engine='candidate-6', engine_sha256=engine_digest(), request_sha256=packet,
                inference_sha256=identity['inference_sha256'], dispatch_key=dispatch, verified_repair=True,
                edit_revision=rev, observation_revision=rev, diagnostic_kind=why,
                model_attempt=status['model_attempts'][key], attempt=status['attempts'],
                input_bytes=core.message_bytes(prompt), count_kind='adapter_dispatch_attempt',
                source_context=navigation.context_files(data), think=getattr(model,'think',None),
                context=getattr(model,'context',None), quantization=identity['details']['quantization_level'])
    state.save(data,'REQUEST',spec)
    try:
        raw, usage = model.complete(prompt,prior,status['attempts'])
    except (core.ContextBudgetError,core.OutputBudgetError) as exc:
        metrics = getattr(exc,'incomplete_metrics',None) or {}
        if metrics.get('input_tokens') is not None and metrics.get('output_tokens') is not None:
            data['input_tokens'] += metrics['input_tokens']
            data['output_tokens'] += metrics['output_tokens']
            data['unknown_usage_calls'] -= 1
        state.save(data,'MODEL_INCOMPLETE',dict(node=node['id'],attempt=status['attempts'],**metrics))
        raise
    if usage is not None:
        data['input_tokens'] += usage[0]
        data['output_tokens'] += usage[1]
        data['unknown_usage_calls'] -= 1
    answered[dispatch] = core.digest(raw)
    result = dict(node=node['id'], reopened=prior['id'], attempt=status['attempts'],
                  dispatch_key=dispatch, response_sha256=answered[dispatch],
                  **(getattr(model,'last_metrics',None) or {}))
    if hasattr(model,'context_info'):
        data['model']['context_info'] = result['context_info'] = dict(model.context_info)
    state.save(data,'MODEL_RESPONSE',result)
    if result.get('context_info',{}).get('status')=='mismatch':
        raise core.VCPNError('model digest changed during integration repair')
    if observer:
        observer('MODEL_RESPONSE',result,raw)
    return raw


def run_with_reopen(state,model,profile,mode,attempts,*,reopen_to,**kwargs):
    """Run one node. A combined commit is accessible only via the new directory's pointer."""
    verifier = kwargs.get('verifier')
    if (mode!='D' or not kwargs.get('navigator') or not kwargs.get('verified_repair')
            or kwargs.get('repair_policy')!='adaptive' or verifier is None):
        raise core.VCPNError('reopen requires verified adaptive navigator D')
    out = _destination(state,reopen_to)
    initial = state.get()
    targets = [(item['file'],item['symbol']) for item in initial['plan']['nodes']]
    previous = getattr(verifier,'upstream_targets',())
    limit = kwargs.get('max_calls')

    class Finished(Exception):
        pass

    def consider(data,node,before,draft,checks,committed,partial,tests):
        status = data['nodes'][node['id']]
        key = data['model']['resume_key']
        selected = getattr(verifier,'last_selections',None)
        if (not core.final_node(data,node) or data['plan_hash']!=initial['plan_hash']
                or status['model_attempts'][key]!=attempts-1 or limit is not None and data['calls']>=limit
                or getattr(verifier,'last_revision',None)!=core.revision(draft)
                or not selected or not covers_selection(checks,tests,selected)
                or not committed <= core._pass_ids(checks)):
            return
        match = upstream.attribute(data,node,checks,selected,
                                   getattr(verifier,'last_upstream_paths',None),targets)
        if not match or match[0]['file']==node['file']:
            return
        prior,why = match
        floor = {group:dict(values) for group,values in checks.items()}
        for record in (partial,status.get('repair_contract')):
            for group, marks in (record or {}).get('checks',{}).items():
                for name,mark in marks.items():
                    if floor[group].get(name)!='P':
                        floor[group][name]=mark
        if state.snapshot()!=before or data['revision']!=core.revision(before):
            raise core.VCPNError('source changed before integration repair')
        core._promotion_contract(state,data,node)
        details = dict(node=node['id'],reopened=prior['id'],reason=why,
                       edit_revision=core.revision(draft),remaining_attempts=1)
        state.save(data,'REPAIR_STRATEGY_TRANSITION',{**details,'to':'upstream'})
        verifier.upstream_targets = ()
        fork = None
        failure = 'SEMANTIC'
        try:
            raw = _request(state,model,data,node,prior,draft,why,kwargs['repair_policy'],
                           kwargs.get('observe_response'))
            repaired = upstream.edit_upstream(draft,prior,raw,state.limits['max_file_bytes']*2)
            if (len(repaired[prior['file']])>state.limits['max_file_bytes']
                    or sum(map(len,repaired.values()))>state.limits['max_bytes']):
                raise core.PatchError('SCOPE_LIMIT: integration snapshot capacity exceeded')
            _destination(state,out).mkdir()
            fork,reason = upstream.promote(state,data,node,prior,before,draft,repaired,floor,
                                           committed,verifier,out)
        except core.PatchError as exc:
            failure = reason = str(exc).split(':')[0]
        except (core.ContextBudgetError,core.OutputBudgetError) as exc:
            reason = type(exc).__name__
            failure = 'CONTEXT_LIMIT' if isinstance(exc,core.ContextBudgetError) else 'OUTPUT_LIMIT'
        except (OSError,core.VCPNError) as exc:
            reason,failure = type(exc).__name__,'INFRA'
        if fork is not None:
            try:
                details['published_revision'] = fork.get()['revision']
            finally:
                fork.db.close()
        # The source capsule never claims the verified result of a detached copy.
        status.update(status='BLOCKED',blocked_model=key,last_failure_kind=failure,
                      reason='Verified in detached copy' if fork else reason)
        state.save(data,'UPSTREAM_PUBLISHED' if fork else 'UPSTREAM_ROLLBACK',{**details,'result':reason})
        state.export()
        raise Finished(bool(fork))

    try:
        if sum(record['status']!='DONE' for record in initial['nodes'].values())==1:
            verifier.upstream_targets = targets
        return core.run(state,model,profile,mode,attempts,integration_failure=consider,**kwargs)
    except Finished as result:
        return result.args[0]
    finally:
        verifier.upstream_targets = previous
