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
        name: [declaration(tuple(row['signature']), row['stub'], row['line'], frozenset(row['calls']))
               for row in entries]
        for name, entries in parsed['symbols'].items()
    }
    return symbols, frozenset(parsed['imports']), parsed['rest']


def format_declaration(name, signature):
    return signature[2]


def symbol_names_many(files):
    try:
        results = index_many({name: (blob, (), ()) for name, blob in files.items()})
    except ParserUnavailable:
        return set()
    names = {name.casefold() for item in results.values() for name in item.get('symbols', {})}
    return names | {name.rsplit('.', 1)[-1] for name in names}
