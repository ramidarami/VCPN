"""Small integer counterfactuals. Only policy and opaque survivor indices cross the verifier."""
from itertools import combinations


POLICY = {
  "version": 1,
  "operations": {
    "<": [
      "<=",
      ">"
    ],
    "<=": [
      "<",
      ">="
    ],
    ">": [
      ">=",
      "<"
    ],
    ">=": [
      ">",
      "<="
    ],
    "==": [
      "!="
    ],
    "!=": [
      "=="
    ],
    "+": [
      "-"
    ],
    "-": [
      "+"
    ],
    "*": [
      "//"
    ],
    "//": [
      "*",
      "%"
    ],
    "%": [
      "//"
    ],
    "and": [
      "or"
    ],
    "or": [
      "and"
    ],
    "min": [
      "max"
    ],
    "max": [
      "min"
    ]
  },
  "max_variants": 256,
  "max_examples": 64,
  "max_integer_bits": 256,
  "max_edits": 2,
  "require_boundary": True,
  "require_control": False,
  "width": 2
}


def _value(tree, env, uncovered):
    if type(tree) is int:
        return tree
    if isinstance(tree, str):
        return env[tree]
    op = tree[0]
    x = _value(tree[1], env, uncovered)
    if op == 'if':
        return _value(tree[2] if x else tree[3], env, uncovered)
    if op == 'and':
        return x and _value(tree[2], env, uncovered)
    if op == 'or':
        return x or _value(tree[2], env, uncovered)
    y = _value(tree[2], env, uncovered)
    if x == y:
        uncovered.discard(id(tree))
    if op == 'min':
        return min(x, y)
    if op == 'max':
        return max(x, y)
    if op == '<':
        return x < y
    if op == '<=':
        return x <= y
    if op == '>':
        return x > y
    if op == '>=':
        return x >= y
    # Python equality inside the expression. The returned value is checked
    # separately and must also retain the original type on passing examples.
    if op == '==':
        return x == y
    if op == '!=':
        return x != y
    if op == '+':
        result = x + y
    elif op == '-':
        result = x - y
    elif op == '*':
        result = x * y
    elif op == '//':
        result = x // y
    elif op == '%':
        result = x % y
    else:
        raise ValueError('unsupported operator')
    if result.bit_length() > POLICY['max_integer_bits']:
        raise OverflowError
    return result


def _sites(tree, names):
    reads = []
    def collect(node):
        if isinstance(node, str):
            reads.append(node)
        elif isinstance(node, tuple):
            for child in node[1:]:
                collect(child)
    collect(tree)
    missing = [name for name in names if name not in reads]
    def choices(node, path):
        if isinstance(node, tuple):
            for op in POLICY['operations'].get(node[0], ()):
                yield path, op
            for i, child in enumerate(node[1:], 1):
                yield from choices(child, (*path, i))
        elif isinstance(node, str) and len(missing) == 1 and reads.count(node) > 1:
            yield path, missing[0]
    return list(choices(tree, ()))


def _variant(tree, edits, uncovered, path=(), watch=False):
    if not isinstance(tree, tuple):
        return edits.get(path, tree)
    op = edits.get(path, tree[0])
    watch = watch or path in edits and op in ('and', 'or')
    children = tuple(_variant(child, edits, uncovered, (*path,i), watch)
                     for i,child in enumerate(tree[1:], 1))
    changed = (op, *children)
    if watch and op in ('<','<=','>','>='):
        uncovered.add(id(changed))
    return changed


def _form(tree, names):
    """Equality of affine sums over the declared integer domain, never float reassociation."""
    terms = dict.fromkeys(names, 0)
    constant = 0
    def visit(node, sign):
        nonlocal constant
        if isinstance(node, str):
            terms[node] += sign
        elif type(node) is int:
            constant += node * sign
        elif node[0] in ('+', '-'):
            return visit(node[1], sign) and visit(node[2], sign if node[0] == '+' else -sign)
        else:
            return False
        return True
    return ('affine', constant, *terms.values()) if visit(tree, 1) else ('syntax', tree)


def _levels(sites):
    used = 0
    for depth in range(1, POLICY['max_edits'] + 1):
        groups = []
        for group in combinations(sites, depth):
            if len(dict(group)) != depth:
                continue
            used += 1
            if used > POLICY['max_variants']:
                yield None
                return
            groups.append(group)
        yield groups


def select_shadow(spec, examples):
    """Only use actual behavior and the pass bit of each public check. No expected values."""
    tree, names, merge_affine = spec
    work = 0
    def answer(reason, selected=()):
        return dict(event='shadow', reason=reason, work=work, selected=list(selected))
    if not examples or len(examples) > POLICY['max_examples'] or all(r[2] for r in examples):
        return answer('unsupported')
    if POLICY['require_control'] and not any(r[2] for r in examples):
        return answer('no_control')
    controls = sorted(examples, key=lambda row: not row[2])
    for env, observed, passed in controls:
        original = _value(tree, env, set())
        if type(original) is not type(observed) or original != observed:
            return answer('mismatch')
    for groups in _levels(_sites(tree, names)):
        if groups is None:
            return answer('search_capacity')
        survivors = {}
        for group in groups:
            uncovered = set()
            edited = _variant(tree, dict(group), uncovered)
            work += 1
            for env, observed, passed in controls:
                try:
                    changed = _value(edited, env, uncovered)
                except ArithmeticError:
                    break
                if (type(changed) is type(observed) and changed == observed) != passed:
                    break
            else:
                fingerprint = _form(edited, names) if merge_affine else edited
                survivors.setdefault(fingerprint, (work, bool(uncovered)))
                if len(survivors) > POLICY['width']:
                    return answer('ambiguous')
        if survivors:
            if POLICY['require_boundary'] and any(unseen for _,unseen in survivors.values()):
                return answer('boundary')
            return answer('probe', [idx for idx,_ in survivors.values()])
    return answer('no_explanation')


class Shadow:
    """Transient guest data. Multiple invocations per check make attribution unsafe."""
    def __init__(self, spec):
        self.spec = spec
        self.pending = None
        self.rows = []
        self.invalid = False

    def start(self, frame):
        if self.spec is None or self.invalid:
            return None
        if self.pending is not None:
            self.invalid = True
            return None
        env = {name:frame.f_locals.get(name) for name in self.spec[1]}
        if any(type(v) is not int or v.bit_length() > POLICY['max_integer_bits'] for v in env.values()):
            self.invalid = True
            return None
        self.pending = (env,)
        return env

    def finish(self, env, value, normal):
        if env is None:
            return
        if not normal or type(value) not in (bool, int):
            self.invalid = True
            return
        self.pending = (env, value)

    def check(self, failure):
        if self.pending is None:
            return
        if len(self.pending) != 2 or len(self.rows) >= POLICY['max_examples']:
            self.invalid = True
        elif not self.invalid:
            self.rows.append((*self.pending, not bool(failure)))
        self.pending = None

    def reset(self):
        if self.pending is not None:
            self.invalid = True
        self.pending = None

    def receipt(self):
        if self.spec is None or self.invalid or self.pending is not None:
            return None
        try:
            if any(not r[2] for r in self.rows):
                return select_shadow(self.spec, self.rows)
        except (ArithmeticError, KeyError, TypeError, ValueError, RecursionError):
            pass
        return None
