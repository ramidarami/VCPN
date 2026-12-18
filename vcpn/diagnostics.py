"""Trace target execution in the verifier and report types and line locations only."""
import ast
import inspect
import json
import re
from .numeric_shapes import numeric_sites, tie_sites

MAX_FACTS = 8


def operand_types(message):
    """Extract type names from Python's operator errors without returning values."""
    qualified = r'[A-Za-z_][A-Za-z_0-9.]{0,63}'
    index_error = re.fullmatch(rf"(list|tuple) indices must be integers or slices, not ({qualified})", message)
    if index_error:
        return list(index_error.groups())
    patterns = (
        rf"'.{{1,12}}' not supported between instances of '({qualified})' and '({qualified})'",
        rf"unsupported operand type\(s\) for [^:]{{1,16}}: '({qualified})' and '({qualified})'",
        rf"bad operand type for unary [^:]{{1,8}}: '({qualified})'",
    )
    for pattern in patterns:
        match = re.fullmatch(pattern, message)
        if match:
            return list(match.groups())
    return []


def operation_at(tree, line, column=None):
    operations = (ast.Compare, ast.BinOp, ast.UnaryOp, ast.Subscript, ast.Call, ast.Attribute,
                  ast.BoolOp, ast.AugAssign)
    candidates = [node for node in ast.walk(tree) if isinstance(node, operations)
                  and node.lineno <= line <= node.end_lineno]
    if column is not None:
        candidates = [node for node in candidates
                      if (node.lineno, node.col_offset) <= (line, column)
                      < (node.end_lineno, node.end_col_offset)]
    return min(candidates, key=lambda node: (node.end_lineno-node.lineno,
               -node.col_offset), default=None) if column is not None else next(
        (node for node in candidates if isinstance(node, (ast.Compare, ast.BinOp, ast.AugAssign, ast.UnaryOp))),
        candidates[0] if candidates else None)


def observed_operation(tree, line, instruction):
    """Match the active instruction to a unique source operation, including its end."""
    if instruction is None:
        return None
    op = instruction.opname
    if op in ('CALL', 'CALL_KW', 'CALL_FUNCTION', 'CALL_METHOD', 'CALL_FUNCTION_KW', 'CALL_FUNCTION_EX'):
        kind = ast.Call
    elif op in ('BINARY_SUBSCR', 'STORE_SUBSCR', 'DELETE_SUBSCR', 'BINARY_SLICE', 'STORE_SLICE'):
        kind = ast.Subscript
    elif op in ('LOAD_ATTR', 'LOAD_METHOD', 'STORE_ATTR', 'DELETE_ATTR'):
        kind = ast.Attribute
    elif op in ('COMPARE_OP', 'CONTAINS_OP', 'IS_OP'):
        kind = ast.Compare
    elif op.startswith('UNARY_'):
        kind = ast.UnaryOp
    elif op.startswith('INPLACE_') or (op == 'BINARY_OP' and instruction.argrepr.endswith('=')):
        kind = ast.AugAssign
    elif op.startswith('BINARY_'):
        kind = ast.BinOp
    else:
        return None
    pos = getattr(instruction, 'positions', None)
    candidates = [node for node in ast.walk(tree) if isinstance(node, kind)
                  and node.lineno <= line <= node.end_lineno]
    if pos and pos.col_offset is not None and pos.end_col_offset is not None:
        candidates = [n for n in candidates
                      if (n.lineno, n.col_offset, n.end_lineno, n.end_col_offset)
                      == (pos.lineno, pos.col_offset, pos.end_lineno, pos.end_col_offset)]
    # With no column ranges (e.g. Python 3.10), never choose a sibling by AST order.
    if len(candidates) != 1:
        return None
    node = candidates[0]
    if isinstance(node, ast.Compare) and len(node.ops) != 1:
        return None
    return node


def operation_label(node):
    if node is None:
        return None
    # Redact constants and compact formatting before exporting a source expression.
    label = ast.unparse(node)
    import tokenize
    from io import StringIO
    pieces = ['literal' if token.type in (tokenize.NUMBER, tokenize.STRING) else token.string
              for token in tokenize.generate_tokens(StringIO(label).readline)
              if token.type not in (tokenize.ENDMARKER, tokenize.NEWLINE)]
    label = ' '.join(pieces)
    label = re.sub(r'\s+([\[\(\.])\s*|\s+([\]\),])', r'\1\2', label)
    return label if 0 < len(label) <= 180 and re.fullmatch(r'[A-Za-z0-9_ .\[\](),<>=!+*/%&|^~:@-]+', label) else None


def exception_fact(error, line, node, message, previous=None, inferred=()):
    operation = operation_label(node)
    if error=='NameError':
        missing = re.fullmatch(r"name '([A-Za-z][A-Za-z_0-9]*)' is not defined",message)
        if missing:
            operation = 'missing '+missing[1]
    operands = (operand_types(message) or list(inferred)) if operation else []
    # An operator error can quote a private fixture class. Keep the operation
    # but don't export arbitrary names from the exception message.
    safe = ('bool','int','float','str','bytes','tuple','list','dict','set','NoneType','object')
    return {'event': 'exception', 'type': error, 'line': line, 'previous_line': previous,
            'operation': operation, 'operand_types': operands if all(t in safe for t in operands) else []}


def render_fact(fact):
    if isinstance(fact, str):
        return fact
    if fact.get('event') == 'call_boundaries':
        return 'Helper calls were observed on a failing development path.'
    if fact.get('event') == 'consumer_index':
        return (f"The caller indexed the returned {fact['container']} from function line "
                f"{fact['line']} with a string and raised TypeError. Check the public return interface.")
    if fact.get('event') == 'return_origin':
        return (f"A differing component at return line {fact['line']} reads a local assigned "
                f"at function line {fact['producer']}. Check that data flow.")
    if fact.get('event') == 'shadow':
        return 'A local repair screen was performed.'
    if fact.get('event') == 'return_path':
        split = f" Path split after function line {fact['branch']}." if fact['branch'] else ''
        return 'Failed return at line ' + str(fact['line']) + ', executed lines ' + ','.join(map(str, fact['executed'])) + '.' + split
    result = f"Execution raised {fact['type']} at function line {fact['line']}."
    if fact['operation']:
        result += f" Failing operation: {fact['operation']}."
    if fact['operand_types']:
        result += f" Operand types: {', '.join(fact['operand_types'])}."
    if fact['previous_line'] is not None:
        result += f" Previously executed function line {fact['previous_line']}."
    return result


def graph_sites(function):
    """Locate reversed membership guards and widened mapping seed domains."""
    found = []
    domains = {}
    for part in ast.walk(function):
        if (isinstance(part,ast.Assign) and len(part.targets)==1 and isinstance(part.targets[0],ast.Name)
                and isinstance(part.value,ast.Call) and isinstance(part.value.func,ast.Name)
                and part.value.func.id=='set' and len(part.value.args)==1 and not part.value.keywords):
            arg=part.value.args[0]
            if (isinstance(arg,ast.Call) and not arg.args and not arg.keywords
                    and isinstance(arg.func,ast.Attribute) and arg.func.attr=='keys'):
                arg=arg.func.value
            if isinstance(arg,ast.Name):
                domains[part.targets[0].id]=arg.id
        if not isinstance(part,ast.If) or not isinstance(part.test,ast.Compare) or not part.body:
            continue
        test=part.test
        first=part.body[0]
        if (len(test.ops)!=1 or not isinstance(test.ops[0],ast.NotIn) or not isinstance(test.left,ast.Name)
                or not isinstance(first,ast.Expr) or not isinstance(first.value,ast.Call)):
            continue
        call=first.value
        checked=test.comparators[0]
        if not (isinstance(call.func,ast.Attribute) and call.func.attr=='add' and len(call.args)==1
                and not call.keywords and isinstance(call.args[0],ast.Name)):
            continue
        target=call.func.value
        if (isinstance(checked,ast.Subscript) and isinstance(target,ast.Subscript)
                and all(isinstance(item,ast.Name) for item in (checked.value,checked.slice,target.value,target.slice))
                and checked.value.id==target.value.id and checked.slice.id==call.args[0].id
                and target.slice.id==test.left.id and target.slice.id!=checked.slice.id):
            found.append(('reverse_membership',part.lineno,(target.value.id,target.slice.id,checked.slice.id),test))
    widened = {part.func.value.id for part in ast.walk(function) if isinstance(part,ast.Call)
               and isinstance(part.func,ast.Attribute) and part.func.attr=='update'
               and isinstance(part.func.value,ast.Name)}
    for part in ast.walk(function):
        if not isinstance(part,ast.ListComp) or len(part.generators)!=1:
            continue
        g=part.generators[0]
        if (isinstance(g.iter,ast.Name) and g.iter.id in domains and g.iter.id in widened
                and isinstance(g.target,ast.Name) and isinstance(part.elt,ast.Name)
                and part.elt.id==g.target.id and g.ifs):
            found.append(('outside_mapping_seed',part.lineno,(g.iter.id,domains[g.iter.id]),g.iter))
    return found


def branch_entries(tree, name):
    """Lines starting explicit multiline arms. This is not branch coverage."""
    definitions = [n for n in ast.walk(tree)
                   if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name == name]
    if len(definitions) != 1:
        return None
    pending = definitions[0].body.copy()
    sites = set()
    while pending:
        stmt = pending.pop()
        if isinstance(stmt, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):
            continue
        if isinstance(stmt, (ast.If, ast.For, ast.AsyncFor, ast.While, ast.ExceptHandler)):
            for arm in (stmt.body, getattr(stmt, 'orelse', ())):
                if arm and arm[0].lineno > stmt.lineno:
                    sites.add(arm[0].lineno)
        pending.extend(ast.iter_child_nodes(stmt))
    return sites


def split_visits(output):
    """Telemetry only. Missing measurements must never appear as successful checks."""
    lines = [l for l in output.splitlines() if l.startswith('VCPN_VISITS ')]
    if len(lines) != 1:
        return None, output
    match = re.fullmatch(r'VCPN_VISITS (\d{1,12}) (\d{1,9}) (\d{1,9})', lines[0])
    if not match:
        return None, output
    calls, reached, total = map(int, match.groups())
    if reached > total or (not calls and reached):
        return None, output
    return dict(calls=calls, reached=reached, total=total), output.replace(lines[0], '')


def source_fields(fn):
    """Stable indices for keys already present in the candidate, never in a test."""
    keys = set()
    for part in ast.walk(fn):
        nodes = (part.keys if isinstance(part, ast.Dict) else
                 [part.slice] if isinstance(part, ast.Subscript) else [])
        for key in nodes:
            if isinstance(key, ast.Constant) and type(key.value) is str and key.value.isidentifier():
                keys.add(key.value)
    return sorted(keys)


TRACE = r'''
import ast
import dis
import os
import re
from collections import deque
from itertools import islice
from functools import lru_cache

@lru_cache(maxsize=64)
def source_tree(path):
    with open(path, encoding='utf-8') as stream:
        return ast.parse(stream.read())

@lru_cache(maxsize=128)
def instructions(code):
    return {item.offset: item for item in dis.get_instructions(code)}

def known_type(node, local):
    if isinstance(node, ast.Name) and node.id in local:
        return scalar(local[node.id])
    if isinstance(node, ast.Constant):
        return scalar(node.value)
    return None

def inferred_operands(node, frame):
    if isinstance(node, ast.Compare):
        terms = [node.left, *node.comparators]
    elif isinstance(node, (ast.BinOp, ast.AugAssign)):
        terms = [node.left, node.right] if isinstance(node, ast.BinOp) else [node.target, node.value]
    elif isinstance(node, ast.UnaryOp):
        terms = [node.operand]
    elif isinstance(node, ast.Subscript):
        terms = [node.value, node.slice]
    else:
        return []
    found = [known_type(term, frame.f_locals) for term in terms]
    return [kind or 'object' for kind in found[:8]] if any(found) else []

def scalar(value):
    for cls in (bool, int, float, str, bytes, tuple, list, dict, set, type(None)):
        if type(value) is cls:
            return cls.__name__
    return 'object'

def argument_types(frame):
    # Use an iterator stack so a large container neither allocates a copy nor
    # hides a later field merely because the first element has a familiar type.
    code = frame.f_code
    count = code.co_argcount + code.co_kwonlyargcount + bool(code.co_flags & 4) + bool(code.co_flags & 8)
    stack = [iter((name, frame.f_locals[name]) for name in code.co_varnames[:count])]
    seen = set()
    result = {}
    remaining = 512
    while stack and remaining:
        item = next(stack[-1], None)
        if item is None:
            stack.pop()
            continue
        remaining -= 1
        path, value = item
        result[path] = scalar(value)
        if type(value) not in (list, tuple, dict) or id(value) in seen:
            continue
        seen.add(id(value))
        if type(value) is dict:
            stack.append(dict_fields(path, value))
        else:
            stack.append(sequence_fields(path, value))
    return result, bool(stack)

def dict_fields(path, value):
    for index, (key, field) in enumerate(value.items()):
        yield f'{path}.key[{index}]', key
        name = '.' + key if type(key) is str and key in allowed_fields else f'.value[{index}]'
        yield path + name, field

def sequence_fields(path, value):
    for index, field in enumerate(value):
        yield f'{path}[{index}]', field

visited_lines = set()
def watch_selection(previous, counts):
    # Forward events to the existing public-test observation hook. Store
    # only line counts in this guest, never a frame or caller arguments.
    def visit(frame, event, arg):
        nonlocal previous
        if previous is not None:
            previous = previous(frame,event,arg)
        if not caller_site or counts is not caller_site[0][2]:
            frame.f_trace = previous
            return previous
        if event == 'line':
            counts[frame.f_lineno] = counts.get(frame.f_lineno,0)+1
        return visit
    return visit

target_calls = 0
active_helper_calls = {}
last_helper_calls = []
helper_codes = {(os.path.normcase(os.path.abspath(path)),name,line):i
                for i,(path,name,line) in enumerate(helper_specs)}

def trace_helper(frame, parent, observed):
    code = frame.f_code
    index = helper_codes.get((os.path.normcase(os.path.abspath(code.co_filename)),
                             code.co_name,code.co_firstlineno))
    if index is None or len(observed)>=10:
        return None
    names = code.co_varnames[:code.co_argcount+code.co_kwonlyargcount]
    types = [scalar(frame.f_locals.get(name)) for name in names[:12]]
    position = parent.f_lineno-parent.f_code.co_firstlineno+1
    if position<=0:
        return None
    def observe_helper(current,event,result):
        if event=='return':
            op = instructions(code).get(current.f_lasti)
            if op is not None and op.opname.startswith('RETURN'):
                members = [scalar(v) for v in result] if type(result) is tuple and len(result)<=8 else []
                # This is evidence of a call shape, not a count of iterations.
                row = [index,position,types,scalar(result),members]
                if row not in observed:
                    observed.append(row)
        return observe_helper
    frame.f_trace_lines = False
    return observe_helper

def trace(frame, event, arg):
    global target_calls
    code = frame.f_code
    if (code.co_name != symbol or
            os.path.normcase(os.path.abspath(code.co_filename)) != os.path.normcase(os.path.abspath(filename))):
        parent = frame.f_back
        observed = active_helper_calls.get(id(parent))
        if observed is not None:
            return trace_helper(frame,parent,observed)
        return None
    target_calls += 1
    helper_calls = []
    if helper_codes:
        active_helper_calls[id(frame)] = helper_calls
    arguments, limited = argument_types(frame)
    observed_inputs = shadow.start(frame) if shadow is not None else None
    steps = deque(maxlen=128)
    overflow = False
    first_line = code.co_firstlineno
    exception = None
    sites = {}
    numeric = {}
    ratios = {}
    ties = {}
    seen_ties = set()
    for definition in (() if lean_trace else source_tree(code.co_filename).body):
        if isinstance(definition,(ast.FunctionDef,ast.AsyncFunctionDef)) and definition.name==symbol:
            for rule, absolute, names, _ in graph_sites(definition):
                sites.setdefault(absolute-first_line+1,[]).append((rule,names))
            for rule, absolute, names, _, _ in numeric_sites(definition):
                numeric.setdefault(absolute-first_line+1,[]).append((rule,names))
            for _,compare,_,names in tie_sites(definition):
                ties[compare.lineno-first_line+1]=names[4:6]
            for div in ast.walk(definition):
                if (isinstance(div,ast.BinOp) and isinstance(div.op,ast.Div)
                        and isinstance(div.left,ast.Name) and isinstance(div.right,ast.Name)):
                    ratios.setdefault(div.lineno-first_line+1,[]).append((div.left.id,div.right.id))

    def observe(frame, event, arg):
        nonlocal exception, overflow
        line = frame.f_lineno - first_line + 1
        if event == 'line':
            if len(steps) == steps.maxlen:
                overflow = True
            visited_lines.add(frame.f_lineno)
            locals_at_line = {k:scalar(v) for k,v in islice(frame.f_locals.items(),48) if k.isidentifier()}
            current=frame.f_locals
            if line in ties:
                a,b=ties[line]
                a,b=current.get(a),current.get(b)
                if type(a) is int and type(b) is int and a==b:
                    seen_ties.add(line)
            for rule,names in sites.get(line,()):
                values=[current.get(k) for k in names]
                if rule=='reverse_membership':
                    graph,left,right=values
                    if type(graph) is dict and type(left) in (str,int,bytes) and type(right) in (str,int,bytes):
                        forward,backward=graph.get(left),graph.get(right)
                        if type(forward) is set and type(backward) is set and right not in forward and left in backward:
                            locals_at_line['@'+rule]='bool'
                else:
                    expanded,declared=values
                    if type(expanded) is set and type(declared) is dict and any(
                            type(key) in (str,int,bytes) and key not in declared for key in expanded):
                        locals_at_line['@'+rule]='bool'
            for rule,names in numeric.get(line,()):
                values=[current.get(k) for k in names]
                if rule=='accumulator_prefix':
                    total,sequence,start,end,offset=values
                    if (type(total) is int and total==0 and type(sequence) in (list,tuple)
                            and all(type(i) is int for i in (start,end,offset))
                            and 0<=start<end-1<len(sequence) and end==start+offset
                            and all(type(sequence[k]) is int for k in range(start,end-1))):
                        locals_at_line['#'+rule]='bool'
                elif rule=='previous_dp_row':
                    if type(values[0]) is int and values[0]==0:
                        locals_at_line['#'+rule]='bool'
                elif all(type(v) is float and v==float('inf') for v in values):
                    locals_at_line['#'+rule]='bool'
            for a,b in ratios.get(line,()):
                left,right=current.get(a),current.get(b)
                if (type(left) is int and type(right) is int and right>0
                        and 53<left.bit_length()<1024 and int(float(left))!=left):
                    locals_at_line['#imprecise_ratio']='bool'
            steps.append((line, locals_at_line))
        elif event == 'exception':
            kind = arg[0]
            name = kind.__name__ if getattr(__import__('builtins'),kind.__name__,None) is kind else 'Exception'
            instruction = instructions(code).get(frame.f_lasti)
            tree = source_tree(code.co_filename)
            if lean_trace:
                # Propagation in CPython 3.11+ can stop inside the call's inline
                # cache. dis omits those slots from its instruction sequence.
                if (instruction is None and 0 <= frame.f_lasti < len(code.co_code)
                        and code.co_code[frame.f_lasti] == dis.opmap.get('CACHE')):
                    instruction = next((i for i in reversed(instructions(code).values())
                                        if i.offset < frame.f_lasti), None)
                node = observed_operation(tree, frame.f_lineno, instruction)
            else:
                column = getattr(getattr(instruction,'positions',None),'col_offset',None)
                node = operation_at(tree, frame.f_lineno, column)
            previous = next((step for step,_ in reversed(steps) if step != line), None)
            # Inner operator errors describe the callee's operands, even for a
            # built-in call whose traceback has no Python frame below this one.
            boundary = lean_trace and (isinstance(node, ast.Call) or getattr(arg[2], 'tb_next', None) is not None)
            message = str(arg[1]) if not boundary and kind in (TypeError,NameError) else ''
            inferred = () if boundary else inferred_operands(node, frame)
            if lean_trace and 'object' in inferred:
                inferred = ()
            exception = exception_fact(name, line, node, message, previous, inferred)
        elif event == 'return':
            active_helper_calls.pop(id(frame),None)
            last_helper_calls[:] = helper_calls
            instruction = instructions(code).get(frame.f_lasti)
            normal = instruction and instruction.opname.startswith(('RETURN', 'YIELD'))
            if shadow is not None:
                shadow.finish(observed_inputs, arg, normal)
            if steps:
                steps[-1][1].update({f'#tied_dp_value:{site}':'bool' for site in seen_ties})
            pending.append((arguments, limited, list(steps), line, scalar(arg), None if normal else exception, overflow))
            caller_site.clear()
            if (normal and lean_trace and type(arg) is dict and frame.f_back is not None
                    and len(pending)==1):
                caller = frame.f_back
                caller_site.append((id(caller),caller.f_lasti,{caller.f_lineno:1}))
                caller.f_trace = watch_selection(caller.f_trace,caller_site[0][2])
            returned.clear()
            if normal and (type(arg) in (tuple,list) or (lean_trace and type(arg) is dict)):
                returned.append(arg)
                # Record object references only for explicit flat return literals.
                # A later mutation by the caller invalidates this observation.
                if lean_trace and (type(arg) is dict or (type(arg) is list and len(arg) in literal_sizes(code.co_filename))):
                    returned.append(tuple(arg.items()) if type(arg) is dict else tuple(arg))
        return observe
    return observe

pending = deque(maxlen=8)
caller_site = []
returned = []
consumer_errors = set()
return_origins = set()
membership_checks = set()
passed = deque(maxlen=32)
failed = deque(maxlen=MAX_FACTS)

@lru_cache(maxsize=1)
def literal_sizes(path):
    return {len(n.keys if isinstance(n,ast.Dict) else n.elts) for n in ast.walk(source_tree(path))
            if isinstance(n,(ast.List,ast.Dict))}

def check_components(test, err):
    # Compare only flat builtin fields of the very object a development assertion
    # received. Export two source locations, never a key, operand or literal.
    if (not lean_trace or not err or err[0] is not AssertionError or len(pending)!=1
            or not returned or not any(test.id() in ids for ids in selected.values())):
        return
    result = returned[0]
    if type(result) is not tuple:
        if len(returned)!=2 or len(returned[1])!=len(result):
            return
        if type(result) is dict:
            if any(k is not a or v is not b for (k,v),(a,b) in zip(result.items(),returned[1])):
                return
        elif any(a is not b for a,b in zip(result,returned[1])):
            return
    tb = err[2]
    while tb:
        f = tb.tb_frame
        tb = tb.tb_next
        if (f.f_globals.get('__name__')!='unittest.case' or f.f_locals.get('self') is not test
                or f.f_code.co_name not in ('assertEqual','assertSequenceEqual','assertTupleEqual',
                                            'assertListEqual','assertDictEqual')):
            continue
        a,b = (f.f_locals[k] for k in f.f_code.co_varnames[1:3])
        if result is not a and result is not b:
            return
        other = b if result is a else a
        if type(other) is not type(result) or len(result)!=len(other):
            return
        break
    else:
        return
    _,_,steps,line,_,_,overflow = pending[0]
    if overflow:
        return
    fn, = (n for n in source_tree(filename).body if isinstance(n,ast.FunctionDef) and n.name==symbol)
    if fn.decorator_list or any(isinstance(n,(ast.Lambda,ast.ClassDef,ast.AsyncFunctionDef,ast.FunctionDef))
                                and n is not fn for n in ast.walk(fn)):
        return
    value, = (n.value for n in ast.walk(fn) if isinstance(n,ast.Return) and n.lineno-fn.lineno+1==line)
    if type(result) is dict:
        if not isinstance(value,ast.Dict) or not all(isinstance(k,ast.Constant) and type(k.value) is str
                                                     for k in value.keys):
            return
        keys = [k.value for k in value.keys]
        if (any(type(k) is not str for d in (result,other) for k in d) or len(set(keys))!=len(keys)
                or set(keys)!=result.keys() or result.keys()!=other.keys()):
            return
        pairs = ((expr,result[k],other[k]) for k,expr in zip(keys,value.values))
    elif isinstance(value,(ast.List,ast.Tuple)) and not any(isinstance(e,ast.Starred) for e in value.elts):
        if len(value.elts)!=len(result):
            return
        pairs = zip(value.elts,result,other)
    else:
        return
    for expr,x,y in pairs:
        if not isinstance(expr,ast.Name) or any(scalar(v) not in ('int','float','bool','str','bytes','NoneType')
                                                for v in (x,y)) or x==y:
            continue
        writes = [n for n in ast.walk(fn) if isinstance(n,ast.Name) and n.id==expr.id
                  and isinstance(n.ctx,ast.Store)]
        if len(writes)==1:
            where = writes[0].lineno-fn.lineno+1
            if where<line and sum(step==where for step,_ in steps)==1:
                return_origins.add((line,where))

def checked_field(test, err):
    # Require a single result, a direct selection in its caller and a failing
    # development comparison on that object (or one member of its tuple).
    if (not caller_site or len(pending)!=1 or pending[0][-1] or not err
            or err[0] is not AssertionError or len(returned)!=2
            or not any(test.id() in ids for ids in selected.values())):
        return
    obj, snapshot = returned
    if (type(obj) is not dict or len(obj)!=len(snapshot)
            or any(type(k) is not str or k is not old_k or v is not old_v
                   for (k,v),(old_k,old_v) in zip(obj.items(),snapshot))):
        return
    caller_id, offset, visits = caller_site[0]
    tb = err[2]
    while tb and id(tb.tb_frame)!=caller_id:
        tb = tb.tb_next
    if not tb:
        return
    frame = tb.tb_frame
    # Unexecuted ways to handle the same container are not competing reads.
    # Do not infer a specific field from a repeated read on the same line.
    lines = {i:line for a,b,line in frame.f_code.co_lines()
             for i in range(a,b,2) if line in visits and b>offset and a<=tb.tb_lasti}
    ops = [op for op in instructions(frame.f_code).values()
           if offset<op.offset<=tb.tb_lasti and op.offset in lines]
    if not ops or ops[0].opname!='STORE_FAST':
        return
    root, local = ops[0].argval, frame.f_locals
    reads = ('LOAD_FAST','LOAD_FAST_CHECK')
    accesses = [(i,ops[i-1]) for i,op in enumerate(ops) if i>=2 and op.opname=='BINARY_SUBSCR'
                and ops[i-2].opname in reads and ops[i-2].argval==root]
    if len(accesses)!=1:
        return
    pos, index = accesses[0]
    if visits[lines[ops[pos].offset]]!=1:
        return
    if index.opname in reads:
        key = local[index.argval]
    elif index.opname=='LOAD_CONST':
        key = index.argval
    else:
        return
    if type(key) is not str or key not in obj:
        return
    part = obj[key]
    # A carried local may replace the container. Do not infer data flow
    # solely from value equality (especially interned numbers and strings).
    tail = ops[pos+1:]
    if not tail:
        return
    alias = tail[0].argval if tail[0].opname=='STORE_FAST' else None
    if alias:
        if local[alias] is not part or not any(op.opname in reads and op.argval==alias for op in tail):
            return
    calls = [op for op in tail if op.opname in ('CALL','CALL_METHOD','CALL_FUNCTION','CALL_KW','CALL_FUNCTION_KW')]
    if len(calls)!=1 or any(op.opname in ('STORE_SUBSCR','DELETE_SUBSCR') for op in tail):
        return
    if alias!=root and local[root] is not obj:
        return
    if any(op.opname in ('STORE_FAST','DELETE_FAST') and op.argval in (root,alias)
           for op in ops[1:] if not (alias and op is tail[0])):
        return
    tb = tb.tb_next
    while tb:
        f = tb.tb_frame
        if f.f_globals.get('__name__')=='unittest.case' and f.f_locals.get('self') is test:
            if f.f_code.co_name not in ('assertEqual','assertAlmostEqual','assertIs','assertSequenceEqual','assertTupleEqual'):
                return
            operands = [f.f_locals[k] for k in f.f_code.co_varnames[1:3]]
            matched = [v is part or (type(part) is tuple and any(v is p for p in part)) for v in operands]
            if sum(matched)!=1:
                return
            fn, = (n for n in source_tree(filename).body if isinstance(n,ast.FunctionDef) and n.name==symbol)
            return source_fields(fn).index(key)
        tb = tb.tb_next

def check_consumer(err):
    # Only an actual failing operation on the exact object leaving this call
    # counts. Do not export caller names, keys, values, constants or assertion text.
    if not returned or type(returned[0]) is dict or not err or err[0] is not TypeError or len(pending)!=1:
        return
    tb = err[2]
    if tb is None:
        return
    while tb.tb_next is not None:
        tb = tb.tb_next
    frame = tb.tb_frame
    recent = deque((op for op in instructions(frame.f_code).values()
                    if op.offset<=tb.tb_lasti),maxlen=3)
    if len(recent)!=3:
        return
    obj, index, access = recent
    local_loads = ('LOAD_FAST','LOAD_FAST_CHECK')
    if (access.offset != tb.tb_lasti or access.opname!='BINARY_SUBSCR'
            or access.is_jump_target or index.is_jump_target or obj.opname not in local_loads
            or frame.f_locals.get(obj.argval) is not returned[0]):
        return
    if ((index.opname in local_loads and type(frame.f_locals.get(index.argval)) is str)
            or (index.opname=='LOAD_CONST' and type(index.argval) is str)):
        consumer_errors.add((pending[0][3],type(returned[0]).__name__))

def observe_check(test, err, key_index=None, calls=None, ref=None):
    if shadow is not None:
        shadow.check(err)
    # A test can compare several executions, or check shared state after them.
    # unittest reports the assertion outcome, not which invocation produced it.
    if len(pending) == 1:
        record = (id(test), pending[0])
        if err:
            # Keep calls in the same bounded record as their own line visits.
            failed.append((*record,key_index,calls,ref) if key_index is not None or calls or ref else record)
        else:
            passed.append(record)
    pending.clear()

def prefix_length(a,b):
    for index,(left,right) in enumerate(zip(a,b)):
        if left[0] != right[0]:
            return index
    return min(len(a),len(b))

def differences(current, other, limit):
    changed = (f'{name}: {kind}' + (f' (passing: {other[name]})' if name in other else '')
               for name,kind in current.items() if not name.startswith(('@','#'))
               if kind != other.get(name) and len(name) <= 96)
    return ', '.join(islice(changed,limit))

def ratio_sites(steps, splits, divisions):
    result = set()
    for current,local in steps:
        if current not in splits:
            continue
        for a,b in divisions.get(current,()):
            if local.get(a)==local.get(b)=='int':
                result.add(current)
    return result

def compared_ratios(steps, other_steps, divisions):
    # Compare observed outgoing edges, including loop/branch decisions that
    # occur after the first path split.
    def edges(path):
        result = {}
        for (line,_),(following,_) in zip(path,path[1:]):
            result.setdefault(line,set()).add(following)
        return result
    left,right = edges(steps),edges(other_steps)
    differs = {line for line in left.keys() | right.keys() if left.get(line)!=right.get(line)}
    if not differs:
        return set()
    # Restrict observations to arithmetic executed on a failing route, with
    # integer operands at the same source operation on a passing route.
    return ratio_sites(steps,left,divisions) & ratio_sites(other_steps,right,divisions)

def summarize():
    facts = []
    paths = []
    call_logs = []
    ratio_facts = set()
    graph_facts = set()
    numeric_facts = set()
    divisions = {}
    for function in source_tree(filename).body:
        if not isinstance(function,(ast.FunctionDef,ast.AsyncFunctionDef)) or function.name!=symbol:
            continue
        for part in ast.walk(function):
            if (isinstance(part,ast.BinOp) and isinstance(part.op,ast.Div)
                    and isinstance(part.left,ast.Name) and isinstance(part.right,ast.Name)):
                divisions.setdefault(part.lineno-function.lineno+1,[]).append((part.left.id,part.right.id))
    for test, (args, limited, steps, line, result, error, overflow), *details in failed:
        source_key, calls, ref = details or (None,None,None)
        executed = sorted({site for site, _ in steps if site > 0})
        if calls and all(row[1] in executed for row in calls):
            log = dict(event='call_boundaries',executed=executed,calls=calls)
            if ref and len({f[-1] for f in failed if len(f)==5})>1:
                log['check_ref'] = ref
            if log not in call_logs:
                call_logs.append(log)
        if error:
            if error not in facts:
                facts.append(error)
            continue
        branch = None
        for site,known in steps:
            for label in known:
                if label.startswith('#'):
                    rule,_,original_site=label[1:].partition(':')
                    numeric_facts.add((rule,int(original_site) if original_site else site))
        reference = max((item for item in passed if item[1][5] is None and not limited and not item[1][1]
                         and not overflow and not item[1][6]),
                        key=lambda item: (item[0]==test, item[1][0]==args, prefix_length(steps,item[1][2])),
                        default=None)
        parts = [f'Failing path exited at function line {line} with return type {result}.']
        if reference:
            other_args,_,other_steps,other_line,other_result,_,_ = reference[1]
            ratio_facts.update(compared_ratios(steps,other_steps,divisions))
            witnessed=lambda path: {(label[1:],site) for site,known in path for label in known if label.startswith('@')}
            graph_facts.update(witnessed(steps)-witnessed(other_steps))
            prefix = prefix_length(steps,other_steps)
            if 0 < prefix < min(len(steps),len(other_steps)) and steps[prefix-1][0] > 0:
                shared = branch = steps[prefix-1][0]
                parts.append(f'Path split after function line {shared}: failing next {steps[prefix][0]}, passing next {other_steps[prefix][0]}.')
            else:
                parts.append(f'Passing path exited at function line {other_line} with return type {other_result}.')
            fields = differences(args,other_args,6)
            failing_locals = steps[prefix-1][1] if prefix else {}
            passing_locals = other_steps[prefix-1][1] if prefix else {}
            locals_diff = differences(failing_locals,passing_locals,4)
        else:
            fields = differences(dict(sorted(args.items(),key=lambda item: (item[1] not in ('bool','NoneType'),))),{},6)
            locals_diff = ''
        if fields:
            parts.append('Observed argument field types: '+fields+'.')
        if locals_diff:
            parts.append('Observed local types at shared line: '+locals_diff+'.')
        if limited:
            parts.append('Argument observation incomplete.')
        path = {'event':'return_path', 'line':line, 'branch':branch, 'executed':executed}
        if ref:
            path['check_ref'] = ref
        if source_key is not None:
            path['source_key'] = source_key
        if line > 0 and line in executed and path not in paths:
            paths.append(path)
        fact = ' '.join(parts)
        if fact not in facts:
            facts.append(fact)
    # Keep the failing exit, its branch and producers together, without input values.
    errors = [fact for fact in facts if isinstance(fact, dict)]
    facts = errors + paths + [fact for fact in facts if isinstance(fact, str)]
    screen = shadow.receipt() if shadow is not None else None
    consumer = [dict(event='consumer_index',line=line,container=kind)
                for line,kind in sorted(consumer_errors)]
    origins = [dict(event='return_origin',line=line,producer=site) for line,site in sorted(return_origins)]
    membership = [dict(event='return_membership',line=line,key_index=key)
                  for line,key in sorted(membership_checks,key=lambda observation:
                                         (observation[0], -1 if observation[1] is None else observation[1]))]
    summary = (([screen] if screen else []) + consumer + membership + origins + [f'Numeric observation {rule} at function line {site} on the failing path.'
             for rule,site in sorted(numeric_facts)]
            + [f'Graph observation {rule} at function line {site} only on the failing path.'
             for rule,site in sorted(graph_facts)]
            + [f'Integer division at function line {site} on different passing and failing paths.'
             for site in sorted(ratio_facts)] + facts)
    # Share the wire limit. Reserve the leading general diagnosis on saturation.
    # A ninth item would invalidate the entire receipt at the host boundary.
    available = MAX_FACTS - bool(summary)
    logs = call_logs[:available]
    return summary[:MAX_FACTS-len(logs)] + logs

def observe_outcome(test, err):
    key_index = None
    try:
        key_index = checked_field(test,err)
        check_components(test,err)
    except (IndexError,KeyError,TypeError,ValueError,AttributeError,RecursionError):
        pass
    calls = None
    if (err and last_helper_calls and len(pending)==1 and not pending[0][-1]
            and any(test.id() in ids for ids in selected.values())):
        calls = last_helper_calls.copy()
    last_helper_calls.clear()
    try:
        if (lean_trace and len(pending)==1 and not pending[0][-1] and not pending[0][5]
                and pending[0][3]>0 and any(test.id() in ids for ids in selected.values())):
            observe_membership = globals().get('public_return_membership')
            membership = observe_membership(test,err) if observe_membership else None
            if membership is not None:
                membership_checks.add((pending[0][3],membership[0]))
    except (IndexError,KeyError,TypeError,ValueError,AttributeError,RecursionError):
        pass
    caller_site.clear()
    check_consumer(err)
    returned.clear()
    ref = None
    if err and lean_trace and len(pending)==1 and any(test.id() in names for names in selected.values()):
        import hashlib
        ref = hashlib.sha256(test.id().encode()).hexdigest()
    observe_check(test, err, key_index, calls, ref)

previous_subtest = Receipt.addSubTest
def on_subtest(self,test,subtest,err):
    observe_outcome(test,err)
    previous_subtest(self,test,subtest,err)
if lean_trace and sys.version_info < (3,11):
    # unittest 3.10 queues all subtest callbacks until the method returns.
    # Take the observation at block exit, before the next invocation can
    # replace it. Leave the original result and exception handling intact.
    import contextlib
    previous_block = unittest.TestCase.subTest
    @contextlib.contextmanager
    def observed_block(self,*args,**kwargs):
        with previous_block(self,*args,**kwargs):
            try:
                yield
            except unittest.SkipTest:
                pending.clear()
                last_helper_calls.clear()
                caller_site.clear()
                returned.clear()
                raise
            except Exception:
                observe_outcome(self,sys.exc_info())
                raise
            else:
                observe_outcome(self,None)
    unittest.TestCase.subTest = observed_block
else:
    Receipt.addSubTest = on_subtest

def wrap(original, failed):
    def callback(self,test,*args):
        observe_outcome(test,args[0] if failed and args else None)
        original(self,test,*args)
    return callback
Receipt.addSuccess = wrap(Receipt.addSuccess,False)
Receipt.addFailure = wrap(Receipt.addFailure,True)
Receipt.addError = wrap(Receipt.addError,True)
previous_stop = Receipt.stopTest
def on_stop(self,test):
    caller_site.clear()
    returned.clear()
    last_helper_calls.clear()
    if shadow is not None:
        shadow.reset()
    pending.clear()
    previous_stop(self,test)
Receipt.stopTest = on_stop
sys.settrace(trace)
'''


def instrument(script, target):
    if not target:
        return script
    filename, symbol, fields, *projection = target
    marker = 'r=unittest.TextTestRunner('
    prefix = 'filename,symbol,allowed_fields=' + repr((filename, symbol, tuple(sorted(fields)))) + '\n'
    lean = projection[:2] == [None, 'navigate']
    prefix += 'lean_trace=' + repr(lean) + '\n'
    prefix += 'MAX_FACTS=' + repr(MAX_FACTS) + '\n'
    prefix += 'helper_specs=' + repr(projection[2] if lean and len(projection)==3 else ()) + '\n'
    # The traced receipt supplies structured diagnostics and per-check marks.
    # Avoid duplicate assertion tracebacks on the finite guest serial channel.
    prefix += 'Receipt.printErrors = lambda self: None\nshadow = None\n'
    if projection and projection[0] is not None:
        from . import shadow as guest
        prefix += inspect.getsource(guest) + '\nshadow = Shadow(' + repr(projection[0]) + ')\n'
    tail = "sys.settrace(None)\nprint('\\nVCPN_DIAG '+json.dumps(summarize()),flush=True)\n"
    tail += """try:
    sites = branch_entries(source_tree(filename), symbol)
    if sites is not None:
        print('VCPN_VISITS',target_calls,len(sites & visited_lines),len(sites),flush=True)
except (SyntaxError, ValueError, OSError, RecursionError):
    pass
"""
    helpers = '\n'.join(inspect.getsource(helper) for helper in
                        (operand_types, operation_at, observed_operation, operation_label, exception_fact,
                         graph_sites, numeric_sites, tie_sites, branch_entries, source_fields))
    return script.replace(marker, prefix + helpers + '\n' + TRACE + '\n' + marker, 1).replace(
        "print('VCPN_TEST_CHECKS ", tail + "print('VCPN_TEST_CHECKS ", 1)


SCALAR = r'(?:bool|int|float|str|bytes|tuple|list|dict|set|NoneType|object)'
EXCEPTION = r'(?:[A-Za-z_][A-Za-z_0-9]*)'
IDENTIFIER = r'[A-Za-z_]\w*'
PATH = rf'{IDENTIFIER}(?:(?:\[\d+\])|(?:\.{IDENTIFIER}))*'
TYPE_FIELD = rf'{PATH}: {SCALAR}(?: \(passing: {SCALAR}\))?'
COMPARISON = (
    rf'Failing path exited at function line \d+ with return type {SCALAR}\. '
    rf'(?:Observed {EXCEPTION} at function line \d+\. )?'
    rf'(?:(?:Path split after function line \d+: failing next \d+, passing next \d+|'
    rf'Passing path exited at function line \d+ with return type {SCALAR})\. )?'
    rf'(?:Observed argument field types: {TYPE_FIELD}(?:, {TYPE_FIELD})*\. )?'
    rf'(?:Observed local types at shared line: {TYPE_FIELD}(?:, {TYPE_FIELD})*\. )?'
    r'(?:Argument observation incomplete\.)?'
)
SHAPE = SCALAR
for _ in range(2):
    pair = rf'{IDENTIFIER}:{SHAPE}'
    SHAPE = rf'(?:{SCALAR}|(?:tuple|list)\[{SHAPE}\]|dict\{{{pair}(?:, {pair})*\}})'
LEGACY = (rf'Arguments (?:{IDENTIFIER}={SHAPE}(?:, {IDENTIFIER}={SHAPE})*)?\. '
          rf'(?:Observed {EXCEPTION} at function line \d+\. )?'
          rf'Last line \d+, return type (?:{SCALAR}|unknown)\.')


def valid_fact(item):
    if isinstance(item,dict) and 'check_ref' in item:
        if (item.get('event') not in ('return_path','call_boundaries')
                or not isinstance(item['check_ref'],str) or not re.fullmatch('[0-9a-f]{64}',item['check_ref'])):
            return False
        item = {k:v for k,v in item.items() if k!='check_ref'}
    if isinstance(item,dict) and item.get('event')=='call_boundaries':
        if item.keys()!={'event','executed','calls'}:
            return False
        lines, calls = item['executed'], item['calls']
        if (not isinstance(lines,list) or not 0<len(lines)<=128
                or any(type(line) is not int or not 0<line<10**8 for line in lines)
                or lines!=sorted(set(lines)) or not isinstance(calls,list) or not 0<len(calls)<=10):
            return False
        def kinds(names,cap):
            return isinstance(names,list) and len(names)<=cap and all(
                isinstance(k,str) and re.fullmatch(SCALAR,k) for k in names)
        return all(isinstance(c,list) and len(c)==5 and type(c[0]) is int and 0<=c[0]<10**6
                   and type(c[1]) is int and c[1] in lines and kinds(c[2],12)
                   and kinds([c[3]],1) and kinds(c[4],8) and (not c[4] or c[3]=='tuple')
                   for c in calls)
    if isinstance(item,dict) and item.get('event')=='return_membership':
        return (item.keys()=={'event','line','key_index'} and type(item['line']) is int
                and 0<item['line']<10**8 and (item['key_index'] is None or
                (type(item['key_index']) is int and 0<=item['key_index']<10**8)))
    if isinstance(item,dict) and item.get('event')=='return_origin':
        return (item.keys()=={'event','line','producer'} and type(item['line']) is int
                and type(item['producer']) is int and 0<item['producer']<item['line']<10**8)
    if isinstance(item,dict) and item.get('event')=='consumer_index':
        return (item.keys()=={'event','line','container'} and item['container'] in ('list','tuple')
                and type(item['line']) is int and 0<item['line']<10**8)
    if isinstance(item, str):
        if 'Path split after function line 0:' in item:
            return False
        return bool(re.fullmatch(COMPARISON,item+' ') or re.fullmatch(COMPARISON,item)
                    or re.fullmatch(r'Failed execution lines [1-9]\d{0,7}(?:,[1-9]\d{0,7}){0,127}\.',item)
                    or re.fullmatch(LEGACY,item)
                    or re.fullmatch(r'Numeric observation (?:accumulator_prefix|previous_dp_row|maximize_positive_infinity|imprecise_ratio|tied_dp_value) at function line [1-9]\d* on the failing path\.',item)
                    or re.fullmatch(r'Graph observation (?:reverse_membership|outside_mapping_seed) at function line [1-9]\d* only on the failing path\.',item)
                    or re.fullmatch(r'Integer division at function line [1-9]\d* on different passing and failing paths\.',item))
    if isinstance(item, dict) and item.get('event') == 'shadow':
        from .projection import valid_screen
        return valid_screen(item)
    if isinstance(item, dict) and item.get('event') == 'return_path':
        if 'source_key' in item and (type(item['source_key']) is not int or not 0<=item['source_key']<10**8):
            return False
        if set(item)-{'source_key'} != {'event','line','branch','executed'}:
            return False
        lines = item['executed']
        return (isinstance(lines, list) and 0 < len(lines) <= 128
                and all(type(n) is int and 0 < n < 10**8 for n in lines)
                and lines == sorted(set(lines)) and type(item['line']) is int and item['line'] in lines
                and (item['branch'] is None or type(item['branch']) is int and item['branch'] in lines))
    if not isinstance(item, dict) or set(item) != {
            'event','type','line','previous_line','operation','operand_types'}:
        return False
    label, types = item['operation'], item['operand_types']
    return (item['event']=='exception' and isinstance(item['type'], str)
            and bool(re.fullmatch(EXCEPTION,item['type']))
            and type(item['line']) is int and item['line'] > 0
            and (item['previous_line'] is None or type(item['previous_line']) is int and item['previous_line'] > 0)
            and (label is None or isinstance(label,str) and 0 < len(label) <= 180
                 and bool(re.fullmatch(r'[A-Za-z0-9_ .\[\](),<>=!+*/%&|^~:@-]+',label)))
            and isinstance(types,list) and len(types)<=8
            and all(isinstance(kind,str) and re.fullmatch(SCALAR,kind) for kind in types))


def split_facts(output):
    lines = [line for line in output.splitlines() if line.startswith('VCPN_DIAG ')]
    if len(lines) != 1:
        return [], output
    try:
        facts = json.loads(lines[0].removeprefix('VCPN_DIAG '))
    except ValueError:
        return [], output
    if not isinstance(facts, list) or len(facts)>MAX_FACTS or not all(map(valid_fact, facts)):
        return [], output
    return facts, output.replace(lines[0], '')
