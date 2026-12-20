"""Read-only polling until the controller provides explicit project consent."""
import ast
import re
from pathlib import Path
import threading
import time

from . import core, structural, watch_checks
from .watch_checks import discover, protected
from .watch_store import Store, Snapshot, capsule_contract, capsule_key
from .structure_store import Reference


class Guard:
    interval = 1.0
    debounce = 0.65

    def __init__(self, root: Path, store: Path, emit):
        self._store = Store(root, store)
        self._reference = Reference(self._store)
        self._lock = threading.RLock()
        self._emit = emit
        self._wake = threading.Event()
        self._cancel = threading.Event()
        self._thread = None
        self._manual = False
        self._queued = None
        self._active = False
        self._green = None
        self._observed = set()
        self._armed = False
        self._binding = ''
        self._stamp = None
        self._refresh = 0
        self._chat_paths = frozenset()
        self._chat_symbols = frozenset()
        self._info = dict(state='idle', revision=None, baseline=None, mode='off', framework='unittest',
                          automatic=False, auto_rollback=False, running=False, reason=None,
                          passed=None, total=None, lost=None, can_rollback=False)

    def status(self):
        with self._lock:
            return dict(self._info)

    def structure_status(self):
        with self._lock:
            ref = self._reference
            return dict(**ref.result, seal=ref.seal,
                        rules=ref.contract.rules.copy() if ref.contract else None,
                        busy=self._active or not self._info['running'])

    def chat_mentions(self, prompt):
        words={w.casefold() for w in re.findall(r"[\w./\\-]+",prompt)}
        paths={w.replace('\\','/').strip('.') for w in words}
        with self._lock:
            paths_known,symbols=self._chat_paths,self._chat_symbols
        particles={m[1].casefold().strip('.') for m in re.finditer(
            r'(?<!\w)([\w./\\-]+?)(?:에서|에게|의|을|를|은|는|이|가|에|로|으로|와|과)(?!\w)', prompt)}
        if any('/' in p or '.' in p or len(p)>2 for p in particles & (paths_known | symbols)):
            return True
        if paths & paths_known:
            return True
        marked={name.casefold() for pair in re.findall(r"\x60([\w.]+)\x60|(?<!\w)([\w.]+)\s*\(",prompt)
                for name in pair if name}
        if marked & symbols:
            return True
        code_question=re.search(r'\b(?:function|method|class|symbol|edit|patch|bug|debug|'
                                 r'implementation|regression|test|return|diagnostic)\b|함수|클래스|코드|오류|수정|진단|회귀',
                                 prompt,re.I)
        return bool(code_question and {w.strip('.') for w in words} & symbols)

    def _index_chat(self, source):
        paths=set()
        symbols=set()
        javascript={}
        for name,raw in source.items():
            if protected(name):
                continue
            path=Path(name)
            paths.update((path.name.casefold(),path.as_posix().casefold()))
            if structural.js_file(name):
                javascript[name]=raw
                continue
            if not structural.python_file(name):
                continue
            try:
                module=ast.parse(raw, filename=name)
            except structural.PARSE_ERRORS:
                continue
            symbols.update(n.name.casefold() for n in ast.walk(module) if isinstance(n,structural.DECL))
        symbols.update(structural.js_structural.symbol_names_many(javascript))
        self._chat_paths=frozenset(paths)
        self._chat_symbols=frozenset(symbols)

    def chat_diagnostics(self):
        """Use the same approved local reference as the structure screen."""
        from . import agent
        with self._lock:
            result,_=agent.inspect_reference(self._store,samples={})
            return result

    def structure_action(self, op, data):
        with self._lock:
            if data.get('consent') is not True:
                raise ValueError('Explicit approval required.')
            if self._active or not self._info['running']:
                raise ValueError('Wait until the current check finishes.')
            ref = self._reference
            if data.get('seal') != ref.seal:
                raise ValueError('The structural policy has changed.')
            source = self._store.scan()
            rev = core.revision(source)
            if rev != data.get('revision') or rev != self._info['revision']:
                raise ValueError('Files changed. Review the latest revision.')
            if op == 'structure_accept':
                ref.enable(source, rev, data['rules'])
                self._armed = False
            elif op == 'structure_disable':
                ref.disable()
            elif op in ('structure_restore', 'structure_restore_symbol'):
                symbol = None
                if op == 'structure_restore_symbol':
                    symbol = data.get('symbol')
                    if not isinstance(symbol, str) or not symbol.isidentifier():
                        raise ValueError('Select a function to restore.')
                try:
                    restored = ref.restore(source, data['path'], symbol=symbol)
                except Exception:
                    self._stamp = None
                    self._wake.set()
                    raise ValueError('Restore blocked. Recheck files and baseline.') from None
                # External tests are not run by structural recovery and old test passes expire.
                self._queued = None
                self._manual = False
                self._armed = False
                self._stamp = None
                self._mark('changed', revision=core.revision(restored), passed=None, total=None, lost=None)
            else:
                raise ValueError('Invalid structural action.')
            if ref.result['state'] != 'off':
                self._info['can_rollback'] = False
            self._wake.set()

    def _mark(self, state, reason=None, **changes):
        self._info.update(state=state, reason=reason, can_rollback=False)
        self._info.update(changes)

    def _notify(self, item):
        state = self.structure_status()['state']
        if item['state'] in ('pending', 'changed') and state != 'off':
            self._emit('structure.' + state)
        else:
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
            self._manual = False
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
            self._manual = False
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
            self._manual = True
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
        self._manual = False
        self._store.restore(self._binding, self._info['revision'], good)
        self._reference.inspect(good.files)
        self._index_chat(good.files)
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
        self._index_chat(source)
        # A manual request belongs to the source seen when the button was pressed.
        if self._manual and not first:
            self._manual = False
            self._queued = None
        if self._reference.contract:
            self._reference.result = dict(state='pending')
        if self._info['automatic'] or self._queued is not None or self._reference.contract:
            self._queued = time.monotonic() + self.debounce
        good = self._green
        can = bool(good and self._queued is None and self._reference.result['state']=='off' and rev != good.revision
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
                    self._manual = False
                    if self._reference.contract:
                        self._reference.result = dict(state='unavailable')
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
            ref = self._reference
            if self._queued is None or self._queued > time.monotonic():
                return
            self._queued = None
            mode, framework = self._info['mode'], self._info['framework']
            if ref.contract:
                ref.inspect(source)
            if mode == 'off' or (not self._info['automatic'] and not self._manual):
                self._manual = False
                self._mark('changed')
                return
            if not self._manual and ref.result['state'] not in ('off','intact'):
                self._armed = False
                self._mark('unavailable', 'structure_review', passed=None, total=None, lost=None)
                return
            self._manual = False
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
            if ref.result['state'] not in ('off', 'intact'):
                # Report the real test counts without advancing or restoring a conflicting snapshot.
                self._mark('regression' if lost else 'unavailable', 'structure_review', **scores)
                return
            if ok and total and len(passes) == total and not lost:
                green = Snapshot(rev, key, frozenset(passes), source)
                if green != self._green:
                    self._store.save(self._binding, 'green', green)
                self._green = green
                self._armed = True
                self._mark('passed', baseline=rev, **scores)
                return
            can = bool(good and good.capsule == key and rev != good.revision
                       and source.keys() == good.files.keys()
                       and (ref.contract is None or ref.contract.compare(good.files)['state']=='intact'))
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
