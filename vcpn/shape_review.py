"""Conservative advisory signals for ordering operations on incompatible literal shapes.

These are source-order observations, not runtime type proofs. Never promote,
reject or direct a patch based solely on a mark.
"""
import ast


def shape(expr, env):
    if isinstance(expr, ast.Constant):
        return (type(expr.value).__name__, None)
    if isinstance(expr, ast.Name):
        return env.get(expr.id)
    if isinstance(expr, (ast.List, ast.Tuple)):
        elements = {shape(e, env) for e in expr.elts}
        return (type(expr).__name__.lower(), elements.pop() if len(elements)==1 else None)
    if isinstance(expr, ast.BinOp) and isinstance(expr.op, ast.Mult):
        for part in (expr.left, expr.right):
            value = shape(part, env)
            if value and value[0] in ('list','tuple','str','bytes'):
                return value
    if isinstance(expr, ast.Subscript) and not isinstance(expr.slice, ast.Slice):
        parent = shape(expr.value, env)
        return parent and parent[1]
    return None


def inspect_order(nodes, offset, env):
    families = {'int':'number', 'float':'number', 'bool':'number',
                'str':'str', 'bytes':'bytes', 'list':'list', 'tuple':'tuple'}
    for node in nodes:
        if isinstance(node, (ast.Assign, ast.AnnAssign, ast.AugAssign)):
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            for dest in targets:
                if isinstance(dest, ast.Name):
                    env[dest.id] = None if isinstance(node,ast.AugAssign) else shape(node.value,env)
                elif isinstance(dest,ast.Subscript) and isinstance(dest.value,ast.Name):
                    key=dest.value.id
                    prior=env.get(key)
                    if prior and prior[1]!=shape(node.value,env):
                        env.pop(key,None)
        if isinstance(node, ast.Compare):
            left = node.left
            for op, right in zip(node.ops,node.comparators):
                a, b = shape(left,env), shape(right,env)
                if (isinstance(op,(ast.Gt,ast.GtE,ast.Lt,ast.LtE)) and a and b
                        and a[0] in families and b[0] in families and families[a[0]]!=families[b[0]]):
                    yield dict(line=node.lineno+offset,kind='suspect_ordering',name=a[0]+' / '+b[0])
                left=right
