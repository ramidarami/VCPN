"""Generate a narrow structural candidate from revision-bound runtime evidence."""
import ast
import re
import symtable
import sys
from functools import lru_cache
from pathlib import Path
import sysconfig

from . import core
from .diagnostics import graph_sites, operation_label
from .numeric_shapes import numeric_sites, tie_sites
from .repair_observation import covers_selection, preserves_checks


def _bucket_initializer(statement):
    if (not isinstance(statement, ast.Assign) or len(statement.targets) != 1
            or not isinstance(statement.targets[0], ast.Name)):
        return None
    value = statement.value
    if not isinstance(value, ast.ListComp) or not isinstance(value.elt, ast.List) or value.elt.elts:
        return None
    if len(value.generators) != 1:
        return None
    generator = value.generators[0]
    iterator = generator.iter
    if (generator.ifs or generator.is_async or not isinstance(generator.target, ast.Name)
            or not isinstance(iterator, ast.Call) or not isinstance(iterator.func, ast.Name)
            or iterator.func.id != 'range' or len(iterator.args) != 1 or iterator.keywords
            or not isinstance(iterator.args[0], (ast.Name, ast.Constant))):
        return None
    return statement.targets[0], value, generator


def _bucket_uses(function, binding, parent):
    """Reject any alias, rebind, escape, or use that depends on positional order."""
    uses = []
    for node in ast.walk(function):
        if not isinstance(node, ast.Name) or node.id != binding.id or node is binding:
            continue
        subscript = parent[node]
        if (not isinstance(node.ctx, ast.Load) or not isinstance(subscript, ast.Subscript)
                or subscript.value is not node or not isinstance(subscript.slice, ast.Name)):
            return []
        consumer = parent[subscript]
        if isinstance(consumer, ast.For) and consumer.iter is subscript:
            uses.append((subscript, None))
        elif isinstance(consumer, ast.Attribute) and consumer.attr == 'append':
            call = parent[consumer]
            if not isinstance(call, ast.Call) or call.func is not consumer or len(call.args) != 1 or call.keywords:
                return []
            uses.append((subscript, call))
        else:
            return []
    return uses


def _replace(function_text, edits):
    lines = function_text.encode('utf-8').splitlines(keepends=True)
    for node, replacement in sorted(edits, key=lambda edit:(edit[0].lineno,edit[0].col_offset), reverse=True):
        if node.lineno != node.end_lineno:
            return None
        line = lines[node.lineno-1]
        lines[node.lineno-1] = line[:node.col_offset] + replacement.encode('utf-8') + line[node.end_col_offset:]
    return b''.join(lines).decode('utf-8')


@lru_cache(maxsize=1)
def _public_constructors():
    """Read definitions from the interpreter's standard library without importing modules."""
    catalog = {}
    root = Path(sysconfig.get_path('stdlib'))
    for path in sorted(root.glob('*.py')):
        if path.stem.startswith('_') or path.stem not in sys.stdlib_module_names or path.is_symlink():
            continue
        try:
            definitions = ast.parse(path.read_bytes()).body
        except (OSError, SyntaxError, ValueError):
            continue
        for item in definitions:
            if isinstance(item, ast.ClassDef) and not item.name.startswith('_'):
                catalog.setdefault(item.name, set()).add(path.stem)
    return catalog


def _project_imports(source, paths, name):
    """Collect explicit public imports without importing or executing project code.

    An empty set means no evidence. None vetoes ambiguous or shadowed names.
    """
    from .interfaces import _body, _public_module
    origins = set()
    for path in paths:
        if not _public_module(path):
            continue
        try:
            text = source[path].decode('utf-8')
            tree = ast.parse(text)
            symbols = symtable.symtable(text, path, 'exec')
        except (KeyError, SyntaxError, UnicodeError, ValueError, RecursionError):
            return None
        if name in symbols.get_identifiers() and symbols.lookup(name).is_assigned():
            return None
        for stmt in _body(tree):
            if not isinstance(stmt,(ast.Import,ast.ImportFrom)):
                continue
            for alias in stmt.names:
                if alias.name == '*':
                    return None
                if (alias.asname or alias.name.split('.')[0]) != name:
                    continue
                if stmt not in tree.body or getattr(stmt,'level',0):
                    return None
                provider, member = ((stmt.module,alias.name) if isinstance(stmt,ast.ImportFrom)
                                    else (alias.name,None))
                if (provider not in sys.stdlib_module_names or provider.startswith('_')
                        or member and member.startswith('_')
                        or name in sys.stdlib_module_names and (member or provider != name)):
                    return None
                origins.add((provider,member))
    return origins if len(origins) <= 1 else None


def missing_import(source, node, facts, *, public=()):
    names = {(m[1],fact['line']) for fact in facts if isinstance(fact,dict)
             and fact.get('event')=='exception' and fact.get('type')=='NameError'
             and (m := re.fullmatch(r'missing ([A-Za-z][A-Za-z_0-9]*)',fact.get('operation') or ''))}
    if len({name for name,_ in names})!=1:
        return None
    name = next(iter(names))[0]
    sites = {line for _,line in names}
    text = source[node['file']].decode('utf-8')
    _, body, _ = core.find_symbol(text,node['symbol'])
    module = symtable.symtable(text,node['file'],'exec')
    locals_ = symtable.symtable(body,node['file'],'exec').get_children()[0]
    if name in module.get_identifiers():
        symbol = module.lookup(name)
        if symbol.is_assigned() or symbol.is_imported() or symbol.is_namespace():
            return None
    if name not in locals_.get_identifiers() or not locals_.lookup(name).is_global() or locals_.lookup(name).is_declared_global():
        return None
    function, = ast.parse(body).body
    attributes = [part for part in ast.walk(function) if isinstance(part,ast.Attribute)
                  and isinstance(part.value,ast.Name) and part.value.id==name and isinstance(part.ctx,ast.Load)]
    references = [part for part in ast.walk(function) if isinstance(part,ast.Name) and part.id==name]
    origins = _project_imports(source,public,name)
    if origins is None:
        return None
    rule = 'missing_stdlib_import'
    if origins:
        provider, member = next(iter(origins))
        calls = [part.func for part in ast.walk(function) if isinstance(part,ast.Call)
                 and isinstance(part.func,ast.Name) and part.func.id==name]
        if (not references or not sites <= {ref.lineno for ref in references}
                or len(attributes) + len(calls) != len(references) or calls and not member):
            return None
        statement = f'from {provider} import {member}' if member else f'import {provider}'
        if (member or provider) != name:
            statement += f' as {name}'
        rule = 'observed_stdlib_import'
    elif (name in sys.stdlib_module_names and len(attributes)==len(references)
            and sites <= {a.value.lineno for a in attributes}):
        provider = name
        statement = f'import {name}'
    else:
        calls = [part for part in ast.walk(function) if isinstance(part,ast.Call)
                 and isinstance(part.func,ast.Name) and part.func.id==name]
        if (not name[0].isupper() or len(calls)!=len(references)
                or not sites <= {call.func.lineno for call in calls}):
            return None
        providers = _public_constructors().get(name, set())
        if len(providers)!=1:
            return None
        provider, = providers
        statement = f'from {provider} import {name}'
    if any(Path(path).parts[0].split('.')[0].casefold()==provider.casefold() for path in source):
        return None
    if any(part is not function and isinstance(part,(ast.FunctionDef,ast.AsyncFunctionDef,ast.ClassDef,ast.Lambda))
           for part in ast.walk(function)):
        return None
    index = 1 if ast.get_docstring(function,clean=False) is not None else 0
    if index>=len(function.body):
        return None
    lines=body.splitlines(keepends=True)
    first=function.body[index]
    pos=first.lineno-1
    indent=re.match(r'[ \t]*',lines[pos])[0]
    newline='\r\n' if lines[pos].endswith('\r\n') else '\n'
    lines.insert(pos,f'{indent}{statement}{newline}')
    return rule,''.join(lines)


def propose(source, node, facts):
    return (bucket_mapping(source,node,facts) or missing_import(source,node,facts)
            or graph_correction(source,node,facts) or numeric_correction(source,node,facts)
            or lexicographic_tie(source,node,facts) or exact_comparison(source,node,facts))


def _minimum_lex_order(node):
    """Use a declared ordering when available. Avoid inferring direction from a single word."""
    contract = node.get('tie_break')
    if contract is not None:
        return contract == {'order':'lexicographic', 'direction':'ascending', 'output':'sorted'}
    clauses = re.split(r'[.;\n]', node['goal'].casefold())
    relevant = [set(re.findall(r'[a-z]+', clause)) for clause in clauses
                if re.search(r'\blexicographic(?:ally)?\b', clause)]
    words = set().union(*relevant)
    if words & {'not','never','descending','largest','greatest','reverse'}:
        return False
    return (bool(words & {'lexicographic','lexicographically'})
            and bool(words & {'minimum','smallest','least','first','earliest','ascending'})
            and bool(words & {'sorted','ordered'}))


def lexicographic_tie(source,node,facts):
    """Make a scalar subset DP and its reconstruction agree on a declared tie order."""
    if not _minimum_lex_order(node):
        return None
    sites={int(match[1]) for fact in facts if isinstance(fact,str)
           and (match:=re.fullmatch(r'Numeric observation tied_dp_value at function line ([1-9]\d*) on the failing path\.',fact))}
    if not sites:
        return None
    text=source[node['file']].decode('utf-8')
    _,body,_=core.find_symbol(text,node['symbol'])
    function,=ast.parse(body).body
    eligible=[item for item in tie_sites(function) if item[1].lineno in sites and item[0] in function.body]
    if len(eligible)!=1:
        return None
    outer,compare,skip,names=eligible[0]
    records,table,row,slot,score,best,sentinel=names
    gate='_vcpn_lex_order'
    item='_vcpn_row'
    builtins=('type','int','str','len','all','set','sorted','list','tuple')
    for table_source in (text,body):
        symbols=symtable.symtable(table_source,node['file'],'exec')
        if table_source==body:
            symbols=symbols.get_children()[0]
        for key in (*builtins,gate,item):
            if key in symbols.get_identifiers():
                symbol=symbols.lookup(key)
                if key in (gate,item) or symbol.is_assigned() or symbol.is_imported() or symbol.is_parameter():
                    return None
    # With distinct IDs and strictly positive weights, the current item is
    # smaller than every previously processed ID. At equal score and weight,
    # a feasible set containing that item precedes any set without it.
    weight=f'{records}[{row}][1]'
    value=f'{records}[{row}][2]'
    previous=f'{table}[{row}][{slot} - {weight}]'
    equal_include=(f'({gate} and {slot} >= {weight} and {previous} != {sentinel}'
                   f' and {previous} + {value} == {table}[{row} + 1][{slot}])')
    changed=_replace(body,[(compare,f'({score} > {best} or ({gate} and {score} == {best}))'),
                           (skip,f'({ast.unparse(skip)} and not {equal_include})')])
    if changed is None:
        return None
    lines=changed.splitlines(keepends=True)
    i=outer.lineno-1
    indent=re.match(r'[ \t]*',lines[i])[0]
    if not indent:
        return None
    lines[i:i]=[f'{indent}{gate} = type({records}) in (list, tuple) and all(\n',
                f'{indent}    type({item}) in (list, tuple) and len({item}) == 3\n',
                f'{indent}    and type({item}[0]) is str and type({item}[1]) is int and {item}[1] > 0\n',
                f'{indent}    and type({item}[2]) is int for {item} in {records})\n',
                f'{indent}if {gate}:\n',
                f'{indent}    {gate} = len({{ {item}[0] for {item} in {records} }}) == len({records})\n',
                f'{indent}if {gate}:\n',
                f'{indent}    {records} = sorted({records}, key=lambda {item}: {item}[0], reverse=True)\n']
    return 'lexicographic_subset_tie',''.join(lines)


def numeric_correction(source,node,facts):
    observations={(match[1],int(match[2])) for value in facts if isinstance(value,str)
                  and (match:=re.fullmatch(r'Numeric observation (\w+) at function line ([1-9]\d*) on the failing path\.',value))}
    if not observations:
        return None
    text=source[node['file']].decode('utf-8')
    _,body,_=core.find_symbol(text,node['symbol'])
    function,=ast.parse(body).body
    tables=(symtable.symtable(text,node['file'],'exec'),symtable.symtable(body,node['file'],'exec').get_children()[0])
    for choice in ('accumulator_prefix','previous_dp_row','maximize_positive_infinity'):
        matches=[(target,replacement) for rule,line,_,target,replacement in numeric_sites(function)
                 if rule==choice and (rule,line) in observations]
        if len(matches)!=1:
            continue
        builtin={'accumulator_prefix':'sum','maximize_positive_infinity':'float'}.get(choice)
        if builtin and any(builtin in table.get_identifiers() and (
            table.lookup(builtin).is_assigned() or table.lookup(builtin).is_imported()
            or table.lookup(builtin).is_parameter()) for table in tables):
            continue
        changed=_replace(body,matches)
        if changed:
            return choice,changed
    return None


def graph_correction(source,node,facts):
    witnessed = {(match[1],int(match[2])) for fact in facts if isinstance(fact,str)
                 and (match:=re.fullmatch(r'Graph observation (reverse_membership|outside_mapping_seed) at function line ([1-9]\d*) only on the failing path\.',fact))}
    if not witnessed:
        return None
    _,body,_ = core.find_symbol(source[node['file']].decode('utf-8'),node['symbol'])
    function,=ast.parse(body).body
    if any(part is not function and isinstance(part,(ast.FunctionDef,ast.AsyncFunctionDef,ast.ClassDef,ast.Lambda))
           for part in ast.walk(function)):
        return None
    eligible=[(rule,site,names,expression) for rule,site,names,expression in graph_sites(function)
              if (rule,site) in witnessed]
    # Correct the verified guard/write mismatch before considering the
    # broader question of which keys are eligible to seed the worklist.
    for choice in ('reverse_membership','outside_mapping_seed'):
        candidates=[x for x in eligible if x[0]==choice]
        if len(candidates)!=1:
            continue
        _,_,names,expression=candidates[0]
        if choice=='reverse_membership':
            graph,left,right=names
            replacement=f'{right} not in {graph}[{left}]'
        else:
            expanded,declared=names
            alias='_vcpn_domain_key'
            if re.search(r'\b'+alias+r'\b',body):
                return None
            replacement=f'({alias} for {alias} in {expanded} if {alias} in {declared})'
        changed=_replace(body,[(expression,replacement)])
        if changed:
            return choice,changed
    return None


def exact_comparison(source,node,facts):
    """Keep integral division exact when its result is used only for ordering."""
    sites = {int(m[1] or m[2]) for value in facts if isinstance(value,str)
             and (m := re.fullmatch(r'(?:Integer division at function line ([1-9]\d*) on different passing and failing paths|'
                                    r'Numeric observation imprecise_ratio at function line ([1-9]\d*) on the failing path)\.',value))}
    if not sites or any(p=='fractions.py' or p.startswith('fractions/') for p in source):
        return None
    text = source[node['file']].decode('utf-8')
    _,body,_ = core.find_symbol(text,node['symbol'])
    function,=ast.parse(body).body
    parents = {child:parent for parent in ast.walk(function) for child in ast.iter_child_nodes(parent)}
    nodes = list(ast.walk(function))
    if any(part is not function and isinstance(part,(ast.FunctionDef,ast.AsyncFunctionDef,ast.ClassDef,ast.Lambda))
           for part in nodes):
        return None
    tables = [symtable.symtable(text,node['file'],'exec'),
              symtable.symtable(body,node['file'],'exec').get_children()[0]]
    alias = '_vcpn_exact_ratio'
    for table in tables:
        for name in ('type','int',alias):
            if name in table.get_identifiers():
                binding=table.lookup(name)
                if name==alias or binding.is_parameter() or binding.is_assigned() or binding.is_imported():
                    return None
    matches = []
    for assignment in nodes:
        if not isinstance(assignment,ast.Assign) or len(assignment.targets)!=1 or not isinstance(assignment.targets[0],ast.Name):
            continue
        ratio=assignment.value
        if (not isinstance(ratio,ast.BinOp) or not isinstance(ratio.op,ast.Div) or ratio.lineno not in sites
                or not isinstance(ratio.left,ast.Name) or not isinstance(ratio.right,ast.Name)):
            continue
        metric=assignment.targets[0].id
        refs=[part for part in nodes if isinstance(part,ast.Name) and part.id==metric and isinstance(part.ctx,ast.Load)]
        trackers={parent.targets[0].id for part in refs if isinstance(parent:=parents[part],ast.Assign)
                  and parent.value is part and len(parent.targets)==1 and isinstance(parent.targets[0],ast.Name)}
        uses=[part for part in nodes if isinstance(part,ast.Name) and part.id in {metric,*trackers}
              and isinstance(part.ctx,ast.Load)]
        if not refs or not any(isinstance(parents[part],ast.Compare) for part in refs):
            continue
        # A float threshold can intentionally use rounded equality. Unknown
        # thresholds cannot establish an exact-integer comparison either.
        names = {metric, *trackers}
        if not names.issubset(tables[1].get_identifiers()):
            continue
        bindings = [tables[1].lookup(x) for x in names]
        if any(not s.is_local() or s.is_parameter() or s.is_imported() for s in bindings):
            continue
        if any(isinstance(x,(ast.ExceptHandler,ast.MatchAs,ast.MatchStar)) and x.name in names
               or isinstance(x,ast.MatchMapping) and x.rest in names
               or isinstance(x,(ast.ListComp,ast.SetComp,ast.DictComp,ast.GeneratorExp))
                  and any(isinstance(y,ast.Name) and y.id in names for y in ast.walk(x))
               for x in nodes):
            continue
        writes = [x for x in nodes if isinstance(x,ast.Name) and x.id in names
                  and not isinstance(x.ctx,ast.Load)]
        # Permit a local running optimum only if every assignment is either
        # the same measured ratio or an empty sentinel. Never assume a caller's type.
        if any(not (parents[x] is assignment or
                    (x.id in trackers and isinstance(parents[x],ast.Assign)
                     and len(parents[x].targets)==1
                     and (isinstance(parents[x].value,ast.Name) and parents[x].value.id==metric
                          or isinstance(parents[x].value,ast.Constant) and parents[x].value.value is None)))
               for x in writes):
            continue
        comparisons = {parents[x] for x in uses if isinstance(parents[x],ast.Compare)}
        if any(not (isinstance(x,ast.Constant) and type(x.value) is int
                    or isinstance(x,ast.Name) and x.id in names
                    or isinstance(x,ast.Constant) and x.value is None
                       and len(cmp.ops)==1 and isinstance(cmp.ops[0],(ast.Is,ast.IsNot)))
               for cmp in comparisons for x in (cmp.left,*cmp.comparators)):
            continue
        if any(not isinstance(parents[part],ast.Compare) and not (
                part.id==metric and isinstance(parents[part],ast.Assign) and parents[part].value is part)
               for part in uses):
            continue
        a,b=ratio.left.id,ratio.right.id
        replacement=f'({alias}({a}, {b}) if type({a}) is int and type({b}) is int else {a} / {b})'
        replaced=_replace(body,[(ratio,replacement)])
        if replaced:
            lines=replaced.splitlines(keepends=True)
            start=function.body[1 if ast.get_docstring(function,clean=False) is not None else 0].lineno-1
            indent=re.match(r'[ \t]*',lines[start])[0]
            lines.insert(start,f'{indent}from fractions import Fraction as {alias}\n')
            matches.append(('exact_integer_ratio_comparison',''.join(lines)))
    return matches[0] if len(matches)==1 else None


def bucket_mapping(source, node, facts):
    """A list used only as keyed buckets can use a mapping for string keys."""
    qualified = [fact for fact in facts if isinstance(fact,dict)
                 and fact.get('event')=='exception' and fact.get('type')=='TypeError'
                 and fact.get('operand_types') in (['list','str'],['list','bytes'])
                 and fact.get('operation')]
    if not qualified:
        return None
    _, function_text, _ = core.find_symbol(source[node['file']].decode('utf-8'),node['symbol'])
    function, = ast.parse(function_text).body
    # A name may be rebound in an inner scope, even without a matching ast.Name.
    if any(n is not function and isinstance(n,(ast.FunctionDef,ast.AsyncFunctionDef,ast.ClassDef,ast.Lambda))
           for n in ast.walk(function)):
        return None
    parents = {child:owner for owner in ast.walk(function) for child in ast.iter_child_nodes(owner)}
    candidates = []
    failure_sites = {(f['line'],f['operation']) for f in qualified}
    for statement in function.body:
        initialized = _bucket_initializer(statement)
        if initialized is None:
            continue
        binding, value, generator = initialized
        if any(isinstance(n,(ast.arg,ast.alias,ast.ExceptHandler,ast.MatchAs,ast.MatchStar,ast.MatchMapping))
               and binding.id in (getattr(n,'arg',None),getattr(n,'asname',None),
                                  getattr(n,'name',None),getattr(n,'rest',None))
               or isinstance(n,(ast.Global,ast.Nonlocal)) and binding.id in n.names
               for n in ast.walk(function)):
            continue
        uses = _bucket_uses(function,binding,parents)
        if not any(call is not None and any((subscript.lineno,operation_label(part)) in failure_sites
                   for part in (subscript,call)) for subscript,call in uses):
            continue
        if any(use.lineno <= value.lineno for use,_ in uses):
            continue
        key = generator.target.id
        edits = [(value,f'{{{key}: [] for {key} in {ast.unparse(generator.iter)}}}')]
        for subscript, call in uses:
            method = 'setdefault' if call is not None else 'get'
            edits.append((subscript,f'{binding.id}.{method}({subscript.slice.id}, [])'))
        changed = _replace(function_text,edits)
        if changed and changed!=function_text:
            candidates.append(('mapping_for_string_index',changed))
    return candidates[0] if len(candidates)==1 else None


def correction_receipt(verifier, source, selectors, full, previous, held):
    """Do not let an incomplete receipt establish a successful correction."""
    accepted, kind, log = verifier(source, selectors, full)
    checks = getattr(verifier,'last_checks',None)
    complete = (getattr(verifier,'last_revision',None)==core.revision(source)
                and covers_selection(checks,selectors,getattr(verifier,'last_selections',None)))
    if kind=='INFRA' or accepted!=(kind=='PASS') or kind in ('PASS','SEMANTIC') and not complete:
        return 'INFRA',None,log
    if kind not in ('PASS', 'SEMANTIC'):
        return kind,None,log
    if any(mark not in ('P','F','E') for group in checks.values() for mark in group.values()):
        return 'INFRA',None,log
    for receipt in (previous,held):
        if receipt and (not preserves_checks(checks,receipt)
                        or not receipt['subtests'].keys() <= checks['subtests'].keys()):
            return 'REGRESSION',None,log
    all_passed = all(mark=='P' for group in checks.values() for mark in group.values())
    if all_passed != accepted:
        return 'INFRA',None,log
    return kind,checks,log
