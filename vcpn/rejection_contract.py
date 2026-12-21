"""Compare a user-approved Python reference and candidate in a verified guest."""
import json
from pathlib import Path
import re

from . import core
from .repair_observation import passing_checks

TEST_PATH = 'tests/test_vcpn_rejection_contract.py'
MAX_SPEC_BYTES = 32 * 1024
MAX_CASES = 12
MAX_PREFIX = 8
MARKS = frozenset({'P', 'F', 'E', 'S', 'N', 'U', 'X'})
NAME = re.compile(r'[a-z][a-z0-9_]{0,30}\Z')


def _strict_object(pairs):
    value = dict(pairs)
    if len(value) != len(pairs):
        raise ValueError('duplicate contract key')
    return value


def _invalid_constant(_value):
    raise ValueError('nonfinite contract number')


def _read_spec(path):
    path = path.absolute()
    if path.resolve() != path or not path.is_file() or core.is_linklike(path):
        raise ValueError('Choose an ordinary local contract JSON file.')
    with path.open('rb') as stream:
        raw = stream.read(MAX_SPEC_BYTES + 1)
    if len(raw) > MAX_SPEC_BYTES:
        raise ValueError('The contract exceeds 32 KiB.')
    try:
        spec = json.loads(raw.decode('utf-8-sig'), object_pairs_hook=_strict_object,
                          parse_constant=_invalid_constant)
    except (ValueError, RecursionError):
        raise ValueError('The contract must be valid UTF-8 JSON with unique keys.') from None
    return spec


def _identifier(value):
    return isinstance(value, str) and NAME.fullmatch(value) is not None


def _items(value, keys, label):
    if not isinstance(value, list) or not 1 <= len(value) <= MAX_CASES:
        raise ValueError(f'Provide 1 to {MAX_CASES} {label}.')
    seen = set()
    for item in value:
        if type(item) is not dict or set(item) != keys or not _identifier(item['id']):
            raise ValueError(f'Invalid {label} entry.')
        if item['id'] in seen:
            raise ValueError(f'Duplicate ID in {label}.')
        seen.add(item['id'])
    return value


def compile_contract(spec):
    """Return trusted test source and the exact method names it must report."""
    expected = {'module', 'factory', 'operation', 'contexts', 'rejections'}
    if type(spec) is not dict or set(spec) != expected:
        raise ValueError('Specify module, factory, operation, contexts and rejections.')
    if not all(_identifier(spec[k]) for k in ('module', 'factory', 'operation')):
        raise ValueError('Use simple lowercase Python identifiers for the contract entry points.')
    contexts = _items(spec['contexts'], {'id', 'args', 'prefix'}, 'contexts')
    rejections = _items(spec['rejections'], {'id', 'entry', 'status'}, 'rejections')
    if len(contexts) * len(rejections) > MAX_CASES:
        raise ValueError(f'The cross product must have at most {MAX_CASES} cases.')
    for context in contexts:
        if (type(context['args']) is not list or len(context['args']) > MAX_PREFIX
                or type(context['prefix']) is not list or len(context['prefix']) > MAX_PREFIX):
            raise ValueError('Use arrays of at most eight arguments and eight prefix operations.')
    if not all(_identifier(r['status']) for r in rejections):
        raise ValueError('Expected statuses must be short lowercase identifiers.')
    # Reject ambiguous composite IDs even when the individual IDs are unique.
    cases = {f"test_{c['id']}__{r['id']}" for c in contexts for r in rejections}
    if len(cases) != len(contexts) * len(rejections):
        raise ValueError('Choose context and rejection IDs that form unique test names.')
    try:
        payload = json.dumps(spec, ensure_ascii=True, allow_nan=False, sort_keys=True)
    except (ValueError, TypeError, RecursionError):
        raise ValueError('The contract contains an unsupported value.') from None
    if len(payload) > MAX_SPEC_BYTES * 6:
        raise ValueError('The encoded contract is too large.')
    # Values remain JSON data. No Python source comes from the manifest.
    script = _GUEST_TEST.format(payload=repr(payload))
    return script.encode('utf-8'), cases


_GUEST_TEST = '''import copy
import importlib
import json
import unittest

spec = json.loads({payload})
adapter = importlib.import_module(spec["module"])
factory = getattr(adapter, spec["factory"])
operation = getattr(adapter, spec["operation"])


class RejectionContract(unittest.TestCase):
    pass


def test_case(context, rejection):
    def run(self):
        initial = factory(*copy.deepcopy(context["args"]))
        before = copy.deepcopy(initial)
        steps = copy.deepcopy(context["prefix"] + [rejection["entry"]])
        original_steps = copy.deepcopy(steps)
        after, status = operation(initial, steps)
        self.assertEqual(status, rejection["status"])
        self.assertEqual(after, before)
        self.assertEqual(initial, before)
        self.assertEqual(steps, original_steps)
    return run


for context in spec["contexts"]:
    for rejection in spec["rejections"]:
        name = "test_" + context["id"] + "__" + rejection["id"]
        setattr(RejectionContract, name, test_case(context, rejection))
'''


def _project_files(path):
    if path.resolve() != path or not path.is_dir() or core.is_linklike(path):
        raise ValueError('Choose an ordinary project directory.')
    return core.sources(path)


def _test_files(source):
    # Includes test support modules and data shipped in the tests directory.
    return {name: value for name, value in source.items()
            if name.startswith('tests/') or Path(name).name.startswith('test_')}


def _snapshot_pair(baseline, candidate, module):
    if (baseline == candidate or baseline in candidate.parents or candidate in baseline.parents):
        raise ValueError('Use separate, non-nested reference and candidate directories.')
    first, second = _project_files(baseline), _project_files(candidate)
    if module + '.py' not in first or module + '.py' not in second:
        raise ValueError('The contract adapter must be a top-level Python module in both projects.')
    if any(name.casefold() == TEST_PATH.casefold() for source in (first, second) for name in source):
        raise ValueError('The generated contract test filename is already in use.')
    if _test_files(first) != _test_files(second):
        raise ValueError('Keep the registered development test files identical in both projects.')
    return first, second


def _checked(verifier, source, probe_names):
    revision = core.revision(source)
    ok, status, _ = verifier(source, full=True)
    checks = verifier.last_checks
    if (status not in ('PASS', 'SEMANTIC') or ok != (status == 'PASS')
            or revision != verifier.last_revision or not isinstance(checks, dict)
            or set(checks) != {'methods', 'subtests'}):
        raise ValueError('The isolated verifier did not return a complete receipt for this revision.')
    for group in checks.values():
        if (not isinstance(group, dict) or any(not isinstance(label, str) or mark not in MARKS
                                               for label, mark in group.items())):
            raise ValueError('The isolated receipt has invalid check results.')
    match = {}
    for label, result in checks['methods'].items():
        parts = label.split('.')
        if parts[-3:-1] == ['test_vcpn_rejection_contract', 'RejectionContract']:
            method = parts[-1]
            if method in match or result not in ('P', 'F', 'E'):
                raise ValueError('An isolated contract check did not complete.')
            match[method] = result
    if match.keys() != probe_names:
        raise ValueError('The isolated receipt did not account for every contract probe.')
    return checks, match


def compare(baseline, candidate, spec, verifier):
    """Run both immutable snapshots and retain comparable development passes."""
    test, names = compile_contract(spec)
    before, after = _snapshot_pair(baseline, candidate, spec['module'])
    revisions = core.revision(before), core.revision(after)
    probe_sources = [dict(src, **{TEST_PATH: test}) for src in (before, after)]
    reference, initial_probes = _checked(verifier, probe_sources[0], names)
    proposed, current_probes = _checked(verifier, probe_sources[1], names)
    latest = _snapshot_pair(baseline, candidate, spec['module'])
    if tuple(core.revision(src) for src in latest) != revisions:
        raise ValueError('A project changed while checking. Compare the current revisions again.')
    if reference['methods'].keys() != proposed['methods'].keys():
        raise ValueError('Discovered development check IDs changed.')
    initial_passes = passing_checks(reference)
    candidate_passes = passing_checks(proposed)
    lost = [name for _, name in sorted(initial_passes - candidate_passes)]
    failed = sorted(name for name, mark in current_probes.items() if mark != 'P')
    return dict(accepted=not lost and not failed, mode='hyperv',
                reference_revision=revisions[0], candidate_revision=revisions[1],
                suite_sha256=core.digest(core.canon([spec, core.revision(_test_files(before)), core.digest(test)])),
                contract_count=len(names), reference_contract_pass=sum(v=='P' for v in initial_probes.values()),
                candidate_contract_pass=sum(v=='P' for v in current_probes.values()),
                lost_checks=lost, recovered_checks=[name for _, name in sorted(candidate_passes-initial_passes)],
                unresolved_contracts=failed, unresolved_development_checks=sorted(
                    name for name, mark in proposed['methods'].items()
                    if '.test_vcpn_rejection_contract.' not in '.'+name and mark != 'P'))


def add_parser(commands):
    parser = commands.add_parser('contract-check', help='compare bounded rejection contracts in Hyper-V')
    parser.add_argument('--reference', required=True, type=Path, help='approved reference directory')
    parser.add_argument('--spec', required=True, type=Path, help='developer-approved contract JSON')
    parser.add_argument('--hyperv-session', required=True, type=Path)
    parser.add_argument('--hyperv-media', required=True, type=Path)
    export = commands.add_parser('contract-export', help='write portable unittest source or an example contract as text')
    inputs = export.add_mutually_exclusive_group(required=True)
    inputs.add_argument('--spec', type=Path, help='developer-approved contract JSON')
    inputs.add_argument('--example', action='store_true', help='show an editable example contract JSON')


def execute(args):
    if args.command == 'contract-export':
        if args.example:
            example = dict(module='editor',factory='make_document',operation='apply_edits',
                           contexts=[dict(id='empty',args=[4],prefix=[])],
                           rejections=[dict(id='bad_index',entry={'kind':'clear','index':-1},status='invalid')])
            print(json.dumps(example,indent=2,ensure_ascii=True))
        else:
            script,_ = compile_contract(_read_spec(args.spec))
            print(script.decode('utf-8'),end='')
        return 0
    from .hyperv import HyperVVerifier

    spec = _read_spec(args.spec)
    compile_contract(spec)
    verifier = HyperVVerifier(args.hyperv_session, args.hyperv_media)
    verifier.summary_only = True
    report = compare(args.reference.absolute(), Path(args.project).absolute(), spec, verifier)
    print(json.dumps(report, indent=2, ensure_ascii=True))
    return 0 if report['accepted'] else 1
