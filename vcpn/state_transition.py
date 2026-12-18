"""Find updates that leave a checked return field from an earlier state."""
import ast
from dataclasses import dataclass
import re

from . import core, navigation
from .call_contracts import helpers
from .diagnostics import valid_fact
from .interfaces import _body, goal_sentences
from .value_flow import trace_value


@dataclass(frozen=True)
class Transition:
    field: str
    prior_line: int
    later_line: int
    helper: str
    siblings: tuple
    clauses: tuple
    skipped: str = ''

    def guidance(self, source_lines):
        prior = source_lines[self.prior_line-1].strip()
        later = source_lines[self.later_line-1].strip()
        related = ', '.join(repr(field) for field in self.siblings)
        return (f'The failing check reads returned field {self.field!r}. On that execution, its last '
                f'tracked producer was line {self.prior_line}, {prior}. '
                f'After that, line {self.later_line} called {self.helper}, {later}. '
                f'{self.skipped}'
                f'The later call supplies returned fields {related}, while {self.field!r} still '
                'comes from before that update. Reconcile the fields at that state transition. '
                'Check the value after the observed update, even if a later conditional is skipped. '
                'Preserve cases where the earlier value still applies.\n'
                'Applicable public contract:\n'+'\n'.join(self.clauses))

    def fresh_guidance(self):
        return (f'A previous verified draft combined the old {self.field!r} with other output fields '
                'calculated after a state update. Decide which fields remain valid after each update '
                'and check that the returned state is consistent on each path.\n'
                'Applicable public contract:\n'+'\n'.join(self.clauses))


def _skipped_write(fn, output, call_line, path):
    """Locate an unexecuted output write guarded by a pre-update variable."""
    if not isinstance(output,ast.Name):
        return ''
    executed=set(path['executed'])
    calls=[s for s in fn.body if isinstance(s,ast.Assign) and s.lineno==call_line
           and isinstance(s.value,ast.Call)]
    if len(calls)!=1:
        return ''
    inputs={n.id for arg in calls[0].value.args for n in ast.walk(arg) if isinstance(n,ast.Name)}
    for branch in fn.body:
        if not (isinstance(branch,ast.If) and call_line<branch.lineno<path['line']
                and branch.lineno in executed and branch.body[0].lineno not in executed):
            continue
        test=branch.test
        var=test.operand if isinstance(test,ast.UnaryOp) and isinstance(test.op,ast.Not) else test
        if not isinstance(var,ast.Name) or var.id not in inputs:
            continue
        if any(isinstance(n,ast.Name) and n.id==var.id and isinstance(n.ctx,(ast.Store,ast.Del))
               and call_line<=n.lineno<branch.lineno and n.lineno in executed for n in ast.walk(fn)):
            continue
        if any(isinstance(s,ast.Assign) and any(isinstance(t,ast.Name) and t.id==output.id
               for t in s.targets) for s in _body(branch)):
            return (f"The executed guard {ast.unparse(test)!r} at line {branch.lineno} skipped a "
                    f"write to {output.id}. It checks {var.id}, an input to the earlier call. "
                    "Re-evaluate the condition from the updated state before guarding that write. ")
    return ''


def observe(data, node, draft):
    """Only report a shared-state risk if a later observed call feeds a sibling."""
    facts = draft.receipt.get('facts', ())
    paths = [f for f in facts if isinstance(f,dict) and f.get('event')=='return_path' and valid_fact(f)]
    call_logs = [f for f in facts if isinstance(f,dict) and f.get('event')=='call_boundaries' and valid_fact(f)]
    if len(paths)!=1 or len(call_logs)!=1 or paths[0]['executed']!=call_logs[0]['executed']:
        return None
    path = paths[0]
    flow = navigation.field_flow(draft.evidence(node),node)
    if not flow:
        return None
    field = flow['field']
    clauses = tuple(sentence for sentence in goal_sentences(node['goal'])
                    if re.search(r'\b'+re.escape(field)+r'\b',sentence))
    if not clauses:
        return None
    module = draft.source[node['file']].decode()
    _,full,_ = core.find_symbol(module,node['symbol'])
    fn = ast.parse(full).body[0]
    returns = [n.value for n in ast.walk(fn) if isinstance(n,ast.Return) and n.lineno==path['line']]
    if len(returns)!=1 or not isinstance(returns[0],ast.Dict):
        return None
    sibling_lines = {}
    field_expr = None
    direct_outputs = set()
    for key,value in zip(returns[0].keys,returns[0].values):
        if isinstance(key,ast.Constant) and key.value==field:
            field_expr=value
        if isinstance(key,ast.Constant) and type(key.value) is str and key.value!=field:
            sibling_lines[key.value]=trace_value(module,node['symbol'],[key.value],path)
            if isinstance(value,ast.Name):
                direct_outputs.add(key.value)
    indexed = helpers(data['plan'],node,draft.source)
    prior = max(flow['lines'])
    choices = []
    for index,line,_,_,_ in call_logs[0]['calls']:
        siblings=tuple(name for name,lines in sibling_lines.items() if line in lines)
        if prior<line<path['line'] and siblings and index<len(indexed):
            helper=indexed[index][0]
            direct = sum(name in direct_outputs and max(sibling_lines[name])==line for name in siblings)
            witness = Transition(field,prior,line,helper['file']+'::'+helper['symbol'],siblings,clauses,
                                 _skipped_write(fn,field_expr,line,path))
            choices.append(((direct,len(siblings),-line),witness))
    return max(choices,key=lambda item: item[0])[1] if choices else None
