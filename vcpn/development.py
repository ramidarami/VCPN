"""Share only selected development failures. Never serialize operands or error text."""
import ast
import json
import re


# The same hook runs before diagnostics in both experiment arms. It observes
# unittest results without replacing assertions or executing user repr/equality.
REPORT = r'''
import _operator as public_operator
public_methods = {name for names in selected.values() for name in names}
public_errors = {}

# Index only public test modules, before any case runs. An assertion may
# consume a boolean (or a count) after the test overwrote its own container.
# Remember the operation, never the original operand, key or result.
public_sites = {}
public_marks = {}
public_assignments = {}
for public_case in flatten(combined):
    if public_case.id() not in public_methods:
        continue
    try:
        module = sys.modules[type(public_case).__module__]
        file = module.__file__
        if file in public_sites or not Path(file).resolve().is_relative_to(root):
            continue
        statements = {}
        for statement in ast.walk(ast.parse(Path(file).read_bytes())):
            if isinstance(statement,ast.stmt):
                statements.setdefault(statement.lineno,[]).append(statement)
        public_sites[file] = {line:rows[0] for line,rows in statements.items()
                              if len(rows)==1 and rows[0].end_lineno==line}
        watched = {line:s for line,s in public_sites[file].items()
                   if isinstance(s,ast.Assign) and len(s.targets)==1 and isinstance(s.targets[0],ast.Name)
                   and isinstance(s.value,(ast.Compare,ast.Call))
                   and not any(isinstance(n,ast.NamedExpr) for n in ast.walk(s.value))}
        if watched:
            public_assignments[file]=watched
    except (OSError,TypeError,AttributeError,ValueError,SyntaxError,RecursionError,KeyError):
        continue

def public_op(frame,expr):
    def resolve(name):
        return frame.f_locals.get(name,frame.f_globals.get(name,frame.f_builtins.get(name)))
    if isinstance(expr,ast.Compare):
        if len(expr.ops)==1 and isinstance(expr.ops[0],(ast.In,ast.NotIn)):
            rhs=expr.comparators[0]
            if isinstance(rhs,ast.Name) and type(resolve(rhs.id)) is dict:
                return 'keys'
            return 'membership'
        if all(isinstance(op,(ast.Lt,ast.LtE,ast.Gt,ast.GtE)) for op in expr.ops):
            return 'comparison'
    if not isinstance(expr,ast.Call) or expr.keywords or any(isinstance(x,ast.Starred) for x in expr.args):
        return
    if isinstance(expr.func,ast.Name):
        fn=resolve(expr.func.id)
        if fn is len and len(expr.args)==1:
            return 'length'
        if len(expr.args)==2:
            if fn is public_operator.contains:
                return 'membership'
            if any(fn is op for op in (public_operator.lt,public_operator.le,public_operator.ge,public_operator.gt)):
                return 'comparison'
    if (isinstance(expr.func,ast.Attribute) and expr.func.attr=='__contains__'
            and isinstance(expr.func.value,ast.Name) and len(expr.args)==1):
        container=type(resolve(expr.func.value.id))
        if any(container is cls for cls in (dict,tuple,list,set,frozenset,str,bytes)):
            return 'keys' if container is dict else 'membership'

def returned_membership(frame, expr):
    # The navigate trace retains references until the assertion is reported.
    # Keep only an index into the candidate's source keys. Test keys and
    # membership results never cross the worker boundary.
    objects = globals().get('returned', ())
    if (not globals().get('lean_trace') or len(objects)!=2 or len(pending)!=1
            or not isinstance(expr,ast.Compare) or len(expr.ops)!=1
            or not isinstance(expr.ops[0],(ast.In,ast.NotIn))):
        return
    rhs, lhs = expr.comparators[0], expr.left
    obj, snapshot = objects
    if (type(obj) is not dict or not isinstance(rhs,ast.Name) or frame.f_locals.get(rhs.id) is not obj
            or len(obj)!=len(snapshot) or any(key is not old for key,(old,_) in zip(obj,snapshot))):
        return
    if isinstance(lhs,ast.Constant):
        key = lhs.value
    elif isinstance(lhs,ast.Name):
        key = frame.f_locals.get(lhs.id)
    elif (isinstance(lhs,ast.Subscript) and isinstance(lhs.value,ast.Name)
            and isinstance(lhs.slice,ast.Constant) and type(lhs.slice.value) is int):
        seq = frame.f_locals.get(lhs.value.id)
        if type(seq) is not tuple or not -len(seq)<=lhs.slice.value<len(seq):
            return
        key = seq[lhs.slice.value]
    else:
        return
    if type(key) is not str:
        return
    fn, = (item for item in source_tree(filename).body if isinstance(item,ast.FunctionDef)
           and item.name==symbol)
    keys = source_fields(fn)
    return (keys.index(key) if key in keys else None,)

public_start = Receipt.startTest
public_stop = Receipt.stopTest
def start_public(self,test):
    public_start(self,test)
    if test.id() not in public_methods or not public_assignments:
        return
    self.public_previous=sys.gettrace()
    def watch(f,event,arg):
        if f.f_code.co_filename not in public_assignments:
            return self.public_previous(f,event,arg) if self.public_previous else None
        watched=public_assignments[f.f_code.co_filename]
        marks=public_marks[id(f)]={}
        assigned=None
        def line(frame,event,arg):
            nonlocal assigned
            if event=='exception':
                assigned=None
            if event=='line':
                # Only carry a single direct assignment to the next statement.
                marks.clear()
                if assigned:
                    marks[frame.f_lineno,assigned[0]]=assigned[1:]
                assigned=None
                stmt=watched.get(frame.f_lineno)
                if stmt:
                    op=public_op(frame,stmt.value)
                    if op:
                        assigned=(stmt.targets[0].id,op,returned_membership(frame,stmt.value))
            return line
        return line
    sys.settrace(watch)
def stop_public(self,test):
    if hasattr(self,'public_previous'):
        sys.settrace(self.public_previous)
        del self.public_previous
    public_marks.clear()
    public_stop(self,test)
Receipt.startTest=start_public
Receipt.stopTest=stop_public

def public_origin(frames,index,operand,check, *, membership=False):
    # Follow direct positional forwarding through named functions. Never
    # attribute a boolean by matching its value alone (True/False are singletons).
    callee=None
    for f,line in reversed(frames):
        stmt=public_sites.get(f.f_code.co_filename,{}).get(line)
        if not isinstance(stmt,ast.Expr) or not isinstance(stmt.value,ast.Call):
            return
        call=stmt.value
        if (any(isinstance(a,ast.Starred) for a in call.args) or any(k.arg is None for k in call.keywords)
                or any(isinstance(n,ast.NamedExpr) for n in ast.walk(call))):
            return
        if callee is None:
            if not isinstance(call.func,ast.Attribute) or call.func.attr!=check:
                return
        else:
            if not isinstance(call.func,ast.Name):
                return
            fn=f.f_locals.get(call.func.id,f.f_globals.get(call.func.id))
            if type(fn) is not type(public_origin) or fn.__code__ is not callee:
                return
        if index<len(call.args):
            expr=call.args[index]
        else:
            params=callee.co_varnames if callee else getattr(unittest.TestCase,check).__code__.co_varnames[1:]
            expr=next((k.value for k in call.keywords if k.arg==params[index]),None)
            if expr is None:
                return
        if not isinstance(expr,ast.Name):
            operation=public_op(f,expr)
            # A computed operand can hide another operation under a conversion.
            # Do not single out the visible operand when the other is ambiguous.
            if not operation and any(isinstance(x,ast.Compare) for x in ast.walk(expr)):
                return 'ambiguous'
            return returned_membership(f,expr) if membership else operation
        if f.f_locals.get(expr.id) is not operand:
            return
        op=public_marks.get(id(f),{}).get((line,expr.id))
        if op:
            return op[1] if membership else op[0]
        callee=f.f_code
        params=callee.co_varnames[:callee.co_argcount]
        if expr.id not in params:
            return
        import dis
        if any(i.opname.startswith(('STORE','DELETE')) and (i.argval==expr.id or isinstance(i.argval,tuple))
               for i in dis.get_instructions(callee)):
            return
        index=params.index(expr.id)

def public_return_membership(test,err):
    if not err or err[0] is not AssertionError:
        return
    frames = []
    tb = err[2]
    while tb:
        frame, line = tb.tb_frame, tb.tb_lineno
        tb = tb.tb_next
        check = frame.f_code.co_name
        if (frame.f_globals.get('__name__')!='unittest.case' or frame.f_locals.get('self') is not test
                or check not in ('assertEqual','assertIs','assertNotEqual','assertTrue','assertFalse')):
            frames.append((frame,line))
            continue
        count = 1 if check in ('assertTrue','assertFalse') else 2
        operands = [frame.f_locals.get(name) for name in frame.f_code.co_varnames[1:1+count]]
        operations = [public_origin(frames,i,value,check) for i,value in enumerate(operands)]
        if operations.count('keys')!=1 or any(op not in (None,'keys') for op in operations):
            return
        index = operations.index('keys')
        if type(operands[index]) is bool:
            return public_origin(frames,index,operands[index],check,membership=True)

def public_summary(test, err):
    error = err[0]
    kind = next((cls.__name__ for cls in (TypeError, ValueError, IndexError, KeyError,
        AttributeError, AssertionError, NameError, ZeroDivisionError, OverflowError,
        ImportError, RuntimeError, RecursionError) if error is cls), 'Exception')
    tb = err[2]
    frames=[]
    while tb:
        f = tb.tb_frame
        line=tb.tb_lineno
        check = f.f_code.co_name
        tb = tb.tb_next
        # Unary assertions have a message as their second argument. Never
        # examine that argument, and never serialize a key or its container.
        if (f.f_globals.get('__name__')=='unittest.case' and f.f_locals.get('self') is test
                and kind=='AssertionError'):
            if check in ('assertIn','assertNotIn'):
                container=f.f_locals.get(f.f_code.co_varnames[2])
                return [kind,check,'keys' if type(container) is dict else 'membership']
            if check in ('assertTrue','assertFalse'):
                observed=f.f_locals.get(f.f_code.co_varnames[1])
                if type(observed) in (bool,int):
                    op=public_origin(frames,0,observed,check)
                    if op and op!='ambiguous' and type(observed) is (int if op=='length' else bool):
                        return [kind,check,op]
                return [kind]
        if (f.f_globals.get('__name__') != 'unittest.case' or
                f.f_locals.get('self') is not test or check not in (
                'assertEqual','assertAlmostEqual','assertIs','assertIsInstance','assertNotEqual',
                'assertLess','assertLessEqual','assertGreater','assertGreaterEqual',
                'assertSequenceEqual','assertListEqual','assertTupleEqual','assertDictEqual')):
            frames.append((f,line))
            continue
        args = f.f_code.co_varnames[1:3]
        if len(args) != 2 or not all(k in f.f_locals for k in args):
            break
        left,right = (f.f_locals[k] for k in args)
        basic = (int,float,bool,bytes,str,tuple,list,dict,set,type(None))
        def tag(value):
            for cls in basic:
                if type(value) is cls:
                    return cls.__name__
                if value is cls:
                    return 'type.'+cls.__name__
            return 'object'
        relation = 'diff'
        if tag(left) in ('int','float') and tag(right) in ('int','float'):
            if left < right:
                relation = 'lt'
            elif left > right:
                relation = 'gt'
        elif tag(left) in ('tuple','list','dict','str','bytes','set') and type(left) is type(right):
            if len(left) != len(right):
                relation = 'shorter' if len(left)<len(right) else 'longer'
        row=[kind,check,tag(left),tag(right),relation]
        if kind=='AssertionError':
            ops={public_origin(frames,i,v,check) for i,v in enumerate((left,right))
                 if type(v) is bool or type(v) is int}
            ops.discard(None)
            if len(ops)==1 and 'ambiguous' not in ops:
                op=ops.pop()
                if ('int' if op=='length' else 'bool') in row[2:4]:
                    row.append(op)
        return row
    return [kind]

def collect(original):
    def record(self,test,*args):
        error = args[-1]
        if error and test.id() in public_methods:
            try:
                summary = public_summary(test,error)
                public_errors.setdefault(test.id(),[]).append(summary)
            except Exception:
                pass
        return original(self,test,*args)
    return record
Receipt.addError=collect(Receipt.addError)
Receipt.addFailure=collect(Receipt.addFailure)
Receipt.addSubTest=collect(Receipt.addSubTest)
'''


def instrument(script, enabled):
    if not enabled:
        return script
    start = 'r=unittest.TextTestRunner('
    end = "print('VCPN_TEST_SELECTIONS "
    return script.replace(start, REPORT + '\n' + start, 1).replace(
        end, "print('VCPN_DEV '+json.dumps({k: list(dict.fromkeys(tuple(x) for x in v)) "
        "for k,v in public_errors.items()},separators=(',',':')),flush=True)\n" + end, 1)


ERRORS = frozenset(('TypeError','ValueError','IndexError','KeyError','AttributeError','AssertionError',
                    'NameError','ZeroDivisionError','OverflowError','ImportError','RuntimeError',
                    'RecursionError','Exception'))
ASSERTIONS = frozenset(('assertEqual','assertAlmostEqual','assertIs','assertIsInstance','assertNotEqual',
                        'assertLess','assertLessEqual','assertGreater','assertGreaterEqual',
                        'assertSequenceEqual','assertListEqual','assertTupleEqual','assertDictEqual'))
RELATIONS = {'lt':'left < right','gt':'left > right','shorter':'left shorter',
             'longer':'left longer','diff':'mismatch'}
OPERATIONS = {'keys':'dict key membership', 'membership':'membership',
              'comparison':'comparison', 'length':'length'}


def extract(output, checks, selections):
    """Ignore unsolicited, malformed, ambiguous and non-selected diagnostic data."""
    marker = 'VCPN_DEV '
    lines = [s for s in output.splitlines() if s.startswith(marker)]
    if len(lines)!=1 or not checks or not selections:
        return []
    try:
        errors = json.loads(lines[0][len(marker):])
    except (ValueError, RecursionError):
        return []
    if not isinstance(errors, dict):
        return []
    rows = []
    for name in sorted(errors):
        if (checks['methods'].get(name) not in ('E','F') or not isinstance(errors[name],list)
                or not any(isinstance(ids,list) and name in ids for ids in selections.values())):
            continue
        method = name.rsplit('.',1)[-1]
        if not re.fullmatch(r'[a-zA-Z_]\w*',method,flags=re.ASCII):
            continue
        for entry in errors[name]:
            if not isinstance(entry,list) or not entry or not all(type(s) is str for s in entry):
                continue
            if entry[0] not in ERRORS:
                continue
            summary = method+' '+entry[0]
            if len(entry)==3:
                _,check,op=entry
                if (entry[0]!='AssertionError' or op not in OPERATIONS or
                        check not in ('assertIn','assertNotIn','assertTrue','assertFalse') or
                        (check in ('assertIn','assertNotIn') and op not in ('keys','membership'))):
                    continue
                summary += ' '+check+', check used '+OPERATIONS[op]
            elif len(entry) in (5,6):
                _,check,a,b,delta = entry[:5]
                if (check not in ASSERTIONS or delta not in RELATIONS or
                    not all(re.fullmatch(r'(?:type\.)?(?:int|float|bool|str|bytes|tuple|list|dict|set|NoneType|object)',t)
                            for t in (a,b))):
                    continue
                summary += f' {check}({a}, {b}), {RELATIONS[delta]}'
                if len(entry)==6:
                    op=entry[5]
                    if (entry[0]!='AssertionError' or op not in OPERATIONS or
                            ('int' if op=='length' else 'bool') not in (a,b)):
                        continue
                    summary += ', check used '+OPERATIONS[op]
            elif len(entry)!=1:
                continue
            rows.append(summary)
    return sorted(set(rows))


def _checked_outputs(module, test, node):
    """Static reads on results of an imported target or a direct forwarding helper.

    A method-level receipt cannot identify the failing assertion. Retain only
    the structural relationship, never test indices, values or local names.
    """
    mod = node['file'][:-3].replace('/', '.')
    imports = {a.asname or a.name for s in module.body if isinstance(s, ast.ImportFrom)
               and not s.level and s.module == mod for a in s.names if a.name == node['symbol']}

    def invokes(expr, names):
        return (isinstance(expr, ast.Call) and isinstance(expr.func, ast.Name)
                and expr.func.id in names)

    wrappers = {s.name for s in module.body if isinstance(s, ast.FunctionDef)
                and not s.decorator_list and len(s.body) == 1 and isinstance(s.body[0], ast.Return)
                and invokes(s.body[0].value, imports)
                and not any(isinstance(n, ast.arg) and n.arg in imports for n in ast.walk(s))}
    targets = imports | wrappers
    # Ignore ambiguous or shadowed module bindings.
    bindings = [a.asname or a.name for s in module.body if isinstance(s, (ast.Import, ast.ImportFrom))
                for a in s.names]
    bindings.extend(s.name for s in module.body if isinstance(s, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)))
    if (test.decorator_list or not test.args.args or '*' in bindings
            or any(bindings.count(name) != 1 for name in targets)
            or any(isinstance(n, ast.arg) and n.arg in targets for n in ast.walk(test))
            or any(isinstance(n, ast.Name) and n.id in targets and not isinstance(n.ctx, ast.Load)
                   for scope in [test, *(s for s in module.body if isinstance(s, ast.Assign))]
                   for n in ast.walk(scope))):
        return []
    sites = [(i, s.targets[0]) for i, s in enumerate(test.body) if isinstance(s, ast.Assign)
             and len(s.targets) == 1 and invokes(s.value, targets)]
    if len(sites) != 1:
        return []
    start, target = sites[0]
    unpacked = isinstance(target, (ast.Tuple, ast.List))
    names = target.elts if unpacked else [target]
    if not all(isinstance(n, ast.Name) for n in names) or len({n.id for n in names}) != len(names):
        return []
    positions = {n.id: i for i, n in enumerate(names)}
    reads = []
    for stmt in test.body[start+1:]:
        if not isinstance(stmt, ast.Expr) or not isinstance(stmt.value, ast.Call):
            return []
        call = stmt.value
        op = call.func
        if (not isinstance(op, ast.Attribute) or not isinstance(op.value, ast.Name)
                or op.value.id != test.args.args[0].arg
                or op.attr not in ASSERTIONS | {'assertTrue','assertFalse','assertIsNone','assertIsNotNone'}
                or any(isinstance(n, (ast.NamedExpr, ast.Starred)) for n in ast.walk(call))):
            return []
        count = 2 if op.attr in ASSERTIONS else 1
        for expr in call.args[:count]:
            path = []
            while isinstance(expr, ast.Subscript) and isinstance(expr.slice, ast.Constant):
                path.append(expr.slice.value)
                expr = expr.value
            if isinstance(expr, ast.Name) and expr.id in positions:
                path.reverse()
                if unpacked:
                    path.insert(0, positions[expr.id])
                if path and all(type(key) in (str, int) for key in path):
                    reads.append(path)
    return reads


def nested_observations(record, node, source, *, links=None):
    """Describe related outputs of a failed public check in its verified revision."""
    from . import core
    from .diagnostics import source_fields
    observations = set()
    related = set()
    try:
        if (not record or not isinstance(record.get('content'), str)
                or (record.get('binding') or {}).get('node', node['id']) != node['id']
                or source[node['file']] != record['content'].encode()
                or record.get('revision') != core.revision(source)):
            return []
        producer, = (f for f in ast.parse(record['content']).body
                     if isinstance(f, ast.FunctionDef) and f.name == node['symbol'])
        fields = set(source_fields(producer))
        fields.update(n.args[0].value for n in ast.walk(producer)
                      if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
                      and n.func.attr == 'get' and n.args and isinstance(n.args[0], ast.Constant)
                      and type(n.args[0].value) is str)
        fields.intersection_update(re.findall(r'\b[A-Za-z_][A-Za-z_0-9]*\b', node['goal']))
        if not fields:
            return []
        for name, mark in record['checks']['methods'].items():
            if mark != 'F' or not any(name == s or name.startswith(s+'.') for s in node['tests']):
                continue
            module, cls, method = name.rsplit('.', 2)
            path = module.replace('.', '/')+'.py'
            if not module.startswith('tests.') or path not in source:
                continue
            tree = ast.parse(source[path])
            test, = (f for c in tree.body if isinstance(c, ast.ClassDef) and c.name == cls
                     for f in c.body if isinstance(f, ast.FunctionDef) and f.name == method)
            reads = _checked_outputs(tree, test, node)
            for read in reads:
                if len(read) < 2 or read[-1] not in fields:
                    continue
                message = f"A failing public check inspects nested field {read[-1]!r} on a returned item"
                if any(len(r) == 1 and r[0] != read[0] for r in reads):
                    related.update((read[0], read[-1], r[0], core.digest(name)) for r in reads
                                   if len(r)==1 and type(r[0]) is int and type(read[0]) is int
                                   and r[0]!=read[0])
                    message += (" and a separate component of the same result. Trace updates to both "
                                "outputs on each branch. Check that changing one component does not "
                                "leave stale state on the corresponding item.")
                else:
                    message += ". Check whether the update reaches the item actually returned."
                observations.add(message)
    except (KeyError, ValueError, SyntaxError, UnicodeError, RecursionError, TypeError):
        return []
    if links is not None:
        links.update(related)
    return sorted(observations)
