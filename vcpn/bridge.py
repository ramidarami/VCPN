"""A revision-bound task brief and single-function review for an existing editor."""
from contextlib import closing, contextmanager
from pathlib import Path
import difflib
import json
import os
import sqlite3

from . import core, contracts
from .progress import check_capsule, read_capsule


def _read(root, pinned=None):
    try:
        data, summary = read_capsule(root, pinned or check_capsule(root).stat(), include_notes=True)
    except (OSError, ValueError, KeyError, TypeError, sqlite3.Error, RuntimeError):
        raise core.VCPNError('Capsule unavailable. Check the project or preview it with vcpn start.') from None
    if summary['pending']:
        raise core.VCPNError('Interrupted promotion. Use vcpn recover before continuing.')
    if not summary['source_matches']:
        raise core.VCPNError('Source changed outside VCPN. Preserve your edits and reconcile the project first.')
    node = core.ready(data)
    task = dict(summary, revision=data['revision'], **data['identity'], next=None)
    decisions = data.pop('_active_notes')
    if node:
        status = data['nodes'][node['id']]
        current = {k: node[k] for k in ('id', 'file', 'symbol', 'goal')}
        failure = status.get('last_failure_kind')
        if isinstance(failure, str) and failure.isascii() and failure.isupper() and failure.replace('_', '').isalpha():
            current['last_failure'] = failure
        current.update(status=status['status'], decisions=decisions,
                       prerequisites=node.get('depends', []), checks=core.required_tests(data, node),
                       full_suite=core.final_node(data, node))
        task['next'] = current
        task['ticket'] = core.digest(core.canon([data['id'], data['plan_hash'], task]))
    elif summary['done'] != summary['total']:
        raise core.VCPNError('No eligible step. Check the capsule dependencies.')
    return task, data, node


def brief(root, pinned=None):
    return _read(root, pinned)[0]


def _format(task):
    lines = [f"Verified {task['done']}/{task['total']} steps · {task['revision'][:12]}"]
    if task['objective']:
        lines.append(f"Project goal: {task['objective']}")
    if not task['next']:
        return '\n'.join(lines + ['All registered steps complete.'])
    item = task['next']
    lines += [f"{item['id']} [{item['status']}]  {item['file']}:{item['symbol']}", item['goal']]
    if item['prerequisites']:
        lines.append('Depends on: ' + ', '.join(item['prerequisites']))
    if 'last_failure' in item:
        lines.append('Last failure: ' + item['last_failure'])
    lines.extend('Keep: ' + rule for rule in task['invariants'])
    lines.extend('Decision ' + note['name'] + ': ' + note['text'] for note in item['decisions'])
    lines += ['Checks to protect:', *('  ' + check for check in item['checks'])]
    if item['full_suite']:
        lines.append('Final step also requires full test discovery.')
    lines.append('Edit only the exported function. Preserve its declaration and the ticket on line 1.')
    return '\n'.join(lines)


def _draft(root, path, task, data, node, *, export):
    if not node:
        raise core.VCPNError('All registered steps are complete.')
    if os.name == 'nt' and (path.drive.startswith('\\\\') or ':' in path.name or path.is_reserved()):
        raise core.VCPNError('Use a local draft file.')
    if root in path.resolve().parents or path.resolve() == root or (os.path.lexists(path) and core.is_linklike(path)):
        raise core.VCPNError('Use a regular draft file outside the project.')
    src = core.sources(root, data['snapshot_limits'])
    if core.revision(src) != data['revision']:
        raise core.VCPNError('Source changed. Export the task again.')
    core.validate_plan(data['plan'], src)
    name = node['file']
    body = core.find_symbol(src[name].decode('utf-8'), node['symbol'])[1]
    header = '# vcpn-task ' + task['ticket']
    if export:
        try:
            with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, 'O_BINARY', 0), 0o600), 'wb') as f:
                f.write((header + '\n' + body).encode('utf-8'))
        except FileExistsError:
            raise core.VCPNError('Draft already exists. Choose a new filename.') from None
        return
    if not path.is_file():
        raise core.VCPNError('Supply the file exported by vcpn next --draft.')
    limits = data['snapshot_limits']
    with path.open('rb') as f:
        raw = f.read(limits['max_file_bytes'] + len(header) + 3)
    first, _, edit = raw.decode('utf-8').partition('\n')
    if first.rstrip('\r') != header:
        raise core.VCPNError('Stale or incorrect draft ticket. Export the current task again.')
    replacement = edit.replace('\r\n', '\n')
    patch = core.canon(dict(file=name, old=body, new=replacement))
    ceiling = 2 * limits['max_file_bytes']
    candidate, _ = core.apply_patch(src, node, patch, ceiling, whole_lines=True)
    if (len(candidate[name]) > limits['max_file_bytes'] or sum(map(len, candidate.values())) > limits['max_bytes']
            or len(raw) >= limits['max_file_bytes'] + len(header) + 3):
        raise core.VCPNError('Draft exceeds configured snapshot capacity.')
    compile(candidate[name], name, 'exec', dont_inherit=True)
    return src, candidate, ceiling


def _promote(state, data, node, src, candidate, ceiling, verifier):
    """Called only with the writer lock and a Hyper-V verifier selected by the CLI."""
    previous = contracts.bind(verifier, data)
    floor = core._committed_ids(state, data, source=src, verifier=previous)
    selectors = sorted({t for n in data['plan']['nodes'] if data['nodes'][n['id']]['status'] == 'DONE'
                        for t in n['tests']})
    if selectors:
        ok, kind, detail = previous(src, selectors, False)
        passed = ok and kind == 'PASS' and core._handoff_valid(data, previous, selectors)
        state.save(data, 'HANDOFF_RECHECK', dict(revision=data['revision'], test_count=len(selectors),
                                                 result='PASS' if passed else 'BLOCKED',
                                                 test_log_sha256=core.digest(detail)))
        if not passed:
            raise core.VCPNError('Previous checks could not be reproduced. No change applied.')
        floor |= core._pass_ids(previous.last_checks)
    expected = core.revision(candidate)
    current = contracts.bind(verifier, data, node)
    tests = core.required_tests(data, node)
    ok, kind, detail = current(candidate, tests, core.final_node(data, node))
    receipt = dict(revision=expected, nodes={})
    passed = (ok and kind == 'PASS' and core._handoff_valid(receipt, current, tests)
              and floor <= core._pass_ids(current.last_checks))
    if (state.get() != data or core.revision(state.snapshot()) != data['revision']
            or core.revision(src) != data['revision'] or core.revision(candidate) != expected):
        raise core.VCPNError('Project changed during verification. No change applied.')
    state.save(data, 'EXTERNAL_DRAFT_CHECK', dict(node=node['id'], revision=expected,
                                         result='PASS' if passed else 'BLOCKED',
                                         test_log_sha256=core.digest(detail)))
    if not passed:
        marks = getattr(current, 'last_checks', None) or {}
        failed = [name for name in tests if marks.get('methods', {}).get(name) in ('E', 'F')]
        reason = ', '.join(failed) if failed else 'verification failed or evidence is incomplete'
        raise core.VCPNError(f'Draft blocked. No change applied. Check {reason}.')
    data['model'] = dict(id='external:draft', resume_key='external:draft', source='review')
    data['nodes'][node['id']]['status'] = 'VERIFYING'
    data['scope'], data['streak'] = ceiling, 0
    core._stage_promotion(state, data, node, src, candidate, detail, current.last_checks, None,
                          ceiling=ceiling, whole_lines=True, requires_isolation=True)
    if state.get() != data or core.revision(state.snapshot()) != data['revision']:
        raise core.VCPNError('Project changed before write. Check the pending promotion.')
    core.atomic_write(state.root / node['file'], candidate[node['file']])
    core._finish_promotion(state, data, detail, 'NODE_DONE', checks=current.last_checks)
    state.export()


def execute(args, root):
    task, data, node = _read(root)
    if args.command == 'next':
        if args.draft:
            _draft(root, args.draft, task, data, node, export=True)
        print(json.dumps(task, ensure_ascii=False, indent=2) if args.json else _format(task))
        if args.draft and not args.json:
            print(f'Draft created. After editing, run vcpn review "{args.draft}"')
        return 0
    try:
        src, candidate, ceiling = _draft(root, args.draft, task, data, node, export=False)
    except SyntaxError as exc:
        raise core.VCPNError(f'Syntax error at line {exc.lineno} of the proposed module.') from None
    digest = core.revision(candidate)
    if args.apply is None:
        name = node['file']
        print(_format(task))
        lines = [s[name].decode().splitlines() for s in (src, candidate)]
        diff = '\n'.join(difflib.unified_diff(*lines, fromfile=name, tofile=name, lineterm=''))
        print(''.join(c if c.isprintable() or c in '\n\t' else repr(c)[1:-1] for c in diff))
        print('Preview only. No tests run or changes applied.')
        print('Candidate SHA256:', digest)
        return 0
    if args.apply != digest:
        raise core.VCPNError('Review the exact candidate first. Its SHA256 differs.')
    from .hyperv import HyperVVerifier
    session = args.hyperv_session or os.environ.get('VCPN_HYPERV_SESSION')
    media = args.hyperv_media or os.environ.get('VCPN_HYPERV_MEDIA')
    if not session or not media:
        raise core.VCPNError('Applying a draft requires a verified Hyper-V session and pinned media.')
    with closing_state(root) as state, state.writer():
        if _read(root) != (task, data, node) or state.get() != data:
            raise core.VCPNError('Task changed during review. Export a fresh draft.')
        _promote(state, data, node, src, candidate, ceiling, HyperVVerifier(Path(session), Path(media)))
    print('Verified and applied', digest)
    print(_format(brief(root)))
    return 0



@contextmanager
def closing_state(root):
    state = core.State(root)
    with closing(state.db):
        yield state
