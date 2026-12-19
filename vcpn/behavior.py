"""Compare a small pure-Python subset as data against an approved reference.

No importing, compiling or running project code. Unsupported expressions and
unexplored paths carry no evidence. Reports contain call names, never results.
"""
import ast
import builtins
from copy import deepcopy
import inspect
import operator
from dataclasses import dataclass
from itertools import islice


class Unsupported(Exception):
    pass


@dataclass(frozen=True)
class Value:
    value: object
    calls: frozenset = frozenset()


MATH = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul,
        ast.FloorDiv: operator.floordiv, ast.Mod: operator.mod, ast.Div: operator.truediv}
REL = {ast.Eq: operator.eq, ast.NotEq: operator.ne, ast.Lt: operator.lt,
       ast.LtE: operator.le, ast.Gt: operator.gt, ast.GtE: operator.ge,
       ast.Is: operator.is_, ast.IsNot: operator.is_not, ast.In: lambda a,b: a in b,
       ast.NotIn: lambda a,b: a not in b}


def bounded(value, depth=0):
    kind=type(value)
    if value is None or kind is bool:
        return value
    if kind in (int,float) and abs(value)<=10**9:
        return value
    if kind is str and len(value)<=128:
        return value
    if kind is tuple and len(value)<=24 and depth<3:
        return tuple(bounded(v,depth+1) for v in value)
    raise Unsupported


def combined(output,*args):
    return Value(bounded(output),frozenset().union(*(arg.calls for arg in args)))


class Module:
    def __init__(self,source):
        if len(source)>96_000:
            raise Unsupported
        self.tree=ast.parse(source)
        self.functions={}
        self.constants={}
        self.remaining=24_000
        for n in self.tree.body:
            if isinstance(n, ast.FunctionDef) and not n.decorator_list and self.free(n.name):
                self.functions[n.name]=n
            elif isinstance(n,ast.Assign) and len(n.targets)==1 and isinstance(n.targets[0],ast.Name):
                name=n.targets[0].id
                if not self.free(name):
                    raise Unsupported
                self.constants[name]=self.expr(n.value,self.constants,0,static=True)
            elif isinstance(n,ast.Expr) and isinstance(n.value,ast.Constant) and isinstance(n.value.value,str):
                continue
            else:
                raise Unsupported
        if len(self.functions)>32:
            raise Unsupported

    def free(self,name):
        return name not in self.functions and name not in self.constants

    def step(self):
        self.remaining-=1
        if self.remaining<0:
            raise Unsupported

    def signature(self,node):
        p=inspect.Parameter
        a=node.args
        if a.vararg or a.kwarg:
            raise Unsupported
        positional=a.posonlyargs+a.args
        defaults=[None]*(len(positional)-len(a.defaults))+a.defaults
        def param(parameter,kind,default):
            v=p.empty if default is None else self.expr(default,self.constants,0,static=True)
            return p(parameter.arg,kind,default=v)
        parameters=[param(x,p.POSITIONAL_ONLY if i<len(a.posonlyargs) else p.POSITIONAL_OR_KEYWORD,d)
                    for i,(x,d) in enumerate(zip(positional,defaults))]
        parameters.extend(param(x,p.KEYWORD_ONLY,d) for x,d in zip(a.kwonlyargs,a.kw_defaults))
        return inspect.Signature(parameters)

    def invoke(self,name,args,kwargs,depth=0):
        self.step()
        if depth>4 or name not in self.functions:
            raise Unsupported
        node=self.functions[name]
        local_names={sub.id for sub in ast.walk(node) if isinstance(sub,ast.Name) and isinstance(sub.ctx,ast.Store)}
        if local_names.intersection(self.functions.keys()|{'min','max'}):
            raise Unsupported  # Python local-name resolution can shadow an unassigned callable.
        binding=self.signature(node).bind(*args,**kwargs)
        binding.apply_defaults()
        locals_=dict(self.constants,**binding.arguments)
        value=self.block(node.body,locals_,depth)
        return value if value is not None else Value(None)

    def expr(self,node,scope,depth, *, static=False):
        self.step()
        def get(child):
            return self.expr(child,scope,depth,static=static)
        if isinstance(node,ast.Constant):
            return Value(bounded(node.value))
        if isinstance(node,ast.Name):
            return scope[node.id]
        if isinstance(node,ast.Tuple):
            parts=[get(e) for e in node.elts]
            return combined(tuple(e.value for e in parts),*parts)
        if isinstance(node,ast.UnaryOp):
            a=get(node.operand)
            if isinstance(node.op,ast.Not):
                return combined(not a.value,a)
            if type(a.value) in (int,float) and isinstance(node.op,(ast.UAdd,ast.USub)):
                return combined(-a.value if isinstance(node.op,ast.USub) else a.value,a)
        if isinstance(node,ast.BinOp) and type(node.op) in MATH:
            a,b=get(node.left),get(node.right)
            if type(a.value) in (int,float) and type(b.value) in (int,float):
                return combined(MATH[type(node.op)](a.value,b.value),a,b)
        if isinstance(node,ast.Compare):
            left=get(node.left)
            used=[left]
            for op,right in zip(node.ops,node.comparators):
                right=get(right)
                used.append(right)
                if type(op) not in REL:
                    raise Unsupported
                if isinstance(op,(ast.Is,ast.IsNot)) and (
                        left.value is not None and right.value is not None and type(left.value) is not bool and type(right.value) is not bool):
                    raise Unsupported
                if not REL[type(op)](left.value,right.value):
                    return combined(False,*used)
                left=right
            return combined(True,*used)
        if isinstance(node,ast.BoolOp):
            v=get(node.values[0])
            for item in node.values[1:]:
                if bool(v.value)==isinstance(node.op,ast.Or):
                    break
                v=get(item)
            return v
        if isinstance(node,ast.IfExp):
            return get(node.body if get(node.test).value else node.orelse)
        if isinstance(node,ast.Call) and not static and isinstance(node.func,ast.Name):
            name=node.func.id
            if name in scope or any(k.arg is None for k in node.keywords):
                raise Unsupported
            args=[get(a) for a in node.args]
            kwargs={k.arg:get(k.value) for k in node.keywords}
            if name in self.functions:
                out=self.invoke(name,args,kwargs,depth+1)
                return Value(out.value,out.calls|{name})
            if name in ('min','max') and args and not kwargs and all(type(a.value) in (int,float) for a in args):
                values=[a.value for a in args]
                return combined((min if name=='min' else max)(values),*args)
        raise Unsupported

    def block(self,body,scope,depth):
        for stmt in body:
            self.step()
            if isinstance(stmt,ast.Return):
                return self.expr(stmt.value,scope,depth) if stmt.value else Value(None)
            if isinstance(stmt,ast.If):
                path=stmt.body if self.expr(stmt.test,scope,depth).value else stmt.orelse
                value=self.block(path,scope,depth)
                if value is not None:
                    return value
            elif isinstance(stmt,ast.Assign) and len(stmt.targets)==1 and isinstance(stmt.targets[0],ast.Name):
                scope[stmt.targets[0].id]=self.expr(stmt.value,scope,depth)
            elif isinstance(stmt,ast.AugAssign) and isinstance(stmt.target,ast.Name) and type(stmt.op) in MATH:
                name=stmt.target.id
                left,right=scope[name],self.expr(stmt.value,scope,depth)
                if not all(type(v.value) in (int,float) for v in (left,right)):
                    raise Unsupported
                scope[name]=combined(MATH[type(stmt.op)](left.value,right.value),left,right)
            elif isinstance(stmt,ast.Expr) and isinstance(stmt.value,ast.Constant) and isinstance(stmt.value.value,str):
                continue
            else:
                raise Unsupported
        return None


INCONCLUSIVE=(Unsupported,LookupError,AttributeError,TypeError,ValueError,ArithmeticError,
              RecursionError,SyntaxError)


def _none_guard(node):
    """An explicit identity test identifies a nullable input, including required ones."""
    if isinstance(node,ast.Compare) and len(node.ops)==1 and isinstance(node.ops[0],(ast.Is,ast.IsNot)):
        a,b=node.left,node.comparators[0]
        if isinstance(a,ast.Constant):
            a,b=b,a
        if isinstance(a,ast.Name) and isinstance(b,ast.Constant) and b.value is None:
            return a.id


def operation_changes(before,after):
    """Local, advisory deltas only. Never emit source, string data or a computed value.

    Follow corresponding slots in matching statements. A different statement
    count, ambiguous declaration or large rewrite is not a reliable alignment.
    """
    params={a.arg for a in before.args.posonlyargs+before.args.args+before.args.kwonlyargs}
    def tag(n):
        if isinstance(n,ast.Name):
            return n.id
        if isinstance(n,ast.Call) and isinstance(n.func,ast.Name) and n.func.id in vars(builtins):
            return 'call '+n.func.id
        if isinstance(n,ast.Constant):
            if n.value is None or type(n.value) is bool or (type(n.value) is int and abs(n.value)<=100):
                return repr(n.value)
        return type(n).__name__
    def walk(a,b,slot):
        if isinstance(a,ast.Compare) and isinstance(b,ast.Compare) and len(a.ops)==len(b.ops):
            symbols={ast.Lt:'<', ast.LtE:'<=', ast.Gt:'>', ast.GtE:'>=', ast.Eq:'==', ast.NotEq:'!=',
                     ast.Is:'is', ast.IsNot:'is not', ast.In:'in', ast.NotIn:'not in'}
            for i,(old,new) in enumerate(zip(a.ops,b.ops)):
                if type(old)!=type(new):
                    left,right=([a.left]+a.comparators)[i:i+2]
                    yield f'{tag(left)} {symbols[type(old)]} {tag(right)} (current operator: {symbols[type(new)]})'
        if type(a)!=type(b):
            if isinstance(a,(ast.operator,ast.boolop,ast.cmpop,ast.unaryop)):
                yield slot+' '+tag(a)+' -> '+tag(b)
            elif isinstance(a,ast.UnaryOp) and ast.dump(a.operand)==ast.dump(b):
                yield slot+' lost '+tag(a.op)
            elif isinstance(b,ast.UnaryOp) and ast.dump(b.operand)==ast.dump(a):
                yield slot+' added '+tag(b.op)
            elif isinstance(a,ast.IfExp):
                name=_none_guard(a.test)
                if name and name in params:
                    left,right=a.body,a.orelse
                    if isinstance(a.test.ops[0],ast.IsNot):
                        left,right=right,left
                    yield slot+' lost branch: '+name+' None -> '+tag(left)+', otherwise '+tag(right)
                else:
                    yield slot+' lost conditional'
            elif isinstance(a,ast.BinOp) and ast.dump(a.left)==ast.dump(b):
                yield slot+' lost '+tag(a.op)+' '+tag(a.right)
            elif isinstance(a,ast.Return) and isinstance(b,ast.Raise):
                yield 'Return -> Raise'
            return
        if isinstance(a,ast.Constant):
            if tag(a)!=tag(b):
                yield slot+' '+tag(a)+' -> '+tag(b)
            return
        if isinstance(a,ast.Call):
            if ast.dump(a.func)!=ast.dump(b.func):
                return
            if len(a.args)!=len(b.args):
                msg='positional count '+str(len(a.args))+' -> '+str(len(b.args))
                if len(a.args)==len(b.args)+1 and isinstance(a.args[-1],ast.Constant):
                    msg+=' (approved last: '+tag(a.args[-1])+')'
                yield msg
        if isinstance(a,ast.Return):
            before_calls={tag(n) for n in ast.walk(a) if isinstance(n,ast.Call)}
            lost=before_calls-{tag(n) for n in ast.walk(b) if isinstance(n,ast.Call)}
            if lost and 'Call' not in lost:
                yield 'missing from return: '+' / '.join(sorted(lost))
        for field,x in ast.iter_fields(a):
            if field=='ops' and isinstance(a,ast.Compare):
                continue
            y=getattr(b,field)
            if isinstance(x,ast.AST) and isinstance(y,ast.AST):
                yield from walk(x,y,field)
            elif isinstance(x,list) and len(x)==len(y):
                for i,(l,r) in enumerate(zip(x,y),1):
                    if isinstance(l,ast.AST) and isinstance(r,ast.AST):
                        yield from walk(l,r,field+' #'+str(i))
    def body(n):
        return n.body[1:] if ast.get_docstring(n,clean=False) is not None else n.body
    old,new=body(before),body(after)
    if len(old)!=len(new):
        return []
    changes=[]
    for a,b in zip(old,new):
        for text in walk(a,b,'statement'):
            changes.append('L'+str(b.lineno)+' '+text)
    return changes


def probes(signature,node):
    """Deterministic small integers and None/default partitions from approved code."""
    params=list(signature.parameters.values())
    if len(params)>6:
        return
    numbers=[0,1,2,-1,10]
    nullable=set()
    for n in ast.walk(node):
        if isinstance(n,ast.Compare):
            nullable.add(_none_guard(n))
        if isinstance(n,ast.Constant) and type(n.value) is int and 0<=n.value<=1000:
            for x in (n.value-1,n.value,n.value+1):
                if x not in numbers:
                    numbers.append(x)
    omitted=tuple(p.default if p.default is not p.empty else Value(1) for p in params)
    yield omitted
    for index,p in enumerate(params):
        if p.name in nullable and omitted[index].value is not None:
            yield omitted[:index]+(Value(None),)+omitted[index+1:]
    for index,p in enumerate(params):
        inputs=[None,*numbers[:12]] if p.default is not p.empty and p.default.value is None else numbers[:12]
        for value in inputs:
            if type(value)==type(omitted[index].value) and value==omitted[index].value:
                continue
            yield omitted[:index]+(Value(value),)+omitted[index+1:]


def outcome(module,name,params,values):
    try:
        args=[v for p,v in zip(params,values) if p.kind!=p.KEYWORD_ONLY]
        kwargs={p.name:v for p,v in zip(params,values) if p.kind==p.KEYWORD_ONLY}
        return module.invoke(name,args,kwargs)
    except INCONCLUSIVE:
        return None


def return_comparison(before,after,params):
    """Render both sides of one corresponding, bounded arithmetic expression."""
    left=deepcopy(before)
    right=deepcopy(after)
    approved=[n for n in ast.walk(left) if isinstance(n,ast.Return)]
    current=[n for n in ast.walk(right) if isinstance(n,ast.Return)]
    if len(approved)!=len(current):
        return None
    changes=[(a,b) for a,b in zip(approved,current) if ast.dump(a)!=ast.dump(b)]
    if len(changes)!=1:
        return None
    a,b=changes[0]
    names={p.name for p in params}

    def safe(expr):
        if isinstance(expr,ast.Name):
            return expr.id in names
        if isinstance(expr,ast.Constant):
            return type(expr.value) is int and abs(expr.value)<=100
        if isinstance(expr,ast.BinOp):
            return type(expr.op) in MATH and safe(expr.left) and safe(expr.right)
        if isinstance(expr,ast.UnaryOp):
            return isinstance(expr.op,(ast.USub,ast.UAdd)) and safe(expr.operand)
        if isinstance(expr,ast.Compare):
            return safe(expr.left) and all(safe(x) for x in expr.comparators)
        return False

    expected,observed=a.value,b.value
    if not all(expr is not None and len(list(ast.walk(expr)))<=23 and safe(expr)
               for expr in (expected,observed)):
        return None
    b.value=expected
    if ast.dump(left)==ast.dump(right):
        return dict(approved_line=a.lineno,current_line=b.lineno,approved=ast.unparse(expected),
                    current=ast.unparse(observed))



def findings(path,before,after,structural_issues,*,sampled_types=None,samples=None):
    """Return witnessed differences and optional call routes for a broken declaration."""
    try:
        ref=Module(before)
    except INCONCLUSIVE:
        return [],{}
    try:
        new=Module(after)
    except INCONCLUSIVE:
        # The approved revision can describe a missing declaration even when
        # this draft does not parse. Never infer an outcome for such a draft.
        new=None
    rows=[]
    routes={}
    covered={i.get('symbol'):i['code'] for i in structural_issues
             if i.get('path')==path and i['code'] in ('signature','stub','removed')}
    for name,node in ref.functions.items():
        if new is None and covered.get(name) not in ('stub','removed'):
            continue
        try:
            sig=ref.signature(node)
        except INCONCLUSIVE:
            continue
        params=tuple(sig.parameters.values())
        pending=[]
        kinds=set()
        matched=failed=0
        reported=False
        for index,values in enumerate(islice(probes(sig,node),40)):
            expected=outcome(ref,name,params,values)
            if expected is None:
                continue
            if name in covered:
                if covered[name] in ('stub','removed'):
                    pending.append((values,expected.calls))
                    kinds.add(type(expected.value).__name__)
                continue
            observed=outcome(new,name,params,values)
            if observed is None:
                continue
            if type(expected.value)==type(observed.value) and expected.value==observed.value:
                matched |= 1<<index
                continue
            failed |= 1<<index
            if reported:
                continue
            row=dict(code='behavior',path=path,symbol=name,line=new.functions[name].lineno,level='review',
                     approved_result_type=type(expected.value).__name__,current_result_type=type(observed.value).__name__)
            if expected.calls!=observed.calls:
                row.update(approved_return_calls=sorted(expected.calls),current_return_calls=sorted(observed.calls))
            elif samples is not None and expected.calls and ast.dump(node)==ast.dump(new.functions[name]):
                row['unchanged_caller_of']=sorted(expected.calls)
            optional=[p.name for p,v in zip(params,values) if p.default is not p.empty and p.default.value is None and v.value is not None]
            if optional:
                row['when_provided']=optional
            nulls=[p.name for p,v in zip(params,values) if v.value is None]
            if nulls:
                row['when_none']=nulls
            rows.append(row)
            reported=True
            if samples is None:
                break
        if samples is not None and (matched or failed):
            samples[path,name]=(matched,failed)
        if failed and reported:
            comparison=return_comparison(node,new.functions[name],params)
            if comparison is not None:
                row['return_comparison']=comparison
        if pending:
            if sampled_types is not None:
                sampled_types[path,name]=sorted(kinds)
            for index,p in enumerate(params):
                if p.default is p.empty or p.default.value is not None:
                    continue
                absent={used for values,used in pending if values[index].value is None}
                given={used for values,used in pending if values[index].value is not None}
                if len(absent)==len(given)==1 and absent!=given and all(0<len(used)<=3 for used in absent|given):
                    routes[name]=dict(parameter=p.name,when_none=sorted(next(iter(absent))),
                                      when_provided=sorted(next(iter(given))))
                    break
    return rows,routes
