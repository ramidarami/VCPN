"""Snapshot checks for the watcher. Local execution is for explicitly trusted projects."""
import ast
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

from . import core
from ._test_script import OBSERVATION_SCRIPT
from .repair_observation import covers_selection


def _test_file(name):
    path = Path(name)
    return (path.suffix == '.py' and
            (path.name.startswith('test') or path.name.endswith('_test.py')))


def protected(name):
    """Keep test definitions and collection settings outside automatic promotion."""
    path = Path(name)
    return (_test_file(name) or any(p in ('test', 'tests') for p in path.parts)
            or path.name in ('conftest.py', 'pytest.ini', 'pyproject.toml', 'setup.cfg', 'tox.ini',
                             'opencode.json'))


def discover(root):
    """Report static hints only. Never import the project to identify its tests."""
    tests = direct = pytest = 0
    source = core.sources(root)
    for path, content in source.items():
        if not _test_file(path):
            continue
        tests += 1
        try:
            tree = ast.parse(content)
        except (SyntaxError, ValueError, RecursionError):
            continue
        for n in tree.body:
            if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name.startswith('test'):
                pytest += 1
            if isinstance(n, ast.ClassDef):
                methods = sum(isinstance(m, (ast.FunctionDef, ast.AsyncFunctionDef))
                              and m.name.startswith('test') for m in n.body)
                if any(getattr(b, 'id', getattr(b, 'attr', '')) in ('TestCase', 'IsolatedAsyncioTestCase')
                       for b in n.bases):
                    direct += methods
                elif n.name.startswith('Test'):
                    pytest += methods
    preferred = 'pytest' if pytest or 'pytest.ini' in source else 'unittest' if direct or tests else None
    return dict(framework=preferred, unittest=direct, pytest=pytest, test_files=tests,
                pytest_available=importlib.util.find_spec('pytest') is not None)


class Unavailable(ValueError):
    """Machine-readable reason only, safe for events."""


# Each worker writes one receipt outside the project copy. No test output is retained.
# Keep the same unittest result class and canonical test IDs used by the verifier.
_UNIT = OBSERVATION_SCRIPT.split('print(flush=True)')[0] + """
Path(sys.argv[3]).write_text(json.dumps(dict(methods=r.methods,subtests=r.subtests,
                                           selections=selected)),encoding="utf8")
sys.exit(0 if n and r.wasSuccessful() else 1)
"""
# unittest discovery also works at a bare project root for watcher-only projects.
_BARE = """import sys, unittest, json
from pathlib import Path
sys.path.insert(0, '.')
selected={}
suites=[unittest.defaultTestLoader.discover('.')]
""" + _UNIT[_UNIT.index('def flatten(suite)'):]

_PYTEST = """
import json, sys
from pathlib import Path
import pytest
sys.path.insert(0, '.')
class Observer:
    def __init__(self):
        self.methods = {}
        self.ambiguous = False
    def pytest_collection_finish(self, session):
        self.methods = dict.fromkeys((item.nodeid for item in session.items), 'N')
        self.ambiguous = len(self.methods) != len(session.items)
    def pytest_runtest_logreport(self, report):
        if report.nodeid not in self.methods:
            self.ambiguous = True
            return
        if report.failed:
            self.methods[report.nodeid] = 'F'
        elif self.methods[report.nodeid] != 'F':
            if report.skipped or hasattr(report, 'wasxfail'):
                self.methods[report.nodeid] = 'S'
            elif report.when == 'call' and report.passed and self.methods[report.nodeid] == 'N':
                self.methods[report.nodeid] = 'P'
observer = Observer()
code = pytest.main(['-q','-p','no:cacheprovider'], plugins=[observer])
if not observer.ambiguous:
    Path(sys.argv[3]).write_text(json.dumps(dict(methods=observer.methods,subtests={})), encoding='utf8')
sys.exit(int(code))
"""


def _local(source, framework, cancel, selectors):
    if framework == 'pytest' and not importlib.util.find_spec('pytest'):
        raise Unavailable('pytest_missing')
    script = _PYTEST if framework == 'pytest' else (
        _UNIT if any(name.startswith('tests/') for name in source) else _BARE)
    with tempfile.TemporaryDirectory(prefix='vcpn-check-') as tmp:
        folder = Path(tmp)
        work = folder / 'project'
        work.mkdir()
        for name, content in source.items():
            path = work / name
            if not path.resolve().is_relative_to(work.resolve()) or path == work:
                raise Unavailable('unsafe_path')
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(content)
        runner, receipt = folder / 'worker.py', folder / 'result.json'
        # Keep potentially long lists of registered selectors out of process arguments.
        runner.write_text('import sys\nsys.argv[1]=' + repr(json.dumps(selectors)) + '\n' + script,
                          encoding='utf8')
        env = {k: v for k, v in os.environ.items()
               if k in ('PATH', 'SYSTEMROOT', 'WINDIR', 'COMSPEC', 'TEMP', 'TMP', 'TMPDIR', 'LANG', 'LC_ALL')}
        env['PYTEST_DISABLE_PLUGIN_AUTOLOAD'] = '1'
        if cancel.is_set():
            raise Unavailable('cancelled')
        with subprocess.Popen([sys.executable, '-I', '-B', '-X', 'utf8', str(runner), '[]', '1', str(receipt)],
                              cwd=work, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                              stderr=subprocess.DEVNULL,
                              creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0)) as child:
            while child.poll() is None:
                if cancel.wait(0.15):
                    child.kill()
                    child.wait()
                    raise Unavailable('cancelled')
        if child.returncode == 5 and framework == 'pytest':
            raise Unavailable('no_tests')
        if (child.returncode not in (0, 1) or not receipt.is_file() or core.is_linklike(receipt)
                or receipt.stat().st_size > core.DEFAULT_LIMITS['max_bytes']):
            raise Unavailable('test_runner')
        checks = core.read_json(receipt)
        if framework == 'unittest':
            selected = checks.pop('selections')
            if selectors and not covers_selection(checks, selectors, selected):
                raise Unavailable('missing_selection')
        elif selectors:
            names = set()
            for identifier in checks['methods']:
                path, *parts = identifier.partition('[')[0].split('::')
                dotted = '.'.join((*Path(path).with_suffix('').parts, *parts))
                names.add(dotted)
            if any(not any(name == s or name.startswith(s + '.') for name in names) for s in selectors):
                raise Unavailable('missing_selection')
        return child.returncode == 0, checks


def run(source, mode, framework, cancel, selectors=()):
    if mode == 'local':
        ok, checks = _local(source, framework, cancel, selectors)
    elif mode == 'hyperv' and framework == 'unittest':
        from .hyperv import HyperVVerifier
        session = os.environ.get('VCPN_HYPERV_SESSION')
        media = os.environ.get('VCPN_HYPERV_MEDIA')
        if not session or not media:
            raise Unavailable('hyperv_missing')
        engine = HyperVVerifier(Path(session), Path(media))
        engine.summary_only = True
        if cancel.is_set():
            raise Unavailable('cancelled')
        ok, kind, _ = engine(source, list(selectors), True)
        if (kind not in ('PASS', 'SEMANTIC') or ok != (kind == 'PASS')
                or engine.last_revision != core.revision(source)):
            raise Unavailable('hyperv_receipt')
        checks = engine.last_checks
        if selectors and not covers_selection(checks, selectors, engine.last_selections):
            raise Unavailable('missing_selection')
    else:
        raise Unavailable('unsupported_mode')
    if not isinstance(checks, dict) or set(checks) != {'methods', 'subtests'}:
        raise Unavailable('bad_receipt')
    if not checks['methods']:
        raise Unavailable('no_tests')
    if not all(isinstance(group, dict) and all(
            isinstance(key, str) and key and mark in ('P', 'F', 'E', 'S', 'N', 'U', 'X')
            for key, mark in group.items()) for group in checks.values()):
        raise Unavailable('bad_receipt')
    return ok, core._pass_ids(checks), sum(len(group) for group in checks.values())
