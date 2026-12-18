"""Public project invariants. No answer data, test source or model invocation."""
import ast
import inspect
import json
import keyword
from pathlib import PurePosixPath

KINDS = {
    'mapping_keys': 'return a dict with exactly these public fields {fields}',
    'readonly': 'must not mutate its inputs',
    'idempotent': 'applying it twice gives the same result as once',
    'order_independent': 'reordering argument {arg} must preserve the result',
    'duplicate_insensitive': 'repeating the items of argument {arg} must preserve the result',
    'nondecreasing': 'increasing integer argument {arg} must not decrease the result',
    'state_sequence': 'on consecutive calls, field {field} must satisfy {relation} during follow-up steps',
}


def validate(node, source):
    if 'properties' not in node:
        return
    rules = node['properties']
    path = PurePosixPath(node['file'])
    names = path.with_suffix('').parts
    if (not isinstance(rules, list) or not rules or path.name == '__init__.py'
            or not all(n.isidentifier() and not keyword.iskeyword(n) for n in names)):
        raise ValueError('properties need a Python module and nonempty list')
    funcs = [n for n in ast.parse(source[node['file']]).body
             if isinstance(n, ast.FunctionDef) and n.name == node['symbol']]
    if len(funcs) != 1 or funcs[0].decorator_list:
        raise ValueError('properties require one undecorated synchronous module function')
    fn = funcs[0].args
    arity = len(fn.posonlyargs + fn.args)
    seen = set()
    for spec in rules:
        if not isinstance(spec, dict) or not isinstance(spec.get('kind'), str) or spec['kind'] not in KINDS:
            raise ValueError('unknown property')
        kind = spec['kind']
        indexed = kind not in ('readonly', 'idempotent', 'mapping_keys', 'state_sequence')
        required = {'kind','args'}
        if kind == 'state_sequence':
            required.update(('steps','field','relation'))
            if (not isinstance(spec.get('field'),str) or not spec['field'].isidentifier()
                    or spec.get('relation') not in ('stable','eventual_change','eventual_return')
                    or not isinstance(spec.get('steps'),list) or not spec['steps']):
                raise ValueError('state sequence needs a public field, relation and follow-up steps')
        if indexed:
            required.add('arg')
        if kind == 'mapping_keys':
            required.add('fields')
            fields = spec.get('fields')
            if (not isinstance(fields,list) or not fields or
                    not all(isinstance(f,str) and f.isidentifier() and not keyword.iskeyword(f) for f in fields)
                    or len(set(fields))!=len(fields)):
                raise ValueError('mapping_keys needs distinct public field names')
        if set(spec) != required:
            raise ValueError('unexpected or missing public contract parameters')
        args = spec['args']
        if (not isinstance(args, list) or not arity - len(fn.defaults) <= len(args)
                or (not fn.vararg and len(args) > arity) or None in fn.kw_defaults
                or (kind == 'idempotent' and len(args) != 1)):
            raise ValueError('property inputs must match the positional signature')
        encoded = json.dumps(spec, sort_keys=True, allow_nan=False)
        if encoded in seen or json.loads(encoded) != spec:
            raise ValueError('provide distinct JSON inputs for properties')
        seen.add(encoded)
        if kind == 'state_sequence':
            if (not args or not isinstance(args[0],dict) or spec['field'] not in args[0]
                    or any(not isinstance(step,list) or len(step)!=len(args)-1 for step in spec['steps'])):
                raise ValueError('provide the initial state followed by non-state arguments for each call')
        if indexed:
            i = spec['arg']
            if type(i) is not int or not 0 <= i < len(args):
                raise ValueError('invalid property argument index')
            if kind == 'nondecreasing':
                if type(args[i]) is not int:
                    raise ValueError('nondecreasing requires an integer')
            elif not isinstance(args[i], list) or not args[i]:
                raise ValueError('sequence relation requires a nonempty list')
            elif kind == 'order_independent' and args[i][1:] + args[i][:1] == args[i]:
                raise ValueError('reordering must exercise different inputs')


def guidance(node):
    return tuple(dict.fromkeys(KINDS[r['kind']].format(**r) for r in node.get('properties', ())))


def probes(nodes):
    for n in nodes:
        module = '.'.join(PurePosixPath(n['file']).with_suffix('').parts)
        for index, spec in enumerate(n.get('properties', ())):
            key = f"@property.{n['id']}.{index}.{spec['kind']}"
            yield key, module, n['symbol'], spec


def check_relation(function, spec):
    """Guest-only evaluation of the production target. Never reveal inputs in failures."""
    import copy
    import inspect
    import math
    import unittest
    from collections.abc import AsyncIterator, Iterator

    def invoke(*args):
        result = function(*args)
        if isinstance(result, (Iterator, AsyncIterator)) or inspect.isawaitable(result):
            raise unittest.SkipTest('lazy result cannot establish an eager property')
        return result

    def same(a, b):
        if type(a) is not type(b):
            return False
        if type(a) in (list, tuple):
            return len(a) == len(b) and all(same(x, y) for x, y in zip(a, b))
        if type(a) is dict:
            return all(type(k) is str for d in (a, b) for k in d) and a.keys() == b.keys() and all(
                same(a[k], b[k]) for k in a)
        return type(a) in (type(None), bool, int, str, float) and a == b

    kind = spec['kind']
    original = spec['args']
    first = copy.deepcopy(original)
    value = invoke(*first)
    if kind == 'mapping_keys':
        return type(value) is dict and value.keys()==set(spec['fields'])
    if kind == 'readonly':
        return same(first, original)
    if kind == 'state_sequence':
        # Compare snapshots, including for functions that reuse the same mapping.
        field = spec['field']
        if type(value) is not dict or field not in value:
            return False
        base = copy.deepcopy(value[field])
        initial = original[0][field]
        if not same(base,base) or not same(initial,initial):
            return False
        relation = spec['relation']
        changed = False
        for step in spec['steps']:
            value = invoke(value,*copy.deepcopy(step))
            if type(value) is not dict or field not in value or not same(value[field],value[field]):
                return False
            changed |= not same(base,value[field])
        if relation == 'stable':
            return not changed
        if relation == 'eventual_change':
            return changed
        if relation == 'eventual_return':
            return changed and not same(initial,base) and same(initial,value[field])
        raise ValueError('unknown state sequence relation')
    # Stateful functions may return a shared scratch object and overwrite it on the next call.
    value = copy.deepcopy(value)
    if kind == 'idempotent':
        return same(value, invoke(copy.deepcopy(value)))
    pos = spec['arg']
    seed = original[pos]
    if kind == 'order_independent':
        variants = [seed[1:] + seed[:1], seed[::-1]]
    elif kind == 'duplicate_insensitive':
        variants = [seed + copy.deepcopy(seed)]
    elif kind == 'nondecreasing':
        variants = [seed + 1]
    else:
        raise ValueError('unrecognized property')
    for variant in variants:
        args = copy.deepcopy(original)
        args[pos] = copy.deepcopy(variant)
        result = invoke(*args)
        if kind == 'nondecreasing':
            if not all(type(n) is int or (type(n) is float and math.isfinite(n)) for n in (value, result)):
                return False
            if result < value:
                return False
        elif not same(value, result):
            return False
    return True


def _add_probes(specs, combined, seen):
    import importlib
    import unittest
    from pathlib import Path

    class Relation(unittest.TestCase):
        def __init__(self, label, module, symbol, spec):
            super().__init__()
            self.label, self.module, self.symbol, self.spec = label, module, symbol, spec

        def id(self):
            return self.label

        def runTest(self):
            module = importlib.import_module(self.module)
            if Path(module.__file__).resolve() != Path(*self.module.split('.')).with_suffix('.py').resolve():
                raise ImportError('contract module did not resolve to project')
            try:
                satisfied = check_relation(getattr(module, self.symbol), self.spec)
            except unittest.SkipTest:
                raise
            except Exception:
                raise RuntimeError('property execution raised') from None
            if not satisfied:
                self.fail('public project invariant violated')

    for spec in specs:
        if spec[0] in seen:
            raise ValueError('duplicate contract identifier')
        seen.add(spec[0])
        combined.addTest(Relation(*spec))


def instrument(script, specs):
    if not specs:
        return script
    marker = 'n=combined.countTestCases()'
    if script.count(marker) != 1:
        raise ValueError('missing guest verification entry point')
    data = repr(json.dumps(specs, ensure_ascii=True, allow_nan=False))
    injection = (inspect.getsource(check_relation) + '\n' + inspect.getsource(_add_probes)
                 + '\n_add_probes(json.loads(' + data + '), combined, seen)\n')
    return script.replace(marker, injection + marker, 1)
