"""Translate eligible straight-line integer functions to data, never execute drafts on the host."""
import ast
import copy
from . import core
from .shadow import POLICY, _levels, _sites
from .path_edits import OPERATORS, TOKENS
from .verified_repair import _replace


def _projection(source, node):
    text = source[node['file']].decode()
    # find_symbol starts at the def line and therefore omits decorators.
    module = ast.parse(text)
    definitions = [n for n in module.body if isinstance(n, ast.FunctionDef)
                   and n.name == node['symbol']]
    if len(definitions) != 1 or definitions[0].decorator_list:
        return None
    _, body, _ = core.find_symbol(text, node['symbol'])
    function, = ast.parse(body).body
    if not isinstance(function, ast.FunctionDef) or function.decorator_list:
        return None
    args = function.args
    if args.kwarg or args.vararg or getattr(function,'type_params',()):
        return None
    params = args.posonlyargs + args.args + args.kwonlyargs
    names = tuple(a.arg for a in params)
    integer = all(isinstance(a.annotation, ast.Name) and a.annotation.id == 'int' for a in params)
    statements = function.body[int(ast.get_docstring(function, clean=False) is not None):]
    if not statements or not isinstance(statements[-1], ast.Return):
        return None
    # Single-use temporaries can be followed backwards from the return value.
    assigned = {}
    for stmt in statements[:-1]:
        if not isinstance(stmt, ast.Assign) or len(stmt.targets) != 1 or not isinstance(stmt.targets[0], ast.Name):
            return None
        name = stmt.targets[0].id
        if name in names or name in assigned:
            return None
        assigned[name] = stmt
    if len(list(ast.walk(function))) > 512:
        return None
    seen = set()
    origins = {}
    def lower(expr, path):
        if isinstance(expr, ast.Name) and expr.id in assigned:
            definition = assigned[expr.id]
            if expr.id in seen or definition.lineno >= expr.lineno:
                raise ValueError
            seen.add(expr.id)
            return lower(definition.value, path)
        origins[path] = expr
        if isinstance(expr, ast.Name) and expr.id in names:
            return expr.id
        if isinstance(expr, ast.Constant) and type(expr.value) is int and expr.value.bit_length() <= POLICY['max_integer_bits']:
            return expr.value
        if (isinstance(expr, ast.UnaryOp) and isinstance(expr.op, ast.USub)
                and isinstance(expr.operand, ast.Constant) and type(expr.operand.value) is int
                and expr.operand.value.bit_length() <= POLICY['max_integer_bits']):
            return -expr.operand.value
        if isinstance(expr, ast.IfExp):
            op, children = 'if', [expr.test, expr.body, expr.orelse]
        elif isinstance(expr, ast.Compare) and len(expr.ops)==1:
            op, children = TOKENS[type(expr.ops[0])], [expr.left, expr.comparators[0]]
        elif isinstance(expr, ast.BinOp):
            op, children = TOKENS[type(expr.op)], [expr.left, expr.right]
        elif isinstance(expr, ast.BoolOp) and len(expr.values)==2:
            op, children = TOKENS[type(expr.op)], expr.values
        elif (isinstance(expr, ast.Call) and isinstance(expr.func, ast.Name)
              and expr.func.id in ('min','max') and len(expr.args)==2 and not expr.keywords):
            if set(names + tuple(assigned)) & {'min','max'}:
                raise ValueError
            op, children = expr.func.id, expr.args
        else:
            raise ValueError
        return (op, *(lower(child, (*path,i)) for i,child in enumerate(children,1)))
    tree = lower(statements[-1].value, ())
    if seen != set(assigned) or not names:
        return None
    if any(isinstance(expr, ast.Call) for expr in origins.values()):
        import symtable
        table = symtable.symtable(text, node['file'], 'exec')
        for name in ('min','max'):
            if name in table.get_identifiers():
                symbol = table.lookup(name)
                if symbol.is_assigned() or symbol.is_imported() or symbol.is_namespace():
                    return None
        if any(isinstance(x, ast.alias) and x.name=='*' for x in ast.walk(module)):
            return None
    return (tree, names, integer), body, statements, origins


def project(source, node):
    try:
        parsed = _projection(source, node)
        return parsed[0] if parsed else None
    except (KeyError, SyntaxError, ValueError, TypeError, RecursionError, core.PatchError):
        return None


def valid_screen(item):
    if not isinstance(item, dict) or set(item) != {'event','reason','work','selected'}:
        return False
    indices = item['selected']
    return (item['event']=='shadow' and item['reason'] in ('no_control','probe','mismatch','ambiguous',
            'unsupported','no_explanation','boundary','search_capacity')
            and type(item['work']) is int and 0 <= item['work'] <= POLICY['max_variants']
            and isinstance(indices, list) and len(indices) <= POLICY['width']
            and bool(indices)==(item['reason']=='probe')
            and all(type(i) is int and 1 <= i <= item['work'] for i in indices)
            and indices == sorted(set(indices)))


def _edited(body, statements, origins, group):
    targets = {origins[path]:op for path, op in group}
    # Work on original statements. Do not inline producers into the code being promoted.
    class Change(ast.NodeTransformer):
        def visit(self, item):
            op = targets.get(item)
            clone = copy.copy(item)
            if op is not None:
                if isinstance(item, ast.Call):
                    clone.func = ast.Name(id=op, ctx=ast.Load())
                elif isinstance(item, ast.Name):
                    clone.id = op
                elif isinstance(item, ast.Compare):
                    clone.ops = [OPERATORS[op]()]
                else:
                    clone.op = OPERATORS[op]()
            for field, value in ast.iter_fields(clone):
                if isinstance(value, list):
                    setattr(clone, field, list(value))
            return self.generic_visit(clone)
    replacements = []
    for stmt in statements:
        expr = stmt.value
        if any(item in targets for item in ast.walk(expr)):
            replacements.append((expr, '(' + ast.unparse(Change().visit(expr)) + ')'))
    return _replace(body, replacements)


def screened_edits(source, node, receipt):
    if not valid_screen(receipt) or not receipt['selected']:
        return []
    try:
        spec, body, statements, origins = _projection(source, node)
        tree, names, _ = spec
        counter, result = 0, []
        for groups in _levels(_sites(tree, names)):
            if groups is None:
                break
            for group in groups:
                counter += 1
                if counter not in receipt['selected']:
                    continue
                fixed = _edited(body, statements, origins, group)
                if not fixed:
                    return []
                # Verify exact round-trip, including precedence and nested edits.
                from .shadow import _variant
                head, _, tail = core.find_symbol(source[node['file']].decode(), node['symbol'])
                snapshot = {node['file']:(head+fixed+tail).encode()}
                if project(snapshot, node) != (_variant(tree,dict(group),set()),names,spec[2]):
                    return []
                loc = origins[group[0][0]]
                result.append(('shadow_edit',loc.lineno,loc.col_offset,fixed))
                if len(result) == len(receipt['selected']):
                    return result
    except (IndexError, SyntaxError, KeyError, TypeError, ValueError, RecursionError, core.PatchError):
        return []
    return []
