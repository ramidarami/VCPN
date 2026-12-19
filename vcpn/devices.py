"""User-level integration choices. Runtime secrets and live routes stay project-local."""
import os
import http.client
import json
import re
import secrets
from contextlib import contextmanager

from . import core, engine_discovery, user_apps, user_mcp, workspace as ws
from .relay import Relay


@contextmanager
def _lock():
    folder = ws.home().parent / 'universal'
    for path in (folder.parent,folder):
        path.mkdir(exist_ok=True,mode=0o700)
        if path.resolve()!=path or core.is_linklike(path):
            raise ValueError('Unsafe user connection store.')
        if os.name!='nt' and (path.stat().st_uid!=os.getuid() or path.stat().st_mode & 0o077):
            raise ValueError('User connection storage must be private.')
    with ws.exclusive(folder):
        yield


def _registry():
    return ws.home().parent/'universal'/'engines.json'


def _saved():
    path = _registry()
    if path.parent.resolve()!=path.parent:
        raise ValueError('Invalid connection store.')
    rows = ws.load(path,{})
    for k, row in rows.items():
        if k!='engine-'+ws.check_endpoint(row['origin']).rsplit(':',1)[1]:
            raise ValueError('Invalid engine registration.')
    return rows


def _save(rows):
    if rows:
        ws.save(_registry(), rows)
    else:
        ws.private(_registry()).unlink(missing_ok=True)


def disconnect_profiles():
    """Refuse to uninstall while a managed profile cannot be restored."""
    if not (ws.home().parent/'universal').exists():
        return
    with _lock():
        for adapter in (user_apps,user_mcp):
            for name in adapter.registered():
                adapter.disconnect(name)
            if adapter.registered():
                raise ValueError('Unresolved user profile. Uninstall cancelled.')
        _save({})


class Devices:
    def __init__(self,service):
        self.service=service
        self.sessions={}
        self.primary=''

    def _inventory(self):
        s=self.service
        clients=[dict(row,kind='mcp') for row in user_mcp.scan(s.root,s.connections.scan())]
        apps=[dict(row,kind='app') for row in user_apps.scan()]
        engines=engine_discovery.find(_saved(),s.config['upstream'],self.sessions,user_apps.engine_origins())
        if s.relay:
            for row in engines:
                row.update(status='conflict',reason='Stop the single-engine route before linking engines.')
        items=engines+clients+apps
        if len(set(r['id'] for r in items))!=len(items):
            raise ValueError('Conflicting connection names.')
        return {r['id']:r for r in items}

    def report(self):
        rows=self._inventory()
        return dict(items=[{k:v for k,v in r.items() if not k.startswith('_')} for r in rows.values()],
                    active=self.primary,project=self.service.root.name)

    def _options(self,name,owner,origin,credential):
        service=self.service
        service._ensure()
        current=self.sessions.get(name)
        if (not current or current['owner']!=owner or
                engine_discovery.listener(int(origin.rsplit(':',1)[1]))!=owner):
            raise ValueError('Engine listener changed. Reconnect from the console.')
        return dict(upstream=origin,upstream_credential=credential,inject=service.config['inject'],
                    strength=service.config['strength'],
                    context_mode=service.config.get('context_mode','on' if service.config['inject'] else 'off'))

    def _open(self,row,credential):
        name,origin,owner=row['id'],row['origin'],row['_owner']
        method=row['_method']
        if row['auth_required']:
            if not isinstance(credential,str) or not re.fullmatch(r'[A-Za-z0-9._~+/=-]+',credential):
                raise ValueError('Provide the local engine key for this session.')
            if engine_discovery.listener(int(origin.rsplit(':',1)[1]))!=owner:
                raise ValueError('Listener changed. Refresh and retry.')
            method,current=engine_discovery.probe(origin,credential,2)
            if method not in ('ollama','openai') or current!=owner:
                raise ValueError('The local engine did not confirm access.')
        elif credential:
            raise ValueError('Unexpected credential for this engine.')
        key=secrets.token_urlsafe(32)
        relay=Relay(0,key,lambda:self._options(name,owner,origin,credential),self.service.context,
                    lambda event,**details:self.service.emit(event,engine=name,**details),
                    relevant=self.service.relevant)
        relay.start()
        self.sessions[name]=dict(label=row['label'],origin=origin,owner=owner,method=row['_method'],
                                 endpoint='http://127.0.0.1:'+str(relay.port),relay=relay,key=key,
                                 protocol=method)

    def _verify(self,name):
        """Check the complete authenticated route without loading a model."""
        current=self.sessions[name]
        api=current['protocol']=='ollama'
        conn=http.client.HTTPConnection('127.0.0.1', current['relay'].port,timeout=4)
        try:
            conn.request('GET','/api/version' if api else '/v1/models',
                         headers={'Authorization':'Bearer '+current['key']})
            r=conn.getresponse()
            if r.status!=200:
                raise ValueError('Engine did not accept this connection.')
            data=json.loads(r.read(524288))
            if not isinstance(data,dict) or not (isinstance(data.get('version'),str) if api
                                                else isinstance(data.get('data'),list)):
                raise ValueError('Unexpected response from engine.')
        finally:
            conn.close()

    def close(self):
        self.service.share_diagnostics = False
        for name in list(self.sessions):
            self.sessions.pop(name)['relay'].stop()
        self.primary=''

    def _apply(self,items,chosen,primary):
        engines=[items[name] for name in chosen if items[name]['kind']=='engine']
        apps=[name for name in chosen if items[name]['kind']=='app']
        primary=primary or self.primary or (engines[0]['id'] if engines else '')
        if ((apps and not primary) or (primary and primary not in self.sessions
                and primary not in [row['id'] for row in engines])):
            raise ValueError('Choose an approved primary API.')
        if apps and primary in self.sessions and items[primary]['status']!='registered':
            raise ValueError('Recheck the selected engine.')
        old=_saved()
        rollback=[]
        added=[]
        try:
            saved=old.copy()
            for row in engines:
                name=row['id']
                self._open(row,chosen[name].get('credential',''))
                added.append(name)
                self._verify(name)
                saved[name]=dict(origin=row['origin'],label=row['label'],method=row['_method'])
            for name in chosen:
                if items[name]['kind']!='mcp':
                    continue
                rollback.append((user_mcp,name))
                user_mcp.connect(name,items[name]['fingerprint'])
            for name in apps:
                target=self.sessions[primary]
                rollback.append((user_apps,name))
                user_apps.connect(name,items[name]['fingerprint'],target['endpoint'],target['key'])
            if added and self.service.config['inject']:
                self.service._write(dict(self.service.config,inject=False,context_mode='off'))
            if saved!=old:
                _save(saved)
            self.primary=primary
            if added:
                self.service.share_diagnostics=self.service.config.get('context_mode')=='auto'
        except Exception as exc:
            blocked=False
            for adapter,name in reversed(rollback):
                try:
                    if name in adapter.registered():
                        adapter.disconnect(name)
                except Exception:
                    blocked=True
            for name in added:
                self.sessions.pop(name)['relay'].stop()
            if blocked:
                raise ValueError('Some settings changed during approval. Backups retained for recovery.') from None
            raise ValueError('Application failed. New connections rolled back. Refresh and check conflicts.') from exc

    def _remove(self,items,chosen):
        saved=_saved()
        for name in chosen:
            adapter={'mcp':user_mcp,'app':user_apps}.get(items[name]['kind'])
            if adapter:
                adapter.disconnect(name)
        for name in chosen:
            if items[name]['kind']=='engine':
                if name in self.sessions:
                    self.sessions.pop(name)['relay'].stop()
                saved.pop(name,None)
        _save(saved)
        if self.primary not in self.sessions:
            self.primary=next(iter(self.sessions),'')
        if not self.sessions:
            self.service.share_diagnostics = False

    def action(self,op,data):
        if op=='devices':
            return self.report()
        if op=='device_key':
            return {'key':self.sessions[data['id']]['key']}
        if data.get('consent') is not True:
            raise ValueError('Review and approve selected connections first.')
        with _lock():
            rows=self._inventory()
            if op=='select_engine':
                name=data['id']
                if name not in self.sessions or rows[name]['status']!='registered':
                    raise ValueError('Select an active engine.')
                self.primary=name
            else:
                selected=data['selected']
                if not isinstance(selected,list) or not selected or any(not isinstance(x,dict) for x in selected):
                    raise ValueError('Select one or more connections.')
                chosen={x['id']:x for x in selected}
                if len(chosen)!=len(selected):
                    raise ValueError('Duplicate selection.')
                for name,x in chosen.items():
                    row=rows.get(name)
                    if not row or not row['fingerprint'] or x.get('fingerprint')!=row['fingerprint']:
                        raise ValueError('Selection changed. Refresh and review again.')
                    if op=='apply_devices':
                        if row['status']!='available' or name in self.sessions:
                            raise ValueError('Unavailable or conflicting connection.')
                    elif not row['registered'] or (row['status']=='conflict' and row['kind']!='engine'):
                        raise ValueError('Cannot remove this entry safely.')
                if op=='apply_devices':
                    self._apply(rows,chosen,data.get('primary',''))
                elif op=='remove_devices':
                    if any(r.get('engine') in chosen for r in self.service.activity.read()['active']):
                        raise ValueError('Wait until the active request completes.')
                    self._remove(rows,chosen)
                else:
                    raise ValueError('Unknown connection operation.')
            self.service.emit('console.'+op)
        return self.report()
