"""Show verified helper boundaries without inferring what their values should be."""
import ast
from collections import Counter


def _function(source, path, name):
    if path not in source:
        return None
    statements = ast.parse(source[path]).body
    functions = [f for f in statements if isinstance(f,ast.FunctionDef) and f.name==name]
    if len(functions)==1 and not functions[0].decorator_list:
        return functions[0]
    return None


def helpers(plan, node, source):
    """Stable helper index, shared by the isolated receipt and its renderer."""
    from .interfaces import _public_module
    dependencies = sorted(node.get('depends',()))
    by_id = {n['id']:n for n in plan['nodes']}
    indexed = []
    for key in dependencies:
        dependency = by_id.get(key)
        if not dependency or not _public_module(dependency['file']):
            continue
        path, name = dependency['file'], dependency['symbol']
        fn = _function(source,path,name)
        if fn is not None:
            indexed.append((dependency,fn))
    return indexed


def trace_specs(plan, node, source):
    return tuple((spec['file'],spec['symbol'],fn.lineno) for spec,fn in helpers(plan,node,source))


def _logs(retained):
    """Keep separate line sets and type observations, including at shared sites."""
    from .diagnostics import MAX_FACTS, valid_fact
    facts = retained.get('facts',())
    if not isinstance(facts,(list,tuple)) or len(facts)>MAX_FACTS:
        return []
    logs = []
    for fact in facts:
        if isinstance(fact,dict) and fact.get('event')=='call_boundaries':
            if not valid_fact(fact):
                return []
            if fact not in logs:
                logs.append(fact)
    return logs


def observed_helpers(retained, node, plan, source):
    """Retain only helper identities when the rejected draft is no longer the edit base."""
    indexed = helpers(plan,node,source)
    ids = {c[0] for fact in _logs(retained) for c in fact['calls']}
    return sorted({spec['file']+'::'+spec['symbol'] for i,(spec,_) in enumerate(indexed) if i in ids})


def _may_change(tree, names):
    """Stop at a rebind, container write or method call on a tracked name."""
    for part in ast.walk(tree):
        if isinstance(part,ast.Call) and isinstance(part.func,ast.Attribute):
            target = part.func.value
        elif isinstance(getattr(part,'ctx',None),(ast.Store,ast.Del)):
            target = part
        else:
            continue
        while isinstance(target,(ast.Attribute,ast.Subscript)):
            target = target.value
        if isinstance(target,ast.Name) and target.id in names:
            return True
    return False


def _lineage(fn, call, lines):
    """Show syntax on visited lines. A line set cannot identify a loop iteration."""
    relatives = {ln+fn.lineno-1 for ln in lines}
    bound = set()
    statements = [n for n in ast.walk(fn) if isinstance(n,ast.stmt)]
    counts = Counter(n.lineno for n in statements)
    for item in statements:
        if isinstance(item,(ast.Assign,ast.AnnAssign)) and item.value is call:
            binding = item
            targets = item.targets if isinstance(item,ast.Assign) else (item.target,)
            for target in targets:
                if isinstance(target,ast.Name):
                    bound.add(target.id)
                elif isinstance(target,(ast.Tuple,ast.List)):
                    bound.update(n.id for n in target.elts if isinstance(n,ast.Name))
    if not bound or counts[binding.lineno]!=1 or counts[call.lineno]>1:
        return []
    if any(isinstance(s,(ast.For,ast.AsyncFor,ast.While)) and s.lineno<=call.lineno<=s.end_lineno
           for s in statements):
        # Only an immediately adjacent guard in the same block must pass
        # through this assignment on entry. Do not join separate iterations.
        statements = [after for parent in ast.walk(fn) for _,body in ast.iter_fields(parent)
                      if isinstance(body,list) for before,after in zip(body,body[1:])
                      if before is binding and isinstance(after,ast.If)]
    inputs = {a.id for a in (*call.args,*(kw.value for kw in call.keywords)) if isinstance(a,ast.Name)}
    tracked = bound | inputs
    lines_seen = {}
    for item in sorted((n for n in statements if n.lineno>call.lineno
                        and n.lineno in relatives), key=lambda n:n.lineno):
        if counts[item.lineno]!=1:
            break
        if isinstance(item,(ast.AsyncFor,ast.Try,ast.With,ast.AsyncWith,ast.Match,
                             ast.FunctionDef,ast.AsyncFunctionDef,ast.ClassDef)):
            break
        # A write at the end of a loop can affect its very first guard on the
        # next pass. Inspect the whole loop before quoting anything inside.
        if isinstance(item,(ast.For,ast.While)) and _may_change(item,tracked):
            break
        expression = (item.test if isinstance(item,(ast.If,ast.While)) else
                      item.iter if isinstance(item,ast.For) else item)
        reads = {n.id for n in ast.walk(expression) if isinstance(n,ast.Name) and isinstance(n.ctx,ast.Load)}
        if reads & bound or (isinstance(item,(ast.If,ast.While)) and reads & inputs):
            if isinstance(item,(ast.If,ast.While)):
                text = ('if ' if isinstance(item,ast.If) else 'while ')+ast.unparse(item.test)
            elif isinstance(item,ast.For):
                text = f'for {ast.unparse(item.target)} in {ast.unparse(item.iter)}'
            else:
                text = ast.unparse(item)
            lines_seen[item.lineno] = f'line {item.lineno-fn.lineno+1}: {text}'
        if _may_change(expression,tracked):
            break
    return [value for value in lines_seen.values() if '\n' not in value and len(value)<=180][:3]


def evidence(retained, node, plan, source, *, verified_revision=None):
    """Render a bound call receipt and label syntax separately from observed types."""
    from .core import digest, revision
    if (retained.get('revision')!=(verified_revision or revision(source))
            or retained.get('binding',{}).get('node',node.get('id'))!=node.get('id')):
        return []
    facts = _logs(retained)
    if not facts or retained.get('content')!=source[node['file']].decode():
        return []
    indexed = helpers(plan,node,source)
    fn = _function(source,node['file'],node['symbol'])
    if fn is None:
        return []
    calls = [call for call in ast.walk(fn) if isinstance(call,ast.Call)]
    found = []
    from .navigation import _active_methods
    methods = _active_methods(retained.get('checks') or {'methods':{}},node)
    names = Counter(name.rsplit('.',1)[-1] for name in methods)
    scoped = {digest(name):name.rsplit('.',1)[-1] for name,mark in methods.items() if mark in ('F','E')}
    for ordinal, fact in enumerate(facts,1):
        prefix = f'Failing path {ordinal}. ' if len(facts)>1 else ''
        if 'check_ref' in fact:
            name=scoped.get(fact['check_ref'])
            if not name:
                continue
            if name.isidentifier() and name.isascii() and names[name]==1:
                prefix += f'Public check {name}. '
        for quote in _path_evidence(fn, indexed, calls, fact):
            found.append(prefix+quote)
    return found


def _path_evidence(fn, indexed, calls, fact):
    if fact['executed'][-1]>fn.end_lineno-fn.lineno+1:
        return
    seen = []
    for row in fact['calls']:
        callee, rel, arguments, returned, elements = row
        if callee>=len(indexed) or row in seen:
            continue
        seen.append(row)
        spec, helper = indexed[callee]
        line = rel+fn.lineno-1
        # Multiple calls on one line make syntactic attribution ambiguous.
        sites = [c for c in calls if c.lineno<=line<=c.end_lineno]
        if len(sites)!=1:
            continue
        call = sites[0]
        expr = ast.unparse(call)
        if len(expr)>260:
            continue
        parameters = [a.arg for a in (*helper.args.posonlyargs,*helper.args.args,*helper.args.kwonlyargs)]
        if len(arguments)!=min(len(parameters),12):
            continue
        kinds = ', '.join(f'{p} [{t}]' for p,t in zip(parameters,arguments))
        returns = f'{returned} of ({", ".join(elements)})' if elements else returned
        repeated = any(other[1]==rel and other!=row for other in fact['calls'])
        following = [] if repeated else _lineage(fn,call,fact['executed'])
        quote = f'Line {rel}, {spec["file"]}::{spec["symbol"]}. Draft call: {expr}.'
        quote += f' Observed parameter types: {kinds}. Result type: {returns}.'
        if following:
            quote += ' Later syntax on visited lines: '+' | '.join(following)+'.'
        yield quote
