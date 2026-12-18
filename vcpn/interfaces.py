"""Read-only navigation index over public modules, never over tests."""
import ast
from collections import Counter
import re
import symtable
from .body import split_function
from .core import find_symbol


def _shape(value):
    """Describe only explicit, literal interface structure, never inferred semantics."""
    if isinstance(value, ast.Dict):
        return 'dict'
    if isinstance(value, ast.Tuple) and not any(isinstance(v, ast.Starred) for v in value.elts):
        return f'tuple of {len(value.elts)}'
    if isinstance(value, ast.List):
        return 'list'
    if isinstance(value, ast.Constant) and value.value is None:
        return 'None'
    return None


def _body(tree):
    todo = list(tree.body)
    while todo:
        part = todo.pop()
        if isinstance(part, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda, ast.ClassDef)):
            continue
        yield part
        todo.extend(ast.iter_child_nodes(part))


def _direct_use(call, parent, text):
    """Quote explicit consumption only. A call used as an index is not indexed."""
    if isinstance(parent, (ast.Subscript, ast.Attribute)) and parent.value is call:
        return ast.unparse(parent)
    if (isinstance(parent, ast.Assign) and parent.value is call and len(parent.targets) == 1
            and isinstance(parent.targets[0], (ast.List, ast.Tuple))):
        if parent.lineno == parent.end_lineno:
            return ast.get_source_segment(text, parent)
        return ast.unparse(parent)
    return ''


def _shadowed_in_comprehension(expr, parents, root):
    while expr in parents:
        expr = parents[expr]
        if isinstance(expr, (ast.ListComp, ast.SetComp, ast.DictComp, ast.GeneratorExp)):
            if any(isinstance(n, ast.Name) and n.id == root and isinstance(n.ctx, ast.Store)
                   for g in expr.generators for n in ast.walk(g.target)):
                return True
    return False


def _uses(path, text, node):
    tree = ast.parse(text)
    module = node['file'][:-3].replace('/', '.')
    names = {node['symbol']} if path == node['file'] else set()
    for item in tree.body:
        if isinstance(item, ast.ImportFrom) and not item.level and item.module == module:
            names.update(i.asname or i.name for i in item.names if i.name == node['symbol'])
        if isinstance(item, ast.Import):
            names.update((i.asname or i.name)+'.'+node['symbol'] for i in item.names if i.name == module)
    if not names:
        return
    # A spelling alone is not evidence of a call to this module's binding.
    imports = Counter(alias.asname or alias.name.split('.')[0] for stmt in _body(tree)
                      if isinstance(stmt, (ast.Import, ast.ImportFrom)) for alias in stmt.names)
    if '*' in imports:
        return
    rebound = {n.id for n in _body(tree) if isinstance(n,ast.Name) and isinstance(n.ctx,(ast.Store,ast.Del))}
    symbols = symtable.symtable(text, path, 'exec')
    scopes = {(s.get_name(), s.get_lineno()): s for s in symbols.get_children()
              if s.get_type() == 'function'}
    for fn in tree.body:
        if not isinstance(fn,(ast.FunctionDef,ast.AsyncFunctionDef)):
            continue
        if path == node['file'] and fn.name == node['symbol']:
            continue
        scope = scopes.get((fn.name, fn.lineno))
        if scope is None:
            continue
        hidden = {s.get_name() for s in scope.get_symbols()
                  if not s.is_global() or s.is_assigned() or s.is_imported()}
        parents = {child: p for p in _body(fn) for child in ast.iter_child_nodes(p)}
        for expr in _body(fn):
            if not isinstance(expr, ast.Call) or not isinstance(expr.func, (ast.Name, ast.Attribute)):
                continue
            name = ast.unparse(expr.func)
            root = name.split('.')[0]
            if name not in names or root in hidden or root in rebound or _shadowed_in_comprehension(expr, parents, root):
                continue
            local = path == node['file'] and name == node['symbol']
            if imports[root] != (0 if local else 1) or (not local and symbols.lookup(root).is_assigned()):
                continue
            usage = _direct_use(expr, parents.get(expr), text)
            site = f'{path}:{expr.lineno} {fn.name} calls {ast.unparse(expr)}'
            yield site + (' / direct use: ' + usage if usage else '')


def _public_module(path):
    parts = path.replace('\\', '/').lower().split('/')
    return (parts[-1].endswith('.py') and parts[-1] != 'test.py' and not parts[-1].endswith('_test.py')
            and not any(p in ('test', 'tests') or p.startswith('test_') for p in parts))


def goal_sentences(goal):
    """Keep authored text intact while grouping ordinary prose sentences."""
    return [part.strip() for part in re.split(r'(?<=[.!?])\s+',goal) if part.strip()]


def _retained_fields(fn, shared):
    """A direct input read survives unless a different input triggers a write.

    Restrict this to an explicit branch, a single previous binding and one
    returned mapping. Treat this as evidence about the producer, never as a
    requirement to change the consumer.
    """
    def field(expr):
        if (isinstance(expr,ast.Subscript) and isinstance(expr.value,ast.Name)
                and expr.value.id in shared and isinstance(expr.slice,ast.Constant)
                and isinstance(expr.slice.value,str) and expr.slice.value.isidentifier()):
            return expr.value.id, expr.slice.value

    if not fn.body or not isinstance(fn.body[-1],ast.Return):
        return
    result = fn.body[-1].value
    if not isinstance(result,ast.Dict) or sum(isinstance(n,ast.Return) for n in _body(fn))!=1:
        return
    outputs = {v.id:k.value for k,v in zip(result.keys,result.values)
               if isinstance(v,ast.Name) and isinstance(k,ast.Constant) and isinstance(k.value,str)}
    writes = Counter(n.id for n in _body(fn) if isinstance(n,ast.Name)
                     and isinstance(n.ctx,(ast.Store,ast.Del)))
    refs = {}
    def origins(expr):
        paths=set()
        for n in ast.walk(expr):
            if (key:=field(n)) and not writes[key[0]]:
                paths.add(key)
            if (isinstance(n,ast.Name) and n.id in refs and writes[n.id]==1
                    and not writes[refs[n.id][0]]):
                paths.add(refs[n.id])
        return paths

    def match(old, condition, new):
        if old and not writes[old[0]]:
            signals=origins(condition) & origins(new)
            if len(signals)==1:
                signal,component=signals.pop()
                if signal!=old[0]:
                    yield (*old, signal, component)

    for stmt in fn.body:
        if isinstance(stmt,ast.Assign) and len(stmt.targets)==1 and (key:=field(stmt.value)):
            for n in ast.walk(stmt.targets[0]):
                if isinstance(n,ast.Name) and isinstance(n.ctx,ast.Store):
                    refs[n.id] = key
        if (isinstance(stmt,ast.Assign) and len(stmt.targets)==1 and isinstance(stmt.targets[0],ast.Name)
                and isinstance(stmt.value,ast.IfExp)):
            name=stmt.targets[0].id
            expr=stmt.value
            for old,new in ((expr.body,expr.orelse),(expr.orelse,expr.body)):
                path=field(old)
                if path and writes[name]==1 and outputs.get(name)==path[1]:
                    yield from match(path,expr.test,new)
        if not isinstance(stmt,ast.If) or stmt.orelse:
            continue
        for assign in stmt.body:
            if not (isinstance(assign,ast.Assign) and len(assign.targets)==1
                    and isinstance(assign.targets[0],ast.Name)):
                continue
            var = assign.targets[0].id
            if var not in refs or writes[var]!=2:
                continue
            state,member = refs[var]
            if outputs.get(var)!=member or writes[state]:
                continue
            yield from match(refs[var],stmt.test,assign.value)


def transition_context(data,node,source):
    """Find potential stale reads where two producers feed a shared consumer."""
    plan = data['plan']['nodes']
    peers = {key for consumer in plan if node['id'] in consumer.get('depends',())
             for key in consumer['depends'] if key!=node['id']}
    if not peers or node['file'] not in source or not _public_module(node['file']):
        return []
    def function(spec):
        text = source[spec['file']].decode()
        return ast.parse(find_symbol(text,spec['symbol'])[1]).body[0]
    def args(f):
        return {a.arg for a in (*f.args.posonlyargs,*f.args.args,*f.args.kwonlyargs)}
    params = args(function(node))
    lines = []
    for peer in plan:
        if (peer['id'] not in peers or data['nodes'].get(peer['id'],{}).get('status')!='DONE'
                or peer['file'] not in source or not _public_module(peer['file'])):
            continue
        fn = function(peer)
        shared = params & args(fn)
        if len(shared)<2:
            continue
        for obj,key,signal,part in _retained_fields(fn,shared):
            lines.append(f"Check consecutive calls. In {peer['symbol']}, {obj}[{key!r}] can retain "
                         f"an earlier value when {signal}[{part!r}] no longer activates the update. "
                         "Distinguish persistent state from the current input. Check the transition "
                         "from active to inactive and another inactive call, including what each "
                         "helper does with a neutral input versus skipping that call.")
    return list(dict.fromkeys(lines))


def orientation(data,node,source):
    """Point to adjacent live interfaces without repeating the full project plan."""
    plan = data['plan']['nodes']
    specs = {n['id']:n for n in plan}
    inputs = []
    for key in node.get('depends',()):
        dep = specs[key]
        if data['nodes'][key]['status'] != 'DONE' or not _public_module(dep['file']):
            continue
        text = source[dep['file']].decode()
        fn = find_symbol(text, dep['symbol'])[1]
        shapes = sorted({s for p in _body(ast.parse(fn).body[0])
                         if isinstance(p,ast.Return) and (s:=_shape(p.value))})
        entry = 'Verified prerequisite: '+split_function(fn)[0]
        if shapes:
            entry += ' Explicit return forms seen: '+' / '.join(shapes)
        inputs.append(entry)
        if any(shape.startswith('tuple of ') for shape in shapes):
            returns = [s for s in goal_sentences(dep.get('goal',''))
                       if re.match(r'^(?:returns?|yields?)\b',s,re.IGNORECASE)]
            if returns:
                inputs.append('Read-only prerequisite tuple contract: '+' '.join(returns))
    lines = []
    if inputs:
        lines.extend(['Available inputs (read-only reference):', *inputs])
    lines.extend([
        'Target output and behavior contract:',
        'Current target: '+node['symbol']+'. '+node['goal'],
        'Review each clause of the target contract before emitting the body. '
        'Check every condition listed together, including exclusions, unchanged values and each applicable branch. '
        'Check prerequisite tuple components against how each result is used. '
        'Use caller evidence to check compatibility.',
    ])
    users = [n['file']+'::'+n['symbol'] for n in plan
             if node['id'] in n.get('depends',()) and _public_module(n['file'])]
    if users:
        lines.append('Planned consumers (dependencies): '+', '.join(users))
    lines.extend(transition_context(data,node,source))
    public = {n['file'] for n in plan} | set(data['plan'].get('read_only_modules', ()))
    for path in sorted(public):
        if not _public_module(path) or path not in source:
            continue
        for call in _uses(path,source[path].decode(),node):
            lines.append('Source call site (static): '+call)
    return '\n'.join(lines)
