"""One approved developer workspace per running service. No browser can change roots."""
from collections import deque
import json
import re
import threading
import time

from . import core, workspace as ws


class Activity:
    def __init__(self):
        self.lock = threading.Lock()
        self.events = deque(maxlen=80)
        self.active = {}
        self.counts = dict(requests=0, injected=0, completed=0, errors=0, code_blocks=0,
                           input_tokens=0, output_tokens=0, unknown=0)
        self.last = None
        self.seq = 0

    def emit(self, kind, *, at=None, **record):
        with self.lock:
            self.seq += 1
            rid = record.get('request_id')
            if kind == 'relay_request':
                self.counts['requests'] += 1
                self.counts['injected'] += int(record['injected'])
                self.active[rid] = dict(record)
            elif kind == 'relay_usage':
                if rid in self.active:
                    self.active[rid].update(record)
                return
            elif kind == 'relay_response':
                self.active.pop(rid, None)
                self.last = dict(record)
                self.counts['completed' if record['outcome']=='done' else 'errors'] += 1
                for key in ('input_tokens','output_tokens','code_blocks'):
                    self.counts[key] += record.get(key) or 0
                if any(record.get(k) is None for k in ('input_tokens','output_tokens')):
                    self.counts['unknown'] += 1
            self.events.appendleft(dict(seq=self.seq, at=at if at is not None else int(time.time()),
                                        kind=kind, **record))

    def read(self):
        with self.lock:
            return dict(**self.counts, last=self.last, active=[dict(v) for v in self.active.values()],
                        events=list(self.events), seq=self.seq)


def _string(value):
    if not isinstance(value,str):
        raise ValueError('Expected text.')
    return value.strip()


def _bool(value):
    if type(value) is not bool:
        raise ValueError('Expected a toggle.')
    return value


class Service:
    def __init__(self, root, folder):
        from .watch import Guard, discover
        from .connections import Connections
        self.root, self.folder = root, folder
        self.lock = threading.RLock()
        self.activity = Activity()
        self.emit = self.activity.emit
        self.config = ws.settings(root, folder)
        self.connections = Connections(root, folder)
        self.guard = Guard(root, folder, self.emit)
        self.discovery = discover(root)
        if self.config['mode']=='off' and self.discovery['framework']:
            self.config['framework'] = self.discovery['framework']
        self.relay = None
        self.engines = []
        self.confirmed = False
        self.share_diagnostics = False
        self.running = False
        self.seen = {}
        self.clients = self.connections.scan()
        from .devices import Devices
        self.devices = Devices(self)

    def _ensure(self):
        if ws.binding(self.root) != self.config['directory']:
            raise ValueError('Project replaced. Close the console.')

    def _write(self, config):
        ws.save(self.folder/'settings.json', config)
        self.config = config

    def _options(self):
        self._ensure()
        if not self.confirmed:
            raise ValueError('Confirm the upstream for this session.')
        return self.config.copy()

    def memory(self):
        return ws.memory(self.root,self.folder,self.config)

    def relevant(self, prompt):
        self._ensure()
        if prompt and re.search(
                r'(?:프로젝트|작업공간|저장소|코드)(?:와|과|랑|하고|에)?\s*(?:상관\s*없|관련\s*없|무관)|'
                r'\b(?:unrelated to|nothing to do with|not about)\s+(?:(?:the|our|this|my)\s+)?'
                r'(?:project|workspace|repo|codebase|code)\b',prompt,re.I):
            return False
        return bool(prompt and (self.guard.chat_mentions(prompt) or re.search(
            r'\b(?:this|our|current|bound)\s+(?:project|workspace|repository|repo|codebase|code|design|implementation)\b|'
            r'\bproject\s+(?:goal|context|constraints|architecture|tracking label)\b|'
            r'(?:이|현재|우리)\s*(?:프로젝트|작업공간|저장소|코드)|프로젝트\s*(?:목표|문맥|맥락|제약|설계)|'
            r'저장\s*(?:후\s*)?(?:진단|오류)|\bsaved\s+(?:source\s+)?(?:feedback|diagnostics)\b',
            prompt,re.I)))

    def context(self, strength):
        self._ensure()
        note=ws.public_memory(self.memory(), ws.capsule(self.root), self.guard.status(), strength)
        if not self.share_diagnostics:
            return note
        from . import agent,core
        try:
            report=self.guard.chat_diagnostics()
        except Exception:
            self.emit('relay_diagnostics', outcome='unavailable')
            return note
        if not report.get('baseline'):
            return note
        issues=report.get('issues',[])
        content=json.loads(note) if note else {}
        if issues:
            content['saved_source_feedback']=agent._edit_feedback(report)
        else:
            content['saved_source_feedback']=dict(revision=report['revision'],state=report['state'],
                                                  scope=report['scope'])
        self.emit('relay_diagnostics',revision=report['revision'], outcome=report['state'], findings=len(issues))
        return core.canon(content)

    def _configure(self, cfg):
        self.guard.configure(**{k:cfg[k] for k in ('mode','framework','automatic','auto_rollback')})

    def _start_proxy(self, cfg):
        from .relay import Relay
        if self.relay is None:
            server = Relay(cfg['port'],cfg['key'],self._options,self.context,self.emit,relevant=self.relevant)
            try:
                server.start()
            except OSError as e:
                raise ValueError('Local proxy port busy. Stop the other listener or select another port.') from e
            self.relay = server
            cfg['port'] = server.port

    def start(self):
        with self.lock:
            self._ensure()
            self._configure(self.config)
            self.guard.start()
            self.running = True
            self.emit('service.ready')

    def stop(self):
        with self.lock:
            self.running = False
            self.confirmed = False
            self.share_diagnostics = False
            self.devices.close()
            if self.relay:
                self.relay.stop()
                self.relay = None
            self.guard.stop()

    def action(self, op, data):
        with self.lock:
            self._ensure()
            if op in ('devices','apply_devices','remove_devices','select_engine','device_key'):
                return self.devices.action(op,data)
            cfg = dict(self.config)
            if op == 'memory':
                with ws.exclusive(self.folder,agent_only=True):
                    current=self.memory()
                    if data.get('memory_version',current['memory_version'])!=current['memory_version']:
                        raise ValueError('Project notes changed. Reopen the editor and review the latest notes.')
                    goal,notes=_string(data['goal']),_string(data['decisions'])
                    if current['shared_memory']:
                        from .agent import _note
                        if data.get('share') is not True:
                            raise ValueError('Confirm sharing this edit with the registered agent in the console.')
                        record=ws.load(self.folder/'agent.json')
                        record.update(goal=_note(goal),decisions=[_note(line) for line in notes.splitlines() if line.strip()])
                        ws.save(self.folder/'agent.json',record)
                    else:
                        cfg.update(goal=goal, decisions=notes)
                        self._write(cfg)
            elif op == 'engine':
                if self.devices.sessions:
                    raise ValueError('Pause the connected engines before choosing a manual upstream.')
                origin = ws.check_endpoint(_string(data['upstream']))
                if data.get('trust') is not True:
                    raise ValueError('Confirm an operator-controlled, local-only engine first.')
                if origin == 'http://127.0.0.1:' + str(cfg['port']):
                    raise ValueError('A proxy cannot be its own upstream.')
                if self.relay and origin!=cfg['upstream'] and self.activity.read()['active']:
                    raise ValueError('Wait for the current generation to finish.')
                if origin != cfg['upstream']:
                    cfg['inject'] = False
                    if cfg.get('context_mode')=='on':
                        cfg['context_mode']='off'
                self.share_diagnostics = cfg.get('context_mode')=='auto'
                cfg['upstream'] = origin
                self._start_proxy(cfg)
                if origin == 'http://127.0.0.1:' + str(cfg['port']):
                    self.relay.stop()
                    self.relay = None
                    raise ValueError('Choose another port.')
                self._write(cfg)
                self.confirmed = True
            elif op == 'disable':
                self.devices.close()
                self.confirmed = False
                self.share_diagnostics = False
                if self.relay:
                    self.relay.stop()
                    self.relay = None
                self._write(dict(cfg, inject=False, context_mode='off'))
            elif op == 'key':
                if self.devices.primary:
                    return {'key':self.devices.sessions[self.devices.primary]['key']}
                if not self.confirmed or not self.relay:
                    raise ValueError('Start the proxy first.')
                return {'key': cfg['key']}
            elif op == 'context':
                if data['strength'] not in ('minimal','standard','strict'):
                    raise ValueError('Unknown context strength.')
                mode=data.get('mode')
                if mode is None:
                    mode='on' if _bool(data['inject']) else 'off'
                if mode not in ('auto','on','off'):
                    raise ValueError('Unknown context mode.')
                if mode!='off' and not (self.confirmed or self.devices.primary):
                    raise ValueError('Confirm your upstream first.')
                self._write(dict(cfg,strength=data['strength'],inject=mode=='on',context_mode=mode))
                if mode=='off' or (mode=='on' and cfg.get('context_mode')=='auto'):
                    self.share_diagnostics=False
                elif mode=='auto' and cfg.get('context_mode')!='auto':
                    self.share_diagnostics=True
            elif op == 'chat_diagnostics':
                enabled=_bool(data['enabled'])
                if enabled and (data.get('consent') is not True or not (cfg['inject'] or cfg.get('context_mode')=='auto') or
                                not (self.confirmed or self.devices.primary) or
                                not self.guard.chat_diagnostics().get('baseline')):
                    raise ValueError('Enable context sharing and approve the current Python reference first.')
                self.share_diagnostics=enabled
            elif op == 'watch':
                mode, framework = data['mode'], data['framework']
                auto, restore = _bool(data['automatic']), _bool(data['auto_rollback'])
                if mode not in ('off','local','hyperv') or framework not in ('unittest','pytest'):
                    raise ValueError('Unknown verification mode.')
                if mode == 'local' and (cfg['mode']!='local' or framework!=cfg['framework']) and data.get('trust') is not True:
                    raise ValueError('Local tests need explicit trust for this project and runner.')
                if mode=='off' and (auto or restore) or restore and not auto:
                    raise ValueError('Enable tests before automatic rollback.')
                if restore and (not cfg['auto_rollback'] or mode!=cfg['mode'] or framework!=cfg['framework']):
                    if data.get('consent') is not True:
                        raise ValueError('Automatic rollback needs separate confirmation.')
                if mode=='hyperv' and framework=='pytest':
                    raise ValueError('The isolated guest supports unittest only.')
                if mode=='local' and framework=='pytest' and not self.discovery['pytest_available']:
                    raise ValueError('Install pytest in this Python environment first.')
                cfg.update(mode=mode, framework=framework, automatic=auto, auto_rollback=restore,
                           trusted_python=ws.interpreter() if mode=='local' else None)
                self._configure(cfg)
                try:
                    self._write(cfg)
                except Exception:
                    self._configure(self.config)
                    raise
            elif op == 'check':
                self.guard.check()
            elif op in ('structure_accept', 'structure_disable', 'structure_restore', 'structure_restore_symbol'):
                self.guard.structure_action(op, data)
            elif op == 'rollback':
                if not data.get('revision') or data.get('consent') is not True:
                    raise ValueError('Review the revision before restoring.')
                self.guard.rollback(data['revision'])
            elif op == 'discover':
                from .watch import discover
                self.engines = ws.detect_engines(self.config['upstream'])
                self.discovery = discover(self.root)
                self.clients = self.connections.scan()
            elif op in ('connect','disconnect'):
                name = data['id']
                if name not in {item['id'] for item in self.clients} or data.get('consent') is not True:
                    raise ValueError('Confirm the selected host first.')
                try:
                    if op=='connect':
                        from . import user_mcp
                        if name in user_mcp.registered():
                            raise ValueError('Already registered in the user profile. Remove it there first.')
                        self.connections.connect(name, _bool(data.get('share_task', False)))
                    else:
                        self.connections.disconnect(name)
                        ws.private(self.folder/('seen-'+name+'.json')).unlink(missing_ok=True)
                        self.seen.pop(name,None)
                finally:
                    self.clients = self.connections.scan()
            else:
                raise ValueError('Unknown operation.')
            self.emit('console.'+op)
            return {'ok':True}

    def status(self):
        with self.lock:
            self._ensure()
            self.clients = self.connections.scan()
            cfg = {k:v for k,v in self.config.items() if k not in ('key','directory','trusted_python')}
            cfg.setdefault('context_mode','on' if cfg['inject'] else 'off')
            cfg.update(self.memory())
            cfg['chat_diagnostics']=self.share_diagnostics
            attached = []
            for client in self.clients:
                k = client['id']
                signal = ws.load(self.folder/('seen-'+k+'.json')) if client['registered'] else None
                if signal and signal != self.seen.get(k):
                    self.seen[k] = signal
                    self.emit('mcp.'+signal['stage'], client=k, at=signal.get('at'))
                attached.append(dict(client, seen=signal))
            from . import user_mcp
            profiles=user_mcp.contacts(self.root,self.clients)
            for entry in profiles:
                k='user-'+entry['id']
                signal=entry['seen']
                if signal and self.seen.get(k)!=signal:
                    self.seen[k]=signal
                    self.emit('mcp.'+signal['stage'],client=entry['id'],at=signal['at'])
            current=self.devices.sessions.get(self.devices.primary)
            if current:
                cfg['upstream']=current['origin']
            proxy=current['relay'] if current else self.relay
            return dict(name=self.root.name, config=cfg, id=self.folder.name, probe=self.engines,
                        engines_confirmed=self.confirmed or bool(current), proxy=proxy.port if proxy else None,
                        guard=self.guard.status(), discovery=self.discovery, activity=self.activity.read(),
                        structure=self.guard.structure_status(),
                        clients=attached, profiles=profiles, engine_count=len(self.devices.sessions),
                        capsule=ws.capsule(self.root))
