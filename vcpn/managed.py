"""Read-only MCP registration with separate counts and opt-in task disclosure."""
import json
import time

from . import core, workspace as ws
from .connections import Connections
from .progress import Session, NEXT, serve_session


class Managed(Session):
    def __init__(self, workspace, client, share_task=False):
        self.root, self.folder, _ = ws.registered(workspace)
        self.client = client
        self.sharing = share_task
        self._validate()
        super().__init__(self.root, share_task)

    def _validate(self):
        current = ws.settings(self.root, self.folder)
        if current.get('disconnected'):
            raise ValueError('Workspace disconnected.')
        entries = Connections(self.root,self.folder).scan()
        item = next((t for t in entries if t['id']==self.client),None)
        if not item or not item['registered'] or self.sharing and not item['share_task']:
            raise ValueError('MCP registration or task sharing approval missing.')
        return current

    def _seen(self, stage):
        ws.save(self.folder/('seen-'+self.client+'.json'),dict(at=int(time.time()),stage=stage))

    def rpc(self, obj):
        prior = self.state
        result = super().rpc(obj)
        if prior=='negotiated' and self.state=='ready':
            try:
                self._validate()
                self._seen('initialized')
            except Exception:
                pass
        return result

    def call(self, name='vcpn_progress'):
        try:
            cfg = self._validate()
            cap = ws.capsule(self.root)
            if cap['state']=='stale':
                raise ValueError
            self._seen('requested')
            if cap['state']=='workspace':
                from .console import signal
                live = signal(self.folder,'guard')
                result = {'unit':'watch_checks','state':'offline','passed':None,'total':None,'lost':None}
                if live and live.get('revision')==core.revision(core.sources(self.root)):
                    result.update({k:live[k] for k in ('state','passed','total','lost')})
            else:
                result = {k:cap[k] for k in ('done','total','blocked','pending','source_matches')}
            if name==NEXT['name'] and self.sharing:
                if cap['state']=='current':
                    result = cap
                cfg=ws.memory(self.root,self.folder,cfg)
                if cfg['next_task']:
                    result['workspace_next']=cfg['next_task']
                result['workspace_goal'] = cfg['goal']
                result['workspace_decisions'] = cfg['decisions']
            return {'content':[{'type':'text','text':core.canon(result)}],'isError':False}
        except Exception:
            return {'content':[{'type':'text','text':'Workspace unavailable. Check the local registration.'}],
                    'isError':True}


def run(workspace, client, share_task):
    serve_session(Managed(workspace,client,share_task))
