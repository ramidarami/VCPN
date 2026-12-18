"""Draft a small, reviewable unittest plan without importing project modules."""
from __future__ import annotations

import ast
from collections import Counter, defaultdict
from io import BytesIO
import os
from pathlib import Path
import re
import sqlite3
from tokenize import detect_encoding
import warnings

from . import core


def add_parser(subparsers):
    parser = subparsers.add_parser(
        'start', allow_abbrev=False, help='preview a plan for an existing Python unittest project',
        description='Find direct calls in tests/test*.py. Reads files only unless you add --accept. '
                    'No models or project code run. Keep secrets out of goals and project files.')
    parser.add_argument('goal', help='public objective for the project and its tasks')
    parser.add_argument('--target', action='append', metavar='FILE.py:FUNCTION',
                        help='choose a module-level function, repeat in desired work order')
    parser.add_argument('--check', action='append', metavar='tests.test_module.Case.test_name',
                        help='add a unittest method for one explicit target, repeatable')
    parser.add_argument('--accept', action='store_true', help='create a new local .vcpn capsule')
    parser.add_argument('--revision', help='require the full source hash printed by a previous preview')


def _scope(body):
    """Walk statements and expressions, without entering nested callables."""
    stack = list(body)
    while stack:
        node = stack.pop()
        yield node
        if not isinstance(node, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):
            stack.extend(ast.iter_child_nodes(node))


def _bindings(body):
    """Count bindings conservatively. Only unconditional module imports can be links."""
    names, imports = Counter(), {}
    for node in _scope(body):
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            for alias in node.names:
                name = alias.asname or (alias.name.split('.')[0] if isinstance(node, ast.Import)
                                        else alias.name)
                names[name] += 1
                if node in body:
                    if isinstance(node, ast.Import):
                        imports[name] = alias.name if alias.asname else name
                    elif not node.level:
                        imports[name] = f'{node.module}.{alias.name}'
        elif isinstance(node, ast.Name) and isinstance(node.ctx, (ast.Store, ast.Del)):
            names[node.id] += 1
        elif isinstance(node, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef,
                               ast.ExceptHandler, ast.MatchAs, ast.MatchStar)):
            names[node.name] += 1
        elif isinstance(node, ast.MatchMapping):
            names[node.rest] += 1
    return names, {k: v for k, v in imports.items() if names[k] == 1 and '*' not in names}


def _qualified(expr, imports):
    suffix = []
    while isinstance(expr, ast.Attribute):
        suffix.append(expr.attr)
        expr = expr.value
    if isinstance(expr, ast.Name) and expr.id in imports:
        return '.'.join([imports[expr.id], *reversed(suffix)])
    return None


def _cases(module, tree):
    names, imports = _bindings(tree.body)
    if 'load_tests' in names:
        raise core.VCPNError('Custom unittest load_tests requires a reviewed plan. Use init --plan.')
    for cls in tree.body:
        if not isinstance(cls, ast.ClassDef):
            continue
        members, _ = _bindings(cls.body)
        for method in cls.body:
            if not isinstance(method, (ast.FunctionDef, ast.AsyncFunctionDef)) or not method.name.startswith('test'):
                continue
            selector = f'{module}.{cls.name}.{method.name}'
            args = method.args
            params = args.posonlyargs + args.args
            if (len(cls.bases) != 1 or _qualified(cls.bases[0], imports) != 'unittest.TestCase'
                    or names[cls.name] != 1 or members[method.name] != 1 or cls.decorator_list
                    or method.decorator_list or not isinstance(method, ast.FunctionDef)
                    or len(params) != 1 or args.kwonlyargs or not selector.isascii()):
                yield selector, None
                continue
            local, _ = _bindings(method.body)
            local.update(a.arg for a in (params[0], args.vararg, args.kwarg) if a)
            available = {k: v for k, v in imports.items() if k not in local}
            yield selector, {_qualified(call.func, available) for call in _scope(method.body)
                             if isinstance(call, ast.Call)}


def _index(src):
    definitions, cases, modules = {}, {}, set()
    unsupported = 0
    for path, body in sorted(src.items()):
        if not path.lower().endswith('.py'):
            continue
        try:
            with warnings.catch_warnings():
                warnings.simplefilter('ignore')
                # State.export and the verifier parse bytes. Encoding cookies must
                # not give those paths a different interpretation of the file.
                if detect_encoding(BytesIO(body).readline)[0].lower() not in ('utf-8', 'utf8', 'utf_8'):
                    raise ValueError('inconsistent Python encoding')
                tree = ast.parse(body.decode('utf-8'))
        except (SyntaxError, ValueError, RecursionError):
            raise core.VCPNError(f'Check Python syntax and UTF-8 encoding in {path!r}.') from None
        parts = Path(path).with_suffix('').parts
        if not path.endswith('.py') or not all(p.isidentifier() for p in parts):
            if parts[0] == 'tests' and parts[-1].startswith('test'):
                raise core.VCPNError(f'Unsupported unittest module path {path!r}. Use valid Python identifiers.')
            unsupported += 1
            continue
        module = '.'.join(parts[:-1] if parts[-1] == '__init__' else parts)
        if module in modules:
            raise core.VCPNError(f'Ambiguous module {module!r}. Check files and package names.')
        modules.add(module)
        if parts[0] == 'tests' and len(parts) > 1:
            if parts[-1].startswith('test') or parts[-1] == '__init__':
                if 'tests/__init__.py' in src and any(
                        '/'.join(parts[:i]) + '/__init__.py' not in src
                        for i in range(2, len(parts))):
                    raise core.VCPNError('Nested unittest discovery under a packaged tests/ root '
                                         'needs __init__.py in each test subdirectory.')
                unsupported += sum(isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))
                                   and n.name.startswith('test') for n in tree.body)
                for selector, calls in _cases(module, tree):
                    if calls is None:
                        unsupported += 1
                    else:
                        cases[selector] = calls
            continue
        if (not module or any(p.lower() in ('tests', 'test') for p in parts)
                or parts[-1].lower().startswith('test') or parts[-1].lower().endswith('_test')):
            continue
        names, _ = _bindings(tree.body)
        counts = Counter(n.name for n in ast.walk(tree)
                         if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)))
        for fn in tree.body:
            if (isinstance(fn, ast.FunctionDef) and names[fn.name] == counts[fn.name] == 1
                    and '*' not in names and not fn.decorator_list):
                definitions[f'{module}.{fn.name}'] = f'{path}:{fn.name}'
    links = {target: set() for target in definitions.values()}
    for selector, calls in cases.items():
        for call in calls:
            if call in definitions:
                links[definitions[call]].add(selector)
    if unsupported:
        print(f'Outside the supported naming or TestCase conventions: {unsupported} paths or methods.')
    if not cases:
        raise core.VCPNError('Add a tests/test_*.py file with a unittest.TestCase and plain def test_name(self).')
    if not links:
        raise core.VCPNError('Need a unique, undecorated top-level def in a non-test Python module.')
    return links, set(cases)


def _choose(args, links, cases):
    if args.check and len(args.target or []) != 1:
        raise core.VCPNError('--check needs exactly one explicit --target FILE.py:FUNCTION.')
    if args.target:
        if len(set(args.target)) != len(args.target) or any(t not in links for t in args.target):
            raise core.VCPNError('Missing, unsafe, duplicate or ambiguous --target. Use each unique '
                                 'top-level function once, e.g. --target package/module.py:calculate.')
        for check in args.check or ():
            if check not in cases:
                raise core.VCPNError('Unknown --check. Use a full tests.test_module.Case.test_name selector.')
            links[args.target[0]].add(check)
        return args.target

    by_symbol = defaultdict(list)
    for target in links:
        by_symbol[target.split(':')[1]].append(target)
    words = dict.fromkeys(re.findall(r'\b\w+\b', args.goal))
    named = [by_symbol[w] for w in words if w in by_symbol]
    if named and all(len(matches) == 1 for matches in named):
        print('Proposed by exact function names in the goal. Review the order and scope.')
        return [matches[0] for matches in named]
    linked = [target for target, checks in links.items() if checks]
    if not named and len(linked) == 1:
        print('Proposed from the only direct test link. Confirm this matches your goal.')
        return linked
    print('Choose the functions to change. Repeat --target in work order.')
    for target in linked or links:
        print(f'  --target {target}  ({len(links[target])} direct checks)')
    if not linked:
        print('No direct calls resolved. Pair one --target with --check, e.g.', sorted(cases)[0])
    if args.accept:
        raise core.VCPNError('No unambiguous scope selected. Preview again with --target.')
    return []


def execute(args, root: Path) -> int:
    if not args.goal.strip():
        raise core.VCPNError('Describe the project goal in quotes after start.')
    if not root.is_dir() or core.is_linklike(root):
        raise core.VCPNError('Use --project with an existing, non-linked project directory.')
    if os.path.lexists(root / '.vcpn'):
        raise core.VCPNError('.vcpn already exists. Use vcpn next or choose a fresh project copy.')
    src = core.sources(root)
    revision = core.revision(src)
    if args.revision is not None and args.revision != revision:
        raise core.VCPNError('Source revision differs. Preview again without --revision.')
    print('Static preview only. No tests, project code or models run. Links do not prove coverage.')
    if 'plan.json' in src:
        print('Existing plan.json is ignored. To use its rules, choose init --plan instead.')
    links, cases = _index(src)
    targets = _choose(args, links, cases)
    if not targets:
        return 0
    nodes, selected = [], set()
    for i, target in enumerate(targets, 1):
        checks = sorted(links[target])
        if not checks:
            raise core.VCPNError(f'No direct unittest call for {target}. Pair a single --target '
                                 f'with --check, e.g. {sorted(cases)[0]}, or use init --plan.')
        file, symbol = target.split(':')
        print(f'  {i}. {target}')
        for check in checks:
            print(f'     {check}' + (' (user-selected)' if check in (args.check or ()) else ''))
        nodes.append(dict(id=f'step{i}', goal=args.goal, file=file, symbol=symbol,
                          depends=[nodes[-1]['id']] if nodes else [], tests=checks))
        selected.update(checks)
    plan = core.validate_plan({'nodes': nodes}, src)
    print(f'{len(selected)} of {len(cases)} recognized test methods selected. Final discovery still required.')
    print('Each step follows the previous step. The same goal applies to all steps.')
    if not args.accept:
        print('No files written. To create .vcpn, repeat the command with')
        print(f'  --accept --revision {revision}')
        return 0
    try:
        state = core.State.init(root, plan, objective=args.goal, expected_revision=revision)
        state.db.close()
    except (OSError, sqlite3.Error):
        raise core.VCPNError('Could not create .vcpn. Check permissions and preserve any existing files.') from None
    print('Created .vcpn. All steps pending. From the project directory run vcpn next or vcpn board.')
    return 0
