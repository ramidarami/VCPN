"""Static receipts only. No source below is executed."""
import unittest
from vcpn.value_flow import trace_value


def locate(body, path, seen=None, end=None):
    text = 'CONST = 1\n\ndef sample(arg):\n' + body
    if seen is None:
        seen = list(range(2, len(body.splitlines())+2))
    return trace_value(text, 'sample', path,
                       dict(event='return_path', line=end or seen[-1], executed=seen, branch=None))


class ValueFlow(unittest.TestCase):
    def test_nested_literal_and_scalar_dependencies(self):
        body = """    base = arg[1]
    scale = arg[2]
    other = arg[0]
    first = base * scale
    pair = other, first
    result = {'other': other, 'pair': pair}
    return result
"""
        self.assertEqual(locate(body, ['pair',1]), [2,3,5,6,7])
        self.assertEqual(locate(body, ['pair']), [2,3,4,5,6,7])
        self.assertEqual(locate(body, ['pair',-2]), [4,6,7])
        self.assertEqual(locate(body, ['other']), [4,7])
        for path in (['pair',2], ['pair',True], ['wrong']):
            self.assertEqual(locate(body, path), [])

    def test_explicit_subscript_overrides_only_that_key(self):
        body = """    base = arg[0]
    out = {'label': base, 'number': base}
    current = arg[1]
    out['number'] = current
    out['other'] = arg
    alias = out
    return alias
"""
        self.assertEqual(locate(body, ['number']), [4,5,7])
        self.assertEqual(locate(body, ['label']), [2,3,7])
        self.assertEqual(locate(body, ['other']), [6,7])

    def test_alias_overwrite_and_rebinding(self):
        body = """    data = [arg, arg]
    alias = data
    value = arg[1]
    alias[-1] = value
    value = arg[0]
    return data
"""
        self.assertEqual(locate(body, [1]), [4,5])
        self.assertEqual(locate(body, [0]), [2])

    def test_only_executed_branch_and_exit(self):
        body = """    acc = arg[0]
    if arg[1]:
        acc += arg[2]
    else:
        acc = -1
    return {'x': acc}
"""
        self.assertEqual(locate(body, ['x'], [2,3,4,7]), [2,4])
        self.assertEqual(locate(body, ['x'], [2,3,6,7]), [6])
        self.assertEqual(locate(body, ['x'], [2,3,4,7], end=4), [])

    def test_unpack_opaque_call_and_multiline_output(self):
        body = """    x, y = split(arg)
    endpoint: int = x
    return {
        'left': endpoint,
        'right': y
    }
"""
        self.assertEqual(locate(body, ['left'], [2,3,4,5,6], end=4), [2,3])
        self.assertEqual(locate(body, ['right'], [2,3,4,5,6], end=4), [2])

    def test_direct_inputs_include_prior_version_at_each_call(self):
        body = """    start, scale = arg
    first = start * scale
    other = start + 1
    p = transform((first, start))
    p = transform(p, factor=scale)
    out = {}
    out['chosen'] = p
    out['unused'] = other
    return out
"""
        self.assertEqual(locate(body, ['chosen', 1]), [2,3,5,6,8])
        self.assertEqual(locate(body, ['unused']), [2,4,9])

    def test_mutable_escape_and_nested_projected_write(self):
        body = """    src = arg[0]
    out = {'part': [0, 1]}
    out['part'][0] = src
    return out
"""
        self.assertEqual(locate(body, ['part', 0]), [2,4])
        self.assertEqual(locate(body, ['part', 1]), [3])
        self.assertEqual(locate(body, ['part', 1, 'bad']), [])
        escaped = body.replace('    return out', '    x = change(out)\n    return out')
        self.assertEqual(locate(escaped, ['part', 0]), [])

    def test_abstain_on_unresolved_paths_or_ambiguous_order(self):
        for body in ("    return {'x': arg}",
                     "    result = {'x': 0, 'x': 1}\n    return result",
                     "    result = {}\n    result[arg] = 1\n    return result",
                     "    result = {}\n    result.update(arg)\n    return result",
                     "    result = arg\n    for n in arg:\n        result = n\n    return result",
                     "    result = arg; result = {}\n    return result",
                     "    result = arg\n    return result if arg else {}",
                     "    result = {'x': 1}\n    return result["):
            with self.subTest(body=body):
                self.assertEqual(locate(body, ['x']), [])

    def test_receipt_must_belong_to_a_single_symbol_and_valid_exit(self):
        body = "def f():\n    x = 2\n    return x\n"
        fact = dict(event='return_path', executed=[2,3], line=3, branch=None)
        self.assertEqual(trace_value(body, 'f', [], fact), [2])
        self.assertEqual(trace_value(body+body, 'f', [], fact), [])
        self.assertEqual(trace_value(body, 'other', [], fact), [])
        for change in (dict(line=2), dict(executed=[2]), dict(executed=[3,2]),
                       dict(event='exception'), dict(executed=[2,3,40])):
            self.assertEqual(trace_value(body, 'f', [], fact | change), [])
