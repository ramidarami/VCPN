"""Offline structural indexing for JavaScript and TypeScript via a bundled parser."""
from __future__ import annotations

import json
import os
from pathlib import Path
import shutil
import subprocess


EXTENSIONS = frozenset({'.js', '.jsx', '.mjs', '.cjs', '.ts', '.tsx', '.mts', '.cts'})
HELPER = Path(__file__).resolve().with_name('js_support') / 'structural.cjs'


class ParserUnavailable(ValueError):
    """No reliable parse result was obtained."""


def is_js_file(name):
    return Path(name).suffix.lower() in EXTENSIONS


def _node():
    name = 'node.exe' if os.name == 'nt' else 'node'
    # Use explicit absolute PATH entries only. Windows can otherwise probe cwd.
    for directory in os.get_exec_path():
        path = Path(directory.strip('"'))
        if not path.is_absolute() or path.resolve() == Path.cwd().resolve():
            continue
        executable = shutil.which(str(path / name))
        if executable:
            return executable
    raise ParserUnavailable('JavaScript and TypeScript checks require a trusted Node.js on PATH.')


def index_many(files):
    if not files:
        return {}
    inputs = []
    for path, (content, allowed, calls) in files.items():
        try:
            source = content.decode('utf-8-sig') if isinstance(content, bytes) else content
        except UnicodeError:
            source = None
        if source is not None:
            inputs.append(dict(path=path, text=source, allowed=sorted(allowed), needCalls=sorted(calls)))
    data = {}
    if inputs:
        try:
            result = subprocess.run(
                [_node(), str(HELPER)], input=json.dumps(inputs).encode('utf-8'),
                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, cwd=HELPER.parent,
                env={key: value for key, value in os.environ.items()
                     if key.upper() not in {'NODE_OPTIONS', 'NODE_PATH'}},
                timeout=15, check=True,
            )
            outputs = json.loads(result.stdout)
            if not isinstance(outputs, list) or len(outputs) != len(inputs):
                raise ValueError('Invalid parser response.')
            data.update((item['path'], parsed) for item, parsed in zip(inputs, outputs))
        except ParserUnavailable:
            raise
        except (OSError, subprocess.SubprocessError, ValueError) as exc:
            raise ParserUnavailable('JavaScript and TypeScript checks could not complete.') from exc
    return {path: data.get(path, {'syntax': 1}) for path in files}


def declarations(path, parsed, declaration):
    if 'syntax' in parsed:
        raise SyntaxError('Invalid JavaScript or TypeScript syntax.', (path, parsed['syntax'], 1, ''))
    symbols = {
        name: [declaration(tuple(row['signature']), row['stub'], row['line'], frozenset(row['calls']),
                           tuple(row['forwarding']), tuple(row['boundaries']), tuple(row.get('span', ())),
                           advisory_calls=tuple(row.get('advisoryCalls', ())))
               for row in entries]
        for name, entries in parsed['symbols'].items()
    }
    return symbols, frozenset(parsed['imports']), parsed['rest']


def format_declaration(name, signature):
    return signature[2]


def _matched_calls(before, after):
    if not before or not after:
        return
    old_sites = {item['name']: item for item in before[1]}
    retained = set(before[0]).intersection(after[0])
    for site in after[1]:
        name = site['name']
        prior = old_sites.get(name)
        if not prior or prior['target'] != site['target']:
            continue
        old, new = prior['args'], site['args']
        if None in old or len(set(old)) != len(old):
            continue
        yield name, site['line'], old, new, retained


def forwarding_losses(before, after):
    """Only report a unique deletion of one or more still available parameters."""
    for name, line, old, new, retained in _matched_calls(before, after):
        if None in new or len(old) <= len(new):
            continue
        removed = set(old) - set(new)
        if not removed.issubset(retained):
            continue
        if [arg for arg in old if arg not in removed] != new:
            continue
        yield dict(line=line, approved_call=f"{name}({', '.join(old)})",
                   current_call=f"{name}({', '.join(new)})")


def review_changes(before, after):
    """Advisory only. A constant or an inclusive boundary can be intentional."""
    noted = set()
    for previous,current in ((before.forwarding,after.forwarding),(before.advisory_calls,after.advisory_calls)):
        for name, line, old, new, retained in _matched_calls(previous,current):
            if (name,line) in noted or len(old) != len(new) or None not in new:
                continue
            if not all(a.split('.')[0] in retained if b is None else a == b for a, b in zip(old, new)):
                continue
            noted.add((name,line))
            masked = ', '.join(arg if arg is not None else '[literal]' for arg in new)
            yield dict(code='argument_review', line=line, approved_call=f"{name}({', '.join(old)})",
                       current_call=f'{name}({masked})')
    previous = {(a, b): op for a, b, op, _ in before.boundaries}
    for a, b, op, line in after.boundaries:
        old = previous.get((a, b))
        if old and old != op and old[0] == op[0]:
            yield dict(code='boundary_review', line=line, approved=f'{a} {old} {b}', current=f'{a} {op} {b}')


def _member_changes(before, after):
    old_names = {row[0] for row in before}
    preserved = [row for row in after if row[0] in old_names] == before
    return preserved, [row for row in after if row[0] not in old_names]


def _optional_extension(before, after):
    if before == after:
        return True, []
    if before is None or after is None or before[0] != after[0]:
        return False, []
    bindings_preserved, new_bindings = _member_changes(before[1], after[1])
    old_types, new_types = before[2], after[2]
    if old_types is None:
        safe = [row[0] for row in new_bindings if row[2] == 'default']
        return bindings_preserved and len(safe) == len(new_bindings), safe
    types_preserved, added_types = _member_changes(old_types, new_types)
    optional = {row[0] for row in new_types if row[2]}
    unsafe = {row[0] for row in new_bindings if row[0] not in optional or not row[2]}
    safe = ({row[0] for row in new_bindings} | {row[0] for row in added_types if row[2]}) - unsafe
    compatible = bindings_preserved and types_preserved and not unsafe and all(row[2] for row in added_types)
    return compatible, sorted(safe)


def contract_change(before, after):
    """Return whether the callable changed incompatibly, and proven additive option keys."""
    if before[:2] == after[:2]:
        return False, []
    if before[0] != after[0] or not before[3] or not after[3]:
        return True, []
    old_envelope, old_options = before[3]
    new_envelope, new_options = after[3]
    if old_envelope != new_envelope:
        return True, []
    if before[0]=='TypeDef':
        preserved, added = _member_changes(old_options, new_options)
        return not (preserved and added and all(row[2] for row in added)), []
    trailing = new_options[len(old_options):]
    if (len(new_options)<len(old_options) or any(not row[1] for row in trailing)
            or trailing and any(row[3] for row in old_options)):
        return True, []
    changes = [(True, []) if old[0]==new[0] else _optional_extension(old[2], new[2])
               for old, new in zip(old_options, new_options)]
    keys = sorted({name for _, names in changes for name in names})
    compatible = all(intact for intact, _ in changes) and bool(keys or trailing)
    return not compatible, keys


def symbol_names_many(files):
    try:
        results = index_many({name: (blob, (), ()) for name, blob in files.items()})
    except ParserUnavailable:
        return set()
    names = {name.casefold() for item in results.values() for name in item.get('symbols', {})}
    return names | {name.rsplit('.', 1)[-1] for name in names}
