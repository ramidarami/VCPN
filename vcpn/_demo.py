"""Scripted fixtures only. No runtime model uses this mapping."""
import json
from .core import VCPNError

class ScriptedModel:
    """Deterministic transport fixture, never an LLM or performance benchmark."""
    def __init__(self, identity='fixture-A', behavior='repair'):
        self.identity=identity; self.behavior=behavior
    def complete(self,prompt,node,attempt):
        fixes={
            'discount':('    return total - rate\n','    return total * (1 - rate)\n'),
            'shipping':('    return 5\n','    return 0 if subtotal >= 50 else 5\n'),
        }
        if node['id'] not in fixes: raise VCPNError('fixture only supports bundled demo tasks')
        old,new=fixes[node['id']]
        if self.behavior=='invalid': return 'not JSON',None
        if self.behavior=='repair' and node['id']=='discount' and attempt==1:
            new='    return total + rate\n'
        return json.dumps({'file':node['file'],'old':old,'new':new}),None
