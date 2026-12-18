"""Find repeated Python drafts. Only the verifier can produce check evidence.

A structural match is diagnostic. Declining a retry also requires identical
locations and non-comment source under the same project and run binding.
"""
import ast
import io
import re
import sys
import tokenize

from . import core
from .body import split_function


# A project can observe even ordinary comments. Abstain on visible readers
# in the target, dependencies or tests. This is a conservative retry policy,
# not an equivalence proof for arbitrary dynamic Python.
_READERS = re.compile(
    rb'\b(?:inspect|linecache|traceback|trace|tokenize|ast|dis|pkgutil|sys|os|'
    rb'open|pathlib|Path|read_text|read_bytes|readlines|getsource|get_source|getfile|'
    rb'findsource|getsourcelines|getsourcefile|getcomments|find_spec|SourceFileLoader|get_data|'
    rb'eval|exec|compile|globals|locals|vars|co_filename|_getframe|'
    rb'__(?:file|loader|spec|import|cached|code|builtins|dict|globals|getattribute|traceback)__)\b')
# Dynamic dispatch alone in an unchanged caller does not read source.
# In the proposed code abstain on dynamic access even without a visible reader.
_DYNAMIC = re.compile(r'\b(?:getattr|importlib)\b')
_PLAIN = re.compile(r'# +[^\W_]+(?:[,:]? +[^\W_]+)*[.!?]?[ \t]*')
_DIRECTIVE = re.compile(
    r'\b(?:type|coding|encoding|pragma|noqa|nosec|nosemgrep|noinspection|pylint|'
    r'pyright|mypy|ruff|isort|fmt|yapf|black|flake8|doctest|coverage|cover|'
    r'ignore|skip|region|endregion|directive|generated)\b', re.I)
_INVALID = (KeyError, TypeError, ValueError, SyntaxError, RecursionError, OverflowError,
            tokenize.TokenError, core.PatchError)


def _analyze(candidate, node, binding):
    """Keep every byte outside the target and its exact declaration in the key."""
    if not isinstance(binding, dict) or not binding or not isinstance(node, dict):
        return None
    if 'node' in binding and binding['node'] != node.get('id'):
        return None
    path = node['file']
    if not isinstance(path, str) or not path.lower().endswith('.py') or not isinstance(candidate[path], bytes):
        return None
    text = candidate[path].decode('utf-8')
    # Python and str.splitlines disagree on these separators.
    if re.search(r'[\v\f\x1c-\x1e\x85\u2028\u2029]|\r(?!\n)', text):
        return None
    tree = ast.parse(text)
    fn, = (f for f in ast.walk(tree) if isinstance(f, (ast.FunctionDef, ast.AsyncFunctionDef))
           and f.name == node['symbol'])
    lines = text.splitlines(keepends=True)
    block = ''.join(lines[fn.lineno-1:fn.end_lineno])
    declaration, _ = split_function(block)
    other = {k: v for k, v in candidate.items() if k != path}
    shape = core.digest(core.canon([
        sys.version_info[:2], binding, node, core.revision(other),
        core.digest(''.join(lines[:fn.lineno-1])), core.digest(''.join(lines[fn.end_lineno:])),
        core.digest(declaration), core.digest(ast.dump(fn))]))
    return shape, fn, block


def signature(candidate, node, binding):
    """A location-independent structure ID for reporting, never a verification key."""
    try:
        result = _analyze(candidate, node, binding)
        return result[0] if result else None
    except _INVALID:
        return None


def _strict(candidate, fn, block):
    # Strip only ordinary COMMENT tokens. Preserve literal spelling, operators,
    # indentation, newlines, all other whitespace, and every AST source span.
    if _DYNAMIC.search(block):
        return None
    lines = block.splitlines(keepends=True)
    for token in tokenize.generate_tokens(io.StringIO(block).readline):
        if token.type == tokenize.ERRORTOKEN:
            return None
        if token.type != tokenize.COMMENT:
            continue
        if not _PLAIN.fullmatch(token.string) or _DIRECTIVE.search(token.string):
            return None
        row, col = token.start
        line = lines[row-1]
        lines[row-1] = line[:col].rstrip(' \t') + line[token.end[1]:]
    for name, data in candidate.items():
        if not isinstance(name, str) or not isinstance(data, bytes):
            return None
        if name.lower().endswith('.py') and (_READERS.search(data) or
                re.search(rb'coding[=:]', b'\n'.join(data.split(b'\n', 2)[:2]))):
            return None
    return core.digest(core.canon([core.digest(''.join(lines)),
                                   core.digest(ast.dump(fn, include_attributes=True))]))


def _confirmed(status, binding, revision):
    tested = status.get('verified_candidates')
    key = core.digest(core.canon([binding, revision]))
    return isinstance(tested, dict) and tested.get(key) == 'SEMANTIC'


def remember(status, binding, candidate, node, attempt):
    """Index a confirmed failed revision only. Store no source or check results."""
    if type(attempt) is not int or attempt < 1 or status.get('attempts') != attempt:
        return
    try:
        revision = core.revision(candidate)
        if not _confirmed(status, binding, revision):
            return
        result = _analyze(candidate, node, binding)
        if not result:
            return
        shape, fn, block = result
        strict = _strict(candidate, fn, block)
    except _INVALID:
        return
    history = status.setdefault('structure_history', {})
    if isinstance(history, dict):
        records = history.setdefault(shape, {})
        if isinstance(records, dict):
            # Separate lexical variants allow A -> B -> A without losing A.
            seal = core.digest(core.canon([shape, revision, attempt, strict]))
            records[revision] = dict(attempt=attempt, strict=strict, seal=seal)


def lookup(status, binding, candidate, node):
    """Return earlier failure metadata. A loose match still needs verification."""
    history = status.get('structure_history')
    current = status.get('attempts')
    if not isinstance(history, dict) or not history or type(current) is not int:
        return None
    try:
        result = _analyze(candidate, node, binding)
        if not result:
            return None
        shape, fn, block = result
        records = history.get(shape)
        if not isinstance(records, dict) or not records:
            return None
        strict = _strict(candidate, fn, block)
        matches = []
        for revision, record in records.items():
            if not isinstance(record, dict) or not isinstance(revision, str):
                continue
            attempt = record.get('attempt')
            if type(attempt) is not int or not 0 < attempt < current:
                continue
            seal = core.digest(core.canon([shape, revision, attempt, record.get('strict')]))
            if record.get('seal') != seal or not _confirmed(status, binding, revision):
                continue
            matches.append(dict(attempt=attempt, revision=revision, signature=shape,
                                safe_to_skip=strict is not None and strict == record.get('strict')))
        return max(matches, key=lambda m: (m['safe_to_skip'], m['attempt']), default=None)
    except _INVALID:
        return None
