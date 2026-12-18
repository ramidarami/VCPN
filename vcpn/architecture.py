"""Optional plan constraints on Python syntax. No resolution or execution."""
import ast
import keyword
import unicodedata


_LABELS = {
    'forbid_imports': 'File forbids absolute import prefixes',
    'requires_calls': 'Target body requires direct calls',
    'forbid_calls': 'Target body forbids direct calls',
}
_FUNCTIONS = (ast.FunctionDef, ast.AsyncFunctionDef)


def _valid_name(name):
    # AST identifiers are normalized. A different spelling could never match.
    return (isinstance(name, str) and unicodedata.is_normalized('NFKC', name)
            and all(part.isidentifier() and not keyword.iskeyword(part) for part in name.split('.')))


def _rules(node):
    if 'architecture' not in node:
        return {}
    rules = node['architecture']
    if not isinstance(rules, dict) or rules.keys() - _LABELS.keys():
        raise ValueError('invalid architecture object or unknown rule')
    for key, names in rules.items():
        if (not isinstance(names, list) or not all(map(_valid_name, names))
                or len(set(names)) != len(names)):
            raise ValueError(f'architecture.{key} requires a list of distinct dotted names')
    if not any(rules.values()):
        raise ValueError('architecture requires at least one rule')
    if set(rules.get('requires_calls', ())).intersection(rules.get('forbid_calls', ())):
        raise ValueError('architecture cannot require and forbid the same call')
    return rules


def _target(node, source):
    path, symbol = node.get('file'), node.get('symbol')
    if (not isinstance(path, str) or not path.lower().endswith('.py')
            or not isinstance(source.get(path), bytes)):
        raise ValueError('architecture needs a Python source file')
    try:
        tree = ast.parse(source[path].decode('utf-8'))
    except (SyntaxError, ValueError, RecursionError):
        raise ValueError('architecture needs parseable UTF-8 Python source') from None
    matches = [n for n in ast.walk(tree) if isinstance(n, _FUNCTIONS) and n.name == symbol]
    if len(matches) != 1 or matches[0] not in tree.body:
        raise ValueError('architecture needs a unique module-level function')
    return tree, matches[0]


def validate(node, source: dict[str, bytes]) -> None:
    """Validate the declaration and target. The starting code may still violate a rule."""
    if _rules(node):
        _target(node, source)


def _imports(tree):
    for stmt in ast.walk(tree):
        if isinstance(stmt, ast.Import):
            yield from (item.name for item in stmt.names)
        elif isinstance(stmt, ast.ImportFrom) and not stmt.level:
            # Include the imported name before any alias. No module lookup.
            yield from (f'{stmt.module}.{item.name}' for item in stmt.names)


def _calls(target):
    todo = list(target.body)
    while todo:
        expr = todo.pop()
        if isinstance(expr, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Lambda)):
            continue
        if isinstance(expr, ast.Call):
            root, attrs = expr.func, []
            while isinstance(root, ast.Attribute):
                attrs.append(root.attr)
                root = root.value
            if isinstance(root, ast.Name):
                yield '.'.join([root.id, *reversed(attrs)])
        todo.extend(ast.iter_child_nodes(expr))


def findings(node, source: dict[str, bytes]) -> tuple[str, ...]:
    """Report each violated declaration once, without echoing draft content."""
    rules = _rules(node)
    if not rules:
        return ()
    tree, target = _target(node, source)
    imports = set(_imports(tree))
    calls = set(_calls(target))
    issues = []
    for prefix in rules.get('forbid_imports', ()):
        if any(path == prefix or path.startswith(prefix + '.') for path in imports):
            issues.append(f'Forbidden import prefix: {prefix}')
    for name in rules.get('requires_calls', ()):
        if name not in calls:
            issues.append(f'Missing direct call: {name}')
    for name in rules.get('forbid_calls', ()):
        if name in calls:
            issues.append(f'Forbidden direct call: {name}')
    return tuple(issues)


def guidance(node) -> str:
    rules = _rules(node)
    return ' '.join(f"{label} {', '.join(rules[key])}."
                    for key, label in _LABELS.items() if rules.get(key))
