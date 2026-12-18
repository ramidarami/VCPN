"""Read-only polling until the controller provides explicit project consent."""
from pathlib import Path
import threading
import time

from . import core, watch_checks
from .watch_checks import discover, protected
from .watch_store import Store, Snapshot, capsule_contract, capsule_key


class Guard:
    interval = 1.0
    debounce = 0.65

    def __init__(self, root: Path, store: Path, emit):
        self._store = Store(root, store)
        self._lock = threading.RLock()
        self._emit = emit
        self._wake = threading.Event()
        self._cancel = threading.Event()
        self._thread = None
        self._queued = None
        self._active = False
        self._green = None
        self._observed = set()
        self._armed = False
        self._binding = ''
        self._stamp = None
        self._refresh = 0
        self._info = dict(state='idle', revision=None, baseline=None, mode='off', framework='unittest',
                          automatic=False, auto_rollback=False, running=False, reason=None,
                          passed=None, total=None, lost=None, can_rollback=False)

    def status(self):
        with self._lock:
            return dict(self._info)

    def _mark(self, state, reason=None, **changes):
        self._info.update(state=state, reason=reason, can_rollback=False)
        self._info.update(changes)

    def _notify(self, item):
        self._emit('watch.' + item['state'], **{k: item[k] for k in ('reason', 'passed', 'total', 'lost')})

    def configure(self, mode='off', framework='unittest', automatic=False, auto_rollback=False):
        if mode not in ('off', 'local', 'hyperv') or framework not in ('unittest', 'pytest'):
            raise ValueError('unsupported_mode')
        if mode == 'hyperv' and framework != 'unittest':
            raise ValueError('hyperv_unittest_only')
        if type(automatic) is not bool or type(auto_rollback) is not bool:
            raise ValueError('invalid_guard_settings')
        if mode == 'off' and (automatic or auto_rollback):
            raise ValueError('verification_disabled')
        config = dict(mode=mode, framework=framework, automatic=automatic, auto_rollback=auto_rollback)
        with self._lock:
            if self._binding and all(self._info[k] == v for k, v in config.items()):
                return
            binding = core.digest(core.canon([self._store.identity, mode, framework]))
            green = None if mode == 'off' else self._store.load(binding)
            self._cancel.set()
            self._cancel = threading.Event()
            self._green = green
            self._binding = binding
            self._observed = set(green.checks) if green else set()
            self._armed = False
            self._queued = None
            self._mark('watching', revision=None, baseline=green.revision if green else None,
                       passed=None, total=None, lost=None, **config)
            self._wake.set()

    def start(self):
        with self._lock:
            if self._thread and self._thread.is_alive():
                return
            self._cancel = threading.Event()
            self._armed = False
            self._mark('watching', revision=None, running=True, passed=None, total=None, lost=None)
            self._thread = threading.Thread(target=self._loop, name='vcpn-watch', daemon=True)
            self._thread.start()

    def stop(self):
        with self._lock:
            self._cancel.set()
            self._queued = None
            self._mark('idle', running=False)
            self._wake.set()
            thread = self._thread
        if thread and thread != threading.current_thread():
            thread.join(timeout=5)

    def check(self):
        with self._lock:
            if not self._info['running'] or self._info['mode'] == 'off':
                raise ValueError('verification_disabled')
            if self._active:
                raise ValueError('already_checking')
            self._queued = time.monotonic()
            self._mark('pending', passed=None, total=None, lost=None)
            self._wake.set()
            return self.status()

    def rollback(self, expected_revision):
        with self._lock:
            if (not self._info['can_rollback'] or not expected_revision
                    or expected_revision != self._info['revision']):
                raise ValueError('no_current_rollback')
            try:
                self._restore()
            except Exception:
                self._mark('error', 'rollback_blocked')
                raise ValueError('rollback_blocked') from None
            result = self.status()
        self._notify(result)
        return result

    def _restore(self):
        good = self._green
        self._queued = None
        self._store.restore(self._binding, self._info['revision'], good)
        # Publish the expected revision before releasing the lock. Polling cannot
        # observe our intermediate writes and the final image is already known.
        self._observed = set(good.checks)
        self._mark('restored', revision=good.revision, passed=len(good.checks), total=len(good.checks),
                   lost=0)

    def _protected_changed(self, source):
        return self._green and any(source.get(path) != content
                                   for path, content in self._green.files.items() if protected(path))

    def _changed(self, rev, source):
        first = self._info['revision'] is None
        if self._info['automatic'] or self._queued is not None:
            self._queued = time.monotonic() + self.debounce
        good = self._green
        can = bool(good and self._queued is None and rev != good.revision
                   and good.files.keys() == source.keys() and not self._protected_changed(source)
                   and capsule_key(self._store.root) == good.capsule)
        self._mark('pending' if self._queued else 'watching' if first else 'changed',
                   revision=rev, passed=None, total=None, lost=None, can_rollback=can)

    def _loop(self):
        while True:
            with self._lock:
                if not self._info['running']:
                    return
                old = self.status()
            try:
                self._tick()
            except Exception:
                with self._lock:
                    if not self._info['running']:
                        return
                    self._queued = None
                    self._armed = False
                    self._mark('error', 'snapshot_unavailable', revision=None, passed=None, total=None, lost=None)
            with self._lock:
                current = self.status()
                wait = self.interval if self._queued is None else max(0, self._queued - time.monotonic())
            if current != old:
                self._notify(current)
            self._wake.wait(wait)
            self._wake.clear()

    def _tick(self):
        with self._lock:
            if not self._info['running']:
                return
            stamp = self._store.stamp()
            now = time.monotonic()
            if (self._queued is None and self._info['revision'] and stamp == self._stamp
                    and now < self._refresh):
                return
            self._stamp = stamp
            self._refresh = now + 15
            source = self._store.scan()
            rev = core.revision(source)
            if rev != self._info['revision']:
                self._changed(rev, source)
                return
            if self._queued is None or self._queued > time.monotonic():
                return
            self._queued = None
            mode, framework = self._info['mode'], self._info['framework']
            if mode == 'off':
                return
            key, selectors = capsule_contract(self._store.root)
            good = self._green
            if self._protected_changed(source):
                self._mark('unavailable', 'checks_changed', passed=None, total=None, lost=None)
                return
            self._active = True
            cancel = self._cancel
            self._mark('checking', passed=None, total=None, lost=None)
            snapshot = self.status()
        self._notify(snapshot)
        error = None
        try:
            ok, passes, total = watch_checks.run(source, mode, framework, cancel, selectors)
        except watch_checks.Unavailable as exc:
            error = str(exc)
        except Exception:
            error = 'test_runner'
        with self._lock:
            self._active = False
            if cancel.is_set():
                return
            observed = self._store.scan()
            latest = core.revision(observed)
            if latest != rev:
                self._changed(latest, observed)
                return
            if key != capsule_key(self._store.root) or core.revision(source) != rev:
                self._mark('unavailable', 'capsule_changed')
                return
            if error:
                self._mark('unavailable', error)
                return
            lost = len(self._observed - passes)
            self._observed.update(passes)
            scores = dict(passed=len(passes), total=total, lost=lost)
            if ok and total and len(passes) == total and not lost:
                green = Snapshot(rev, key, frozenset(passes), source)
                if green != self._green:
                    self._store.save(self._binding, 'green', green)
                self._green = green
                self._armed = True
                self._mark('passed', baseline=rev, **scores)
                return
            can = bool(good and good.capsule == key and rev != good.revision
                       and source.keys() == good.files.keys())
            self._mark('regression' if lost else 'failed', can_rollback=can, **scores)
            attempt = bool(can and self._armed and lost and self._info['auto_rollback'] and self._info['automatic'])
            failed = self.status()
        if attempt:
            self._notify(failed)
            with self._lock:
                if (not cancel.is_set() and self._info == failed):
                    try:
                        self._restore()
                    except Exception:
                        self._mark('error', 'rollback_blocked')
