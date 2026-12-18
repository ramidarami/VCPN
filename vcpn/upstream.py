"""Speculative integration repair in a private project revision."""
import json
import sqlite3
from contextlib import closing
from pathlib import Path

from . import core, navigation, contracts
from .repair_observation import covers_selection


MARKER = 'VCPN_UPSTREAM '


def instrument_paths(script, targets):
    # Use profiling alongside the existing line tracer. Evidence contains only
    # function identities and a traceback origin, never arguments or values.
    probe = '''
import os
def upstream_key(path, name):
    return (os.path.normcase(os.path.abspath(path)), name)

upstream_keys = {upstream_key(file, name): index
                 for index, (file, name) in enumerate(UPSTREAM_TARGETS)}
upstream_paths = {}
upstream_active = None

def upstream_profile(frame, event, argument):
    if event == 'call' and upstream_active is not None:
        key = upstream_key(frame.f_code.co_filename, frame.f_code.co_name)
        if key in upstream_keys:
            upstream_active[0].add(upstream_keys[key])

class UpstreamReceipt(Receipt):
    def startTest(self, test):
        global upstream_active
        super().startTest(test)
        upstream_active = [set(), None]
        sys.setprofile(upstream_profile)

    def stopTest(self, test):
        global upstream_active
        sys.setprofile(None)
        upstream_paths[test.id()] = [sorted(upstream_active[0]), upstream_active[1]]
        upstream_active = None
        super().stopTest(test)

    def observe_origin(self, err):
        if upstream_active is None:
            return
        trace = err[2]
        origin = None
        while trace:
            code = trace.tb_frame.f_code
            origin = upstream_keys.get(upstream_key(code.co_filename, code.co_name))
            trace = trace.tb_next
        if origin is not None and origin in upstream_active[0]:
            upstream_active[1] = origin

    def addError(self, test, err):
        self.observe_origin(err)
        super().addError(test, err)

    def addSubTest(self, test, subtest, err):
        if err is not None:
            self.observe_origin(err)
        super().addSubTest(test, subtest, err)

'''
    needle = 'r=unittest.TextTestRunner(verbosity=1,resultclass=Receipt).run(combined)'
    if script.count(needle) != 1:
        raise core.VCPNError('unrecognized isolated receipt script')
    return script.replace(
        needle, f'UPSTREAM_TARGETS = {tuple(map(tuple, targets))!r}\n' + probe +
        needle.replace('resultclass=Receipt','resultclass=UpstreamReceipt') +
        "\nprint('\\nVCPN_UPSTREAM '+json.dumps(upstream_paths,separators=(',',':')),flush=True)",
    )


def split_paths(output, targets, checks):
    lines = output.splitlines(keepends=True)
    markers = [line for line in lines if line.startswith(MARKER)]
    if len(markers) != 1:
        return None, output
    clean = ''.join(line for line in lines if line != markers[0])
    try:
        paths = json.loads(markers[0][len(MARKER):])
    except ValueError:
        return None, clean
    if not isinstance(paths, dict) or not checks or not paths.keys() <= checks['methods'].keys():
        return None, clean
    for path in paths.values():
        if (not isinstance(path,list) or len(path)!=2 or not isinstance(path[0],list)
                or any(type(i) is not int or not 0<=i<len(targets) for i in path[0])
                or path[1] is not None and (type(path[1]) is not int or path[1] not in path[0])):
            return None, clean
    return paths, clean


def ancestors(data, node):
    by_id = {item['id']:item for item in data['plan']['nodes']}
    todo = list(node.get('depends', ()))
    found = set()
    while todo:
        key = todo.pop()
        if key not in found:
            found.add(key)
            todo.extend(by_id[key].get('depends', ()))
    return [item for item in by_id.values()
            if item['id'] in found and data['nodes'][item['id']]['status']=='DONE']


def attribute(data, node, checks, selections, paths, targets):
    if not paths or not selections or not covers_selection(checks,node['tests'],
                                                            {k:selections.get(k) for k in node['tests']}):
        return None
    methods = {test for selected in node['tests'] for test in selections[selected]}
    prior_nodes = ancestors(data,node)
    if not prior_nodes or not methods <= paths.keys():
        return None
    # A previously verified contract failing under this draft is a downstream
    # regression, so keep the existing repair route for that failure.
    previous = {test for item in prior_nodes for selector in item['tests']
                for test in selections.get(selector, ())}
    if any(checks['methods'][test]!='P' for test in previous):
        return None
    passed = [paths[key] for key in methods if checks['methods'][key]=='P']
    failed = [paths[key] for key in methods if checks['methods'][key] in ('E','F')]
    if not failed:
        return None
    index_by_symbol = {target:index for index,target in enumerate(targets)}
    by_index = {index_by_symbol[item['file'],item['symbol']]:item for item in prior_nodes
                if (item['file'],item['symbol']) in index_by_symbol}
    origins = {origin for _, origin in failed if origin is not None}
    if origins:
        index = next(iter(origins)) if len(origins)==1 else None
        if index in by_index and all(index in visit for visit, _ in failed):
            return by_index[index], 'exception_origin'
        return None
    if not passed:
        return None
    common_failed = set.intersection(*(set(visit) for visit,_ in failed))
    distinct = (common_failed - {index for visit,_ in passed for index in visit}) & by_index.keys()
    if len(distinct)==1:
        return by_index[distinct.pop()], 'failed_passed_path_difference'
    return None


def repair_prompt(data, prior, downstream, draft, reason):
    public = navigation.context_files(data)
    context = '\n\n'.join(f'File {file}\n{draft[file].decode()}' for file in sorted(public))
    return navigation.BodyPrompt(
        f'{navigation.project_contracts(data,draft)}\n\n'
        f'An integration check involving {downstream["symbol"]} failed. '
        f'The isolated execution localized the {"throwing frame" if reason=="exception_origin" else "distinct failing path"} '
        f'to the earlier function {prior["symbol"]}. Compare its public contract with how the later code consumes it. '
        'Preserve existing successful behavior and repair only the earlier function. '
        'Return only JSON {"body":"indented replacement function body"}.\n\n'+context
    )


def edit_upstream(draft, prior, raw, limit):
    patch, _ = navigation.as_patch(draft,prior,raw)
    return core.apply_patch(draft,prior,patch,limit,whole_lines=True)[0]


def verified(verifier, source, selectors, full, floor):
    ok, kind, detail = verifier(source,selectors,full)
    checks = getattr(verifier, 'last_checks', None)
    selections = getattr(verifier, 'last_selections', None)
    if (not ok or kind!='PASS' or getattr(verifier, 'last_revision', None)!=core.revision(source)
            or not isinstance(selections,dict) or not isinstance(checks,dict)
            or checks.keys()!={'methods','subtests'} or not covers_selection(checks,selectors,selections)
            or any(mark!='P' for group in checks.values() for mark in group.values())
            or not floor <= core._pass_ids(checks)):
        return None
    return detail, checks


def _commit_node(state, data, node, before, after, attestation):
    detail, checks = attestation
    coverage = core._committed_ids(state,data)
    data['nodes'][node['id']]['status'] = 'VERIFYING'
    state.save(data,'UPSTREAM_VERIFYING',{'node':node['id'],'revision':core.revision(after)})
    core._stage_promotion(state,data,node,before,after,detail,checks,None,
                          ceiling=state.limits['max_file_bytes']*2,whole_lines=True,
                          requires_isolation=True)
    core.atomic_write(state.root/node['file'],after[node['file']])
    core._finish_promotion(state,data,detail,'NODE_DONE',checks=checks,previous_coverage=coverage)


def promote(state, data, node, prior, before, draft, repaired, partial, committed, verifier, out):
    """Verify both revisions, then publish a copied capsule with a single pointer."""
    if core.revision(before)!=data['revision'] or state.snapshot()!=before:
        raise core.VCPNError('integration base moved')
    if prior['file']==node['file']:
        raise core.VCPNError('multi-function same-file staging is unsupported')
    if (before.keys()!=draft.keys() or draft.keys()!=repaired.keys()
            or {path for path in before if before[path]!=draft[path]}!={node['file']}
            or {path for path in draft if draft[path]!=repaired[path]}!={prior['file']}):
        raise core.VCPNError('unexpected changed files in integration branch')
    prior_image = {**before,prior['file']:repaired[prior['file']]}
    original_floor = set(committed)
    scoped_floor = original_floor | core._pass_ids(partial)
    full_proof = verified(contracts.bind(verifier,data,node),repaired,
                          core.required_tests(data,node),True,scoped_floor)
    # A previously failing check cannot vanish to turn a failure into a pass.
    if not full_proof or any(not partial[g].keys() <= full_proof[1][g].keys() for g in partial):
        return None, 'integration_failed'
    prior_proof = verified(contracts.bind(verifier,data,prior),prior_image,
                           core.required_tests(data,prior),False,original_floor)
    if not prior_proof:
        return None, 'earlier_checks_failed'
    if state.snapshot()!=before or state.get()!=data:
        raise core.VCPNError('integration base changed before publishing')

    out = Path(out)
    branch = out/'reopened-project'
    branch.mkdir()
    for name, content in before.items():
        path = branch/name
        path.parent.mkdir(parents=True,exist_ok=True)
        path.write_bytes(content)
    cap = branch/'.vcpn'
    cap.mkdir()
    for name in ('manifest.yaml','roadmap.graph.json'):
        (cap/name).write_bytes((state.cap/name).read_bytes())
    with closing(sqlite3.connect(cap/'state.sqlite')) as db:
        state.db.backup(db)
    fork = core.State(branch)
    try:
        staged = fork.get()
        _commit_node(fork,staged,prior,before,prior_image,prior_proof)
        _commit_node(fork,staged,node,prior_image,repaired,full_proof)
        fork.save(staged,'UPSTREAM_PROMOTED',dict(node=node['id'],reopened=prior['id'],
                  base=data['revision'],revision=staged['revision']))
        fork.export()
        if fork.snapshot()!=repaired or not all(item['status']=='DONE' for item in staged['nodes'].values()):
            raise core.VCPNError('incomplete speculative capsule')
        if state.snapshot()!=before or state.get()!=data:
            raise core.VCPNError('integration base moved during promotion')
        core._promotion_contract(state,data,node)
        core.write_json(out/'active-project.json',{'path':branch.name,'base':data['revision'],
                                                   'revision':staged['revision'],'reopened':prior['id']})
    except BaseException:
        fork.db.close()
        raise
    return fork, 'promoted'
