"""Submit one read-only candidate snapshot to a verified Windows Hyper-V broker."""

import base64
import binascii
import gzip
import json
import os
from pathlib import Path
import re
import secrets
import stat
import time

from ._test_script import OBSERVATION_SCRIPT
from .core import VCPNError, digest, revision, static_check
from .repair_observation import covers_selection, split_receipt, split_selections

ALPINE = ('alpine-virt-3.25.0-x86_64.iso',
          '185c413aa9120a3a44caa6a63f8591fd4780f20a551fd3f9a7c96851f3c83360')
PYTHON = ('cpython-3.12.16+20261201-x86_64-unknown-linux-musl-install_only_stripped.tar.gz',
          'ad900e9a764790468b375d17864924907ff7d35cfeea9d43369f41cacfeddb2d')
PROOF_CHECKS = ('network device absent', 'unprivileged read-only input and disk cap pass',
                'per-user process cap pass', 'address-space cap pass', 'timeout enforced')

WORKER = rb"""
umask 077
worker_status=0
timeout -s KILL 12 su -s /bin/sh nobody -c '
    set -eu
    cd /isolation-input/project
    ulimit -u 1
    ulimit -v 131072
    ulimit -f 32
    ulimit -t 7
    exec /python/bin/python3.12 -I -B -X utf8 /isolation-input/runner.py
' </dev/null >/tmp/result 2>&1 || worker_status=$?
tail -c 24576 /tmp/result > /tmp/vcpn-receipt
checksum=$( { printf '%s:' "$worker_status"; cat /tmp/vcpn-receipt; } | sha256sum )
printf '\nVCPN_TEST_RESULT __NONCE__ %s %.64s ' "$worker_status" "$checksum"
base64 /tmp/vcpn-receipt | tr -d '\n'
printf '\n'
echo 'ISOLATION: trial complete'
sleep 1
poweroff -f
"""


def trial_receipt(prefix, deadline):
    state=prefix.with_suffix('.state')
    serial=prefix.with_suffix('.log')
    while time.monotonic()<deadline:
        try:
            outcome=state.read_text(encoding='utf-8-sig').strip()
            if outcome=='COMPLETE':
                return serial.read_text(encoding='ascii')
            if outcome.startswith('FAILED:'):
                return None
        except (FileNotFoundError, PermissionError):
            # The broker can still hold the Windows write handle after the file appears.
            pass
        time.sleep(0.35)
    return None


class DamagedFrame(ValueError):
    """The attested trial finished but serial transport damaged its one frame."""


def decode_frame(report, nonce):
    frames = [line for line in report.splitlines() if line.startswith('VCPN_TEST_RESULT ')]
    if len(frames) != 1 or not frames[0].startswith(f'VCPN_TEST_RESULT {nonce} '):
        raise VCPNError('missing, duplicate or unrelated verification frame')
    parts = frames[0].split(' ')
    if len(parts) != 5 or not re.fullmatch(r'[0-9]{1,3}',parts[2]):
        raise DamagedFrame('malformed frame')
    _, _, status, checksum, body = parts
    try:
        raw = base64.b64decode(body, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise DamagedFrame('invalid base64') from exc
    if (base64.b64encode(raw).decode('ascii') != body or len(raw)>24576
            or digest(status.encode('ascii') + b':' + raw) != checksum):
        raise DamagedFrame('checksum, encoding or size mismatch')
    return status, raw.decode('utf-8', 'replace')


class HyperVVerifier:
    def __init__(self, session, media):
        if os.name != 'nt':
            raise VCPNError('Hyper-V execution requires a Windows host')
        try:
            from . import _hyperv_media
        except ImportError as error:
            raise VCPNError('install the Hyper-V extra to prepare test media') from error
        self.tools = _hyperv_media
        self.session = session.resolve(strict=True)
        self.check_proof()
        self.alpine = media / ALPINE[0]
        runtime = media / PYTHON[0]
        self.tools.require_digest(self.alpine, ALPINE[1])
        self.tools.require_digest(runtime, PYTHON[1])
        self.runtime = self.tools.package_runtime(runtime)

    def check_proof(self):
        broker = (self.session / 'broker.log').read_text(encoding='utf-8-sig').splitlines()
        proof = (self.session / 'proof.log').read_text(encoding='ascii').splitlines()
        required = (*PROOF_CHECKS, 'trusted probe complete')
        if not broker or broker[-1] != 'VERIFIED_PROOF' or not all(
                f'ISOLATION: {check}' in proof for check in required):
            raise VCPNError('the Hyper-V broker needs a live verified proof')

    def __call__(self, source, test_ids=None, full=False):
        self.last_development = []
        self.last_facts = []
        self.last_visits = None
        self.last_checks = None
        self.last_selections = None
        self.last_revision = None
        self.last_upstream_paths = None
        self.transport_attempts = 0
        syntax = static_check(source)
        if not syntax[0]:
            return syntax
        import msvcrt
        with (self.session / 'submit.lock').open('a+b') as lock:
            lock.seek(0)
            try:
                msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
            except OSError:
                return False, 'INFRA', 'another Hyper-V submission is active'
            start = time.monotonic()
            result = self._verified_submission(source, test_ids, full)
            if getattr(self,'audit',None):
                self.audit('verification', dict(revision=revision(source),receipt=self.last_revision,
                           outcome=result[1], checks=self.last_checks, selectors=test_ids, full=full,
                           transport_attempts=self.transport_attempts,
                           elapsed=time.monotonic()-start), source=source)
            return result

    def _verified_submission(self, source, test_ids, full):
        expected = revision(source)
        for self.transport_attempts in (1, 2):
            if revision(source) != expected:
                return False, 'INFRA', 'source changed during transport recovery'
            try:
                return self.submit(source, test_ids, full)
            except DamagedFrame:
                # Only a frame that failed before any checks were decoded is retryable.
                if self.last_revision is not None or self.last_checks is not None:
                    break
        return False, 'INFRA', 'damaged isolated verification frame'

    def submit(self, source, test_ids, full):
        self.check_proof()
        nonce = secrets.token_hex(16)
        init = self.tools.INIT.split(b"echo 'ISOLATION: trusted probe complete'", 1)[0]
        init += WORKER.replace(b'__NONCE__', nonce.encode('ascii'))
        options = repr(['runner.py', json.dumps(test_ids), str(int(full))])
        from .diagnostics import instrument
        from .properties import instrument as add_properties
        script = add_properties(OBSERVATION_SCRIPT, getattr(self, 'project_probes', ()))
        from . import development
        collect = getattr(self, 'development_feedback', False)
        script = development.instrument(script, collect)
        if getattr(self,'summary_only',False):
            marker = 'r=unittest.TextTestRunner('
            script = script.replace(marker,'Receipt.printErrors = lambda self: None\n'+marker,1)
        script = instrument(script, getattr(self, 'trace_target', None))
        targets = getattr(self, 'upstream_targets', ())
        if targets:
            from .upstream import instrument_paths
            script = instrument_paths(script, targets)
        runner = (f'import sys\nsys.argv = {options}\n' + script).encode('utf-8')
        files = [
            ('init', stat.S_IFREG | 0o755, init),
            ('isolation-input/fixture.txt', stat.S_IFREG | 0o444, b'read-only probe'),
            ('isolation-input/runner.py', stat.S_IFREG | 0o444, runner),
        ]
        dirs = {'isolation-input', 'isolation-input/project'}
        for name, blob in sorted(source.items()):
            parts = name.split('/')
            if any(part in ('.', '..') or not part or ':' in part or '\\' in part or '\0' in part
                   for part in parts):
                return False, 'INFRA', 'unsafe Hyper-V snapshot member'
            path = ['isolation-input', 'project', *parts]
            dirs.update('/'.join(path[:i]) for i in range(1, len(path)))
            files.append(('/'.join(path), stat.S_IFREG | 0o444, blob))
        files[:0] = [(name, stat.S_IFDIR | 0o755, b'') for name in sorted(dirs)]
        overlay = self.runtime + gzip.compress(self.tools.newc(files), mtime=0)

        index = 1
        while (self.session / f'trial-{index}.sha256').exists():
            index += 1
        prefix = self.session / f'trial-{index}'
        iso = prefix.with_suffix('.iso')
        temp_iso = prefix.with_suffix('.build')
        temp_iso.unlink(missing_ok=True)
        self.tools.build_iso(self.alpine, temp_iso, overlay)
        image_hash = digest(temp_iso.read_bytes())
        os.replace(temp_iso, iso)
        ready = prefix.with_suffix('.ready')
        ready.write_text(image_hash, encoding='ascii')
        os.replace(ready, prefix.with_suffix('.sha256'))
        report = trial_receipt(prefix, time.monotonic() + 70)
        if report is None:
            return False, 'INFRA', 'Hyper-V trial did not complete'
        if len(report) > 34816 or not all(f'ISOLATION: {check}' in report.splitlines() for check in PROOF_CHECKS):
            return False, 'INFRA', 'Hyper-V trial boundary did not attest'
        try:
            status, output = decode_frame(report, nonce)
        except VCPNError as exc:
            return False, 'INFRA', str(exc)
        if status not in ('0', '1'):
            return False, 'INFRA', f'isolated test process exited {status}'
        self.last_checks, output = split_receipt(output)
        self.last_selections, output = split_selections(output)
        if targets:
            from .upstream import split_paths
            self.last_upstream_paths, output = split_paths(output, targets, self.last_checks)
        if getattr(self, 'trace_target', None):
            from .diagnostics import split_facts, split_visits
            self.last_facts, output = split_facts(output)
            self.last_visits, output = split_visits(output)
        if self.last_selections is None or not covers_selection(
                self.last_checks, test_ids or (), self.last_selections):
            return False, 'INFRA', 'isolated test observation is missing or invalid'
        self.last_revision = revision(source)
        if collect:
            self.last_development = development.extract(output, self.last_checks, self.last_selections)
        passed = status == '0' and bool(re.search(r'^Ran [1-9]\d* tests? ', output, re.MULTILINE))
        return passed, 'PASS' if passed else 'SEMANTIC', output[-3000:]
