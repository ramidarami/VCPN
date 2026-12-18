"""Edit one project MCP entry. Unrelated bytes and comments remain untouched."""
from __future__ import annotations

import json
import re

try:
    import tomllib
except ImportError:  # Python 3.10 supports new Codex files without an extra wheel.
    try:
        import tomli as tomllib
    except ImportError:
        tomllib = None


_NAME = 'vcpn'
_STRING = r'"(?:[^"\\]|\\.)*"'
_COMMENTS = re.compile(_STRING + r'|//[^\r\n]*|/\*.*?\*/', re.S)
_TRAILING = re.compile(_STRING + r'|,(?=\s*[\]}])', re.S)
_WS = re.compile(r'[ \n\t\r]*')


def _unique(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError('Duplicate keys')
    return result


def _invalid(value):
    raise ValueError('Invalid JSON constant')


def _clean(text):
    # Preserve every character offset so edits target the original text.
    cleaned = _COMMENTS.sub(lambda m: ' ' * len(m[0]) if m[0][0] == '/' else m[0], text)
    return _TRAILING.sub(lambda m: ' ' if m[0] == ',' else m[0], cleaned)


def _member(text, start, name):
    """Find the exact span of a member of the object starting here."""
    decoder = json.JSONDecoder()
    i = _WS.match(text, start + 1).end()
    prev = None
    while text[i] != '}':
        key, end = decoder.raw_decode(text, i)
        value = _WS.match(text, _WS.match(text, end).end() + 1).end()
        _, end = decoder.raw_decode(text, value)
        following = _WS.match(text, end).end()
        if key == name:
            return i, value, end, prev, following
        prev = following
        i = _WS.match(text, following + 1).end() if text[following] == ',' else following
    raise ValueError('Expected an existing key')


def _json(text, group, entry, remove):
    clean = _clean(text) if group == 'mcp' else text
    data = json.loads(clean, object_pairs_hook=_unique, parse_constant=_invalid)
    if type(data) is not dict:
        raise ValueError('Invalid server map')
    # OpenCode V2 uses mcp.servers and rejects the former mcp.<name> layout.
    chain = ('mcp', 'servers') if group == 'mcp' else (group,)
    servers = data
    start = _WS.match(clean).end()
    missing = ()
    for depth, key in enumerate(chain):
        if key not in servers:
            missing = chain[depth:]
            break
        start = _member(clean, start, key)[1]
        servers = servers[key]
        if type(servers) is not dict:
            raise ValueError('Invalid server map')
        if key == 'mcp' and set(servers) - {'servers', 'timeout'}:
            raise ValueError('OpenCode V2 project settings required')
    if remove:
        if missing or servers.get(_NAME) != entry:
            raise ValueError('Entry modified')
        first, _, end, prev, following = _member(clean, start, _NAME)
        result = text[:first] + text[end:]
        if clean[following] == ',':
            result = text[:first] + text[end:following] + text[following + 1:]
        elif prev is not None:
            result = text[:prev] + text[prev + 1:first] + text[end:]
        elif group == 'mcp':
            # The last comma in a one-entry JSONC object may be trailing.
            stripped = _COMMENTS.sub(lambda m: ' ' * len(m[0]) if m[0][0] == '/' else m[0],
                                     text[end:following])
            comma = stripped.find(',')
            if comma != -1:
                pivot = end + comma
                result = text[:first] + text[end:pivot] + text[pivot + 1:]
        del servers[_NAME]
    else:
        if not missing and any(key.casefold() == _NAME for key in servers):
            raise ValueError('Name already in use')
        member = {_NAME: entry}
        for key in reversed(missing):
            member = {key: member}
        extra = json.dumps(member, ensure_ascii=True)[1:-1]
        extra += ',' if servers else ''
        result = text[:start + 1] + extra + text[start + 1:]
        servers.update(member)
    parsed = json.loads(_clean(result) if group == 'mcp' else result, object_pairs_hook=_unique)
    if parsed != data:
        raise ValueError('Unexpected edit')
    return result


def _toml(text, entry, remove):
    block = ('[mcp_servers.vcpn]\ncommand = "vcpn"\nargs = ' + json.dumps(entry['args']) + '\n')
    if not text.strip() and not remove:
        return text + block
    if text == block and remove:
        return ''
    if tomllib is None:
        raise ValueError('Existing TOML requires Python 3.11+ or tomli')
    data = tomllib.loads(text)
    servers = data.setdefault('mcp_servers', {})
    if type(servers) is not dict:
        raise ValueError('Invalid server map')
    if remove:
        if servers.get(_NAME) != entry or text.count(block) != 1:
            raise ValueError('Entry modified')
        result = text.replace(block, '', 1)
        del servers[_NAME]
    else:
        if any(key.casefold() == _NAME for key in servers):
            raise ValueError('Name already in use')
        result = text + ('' if text.endswith('\n') else '\n') + block
        servers[_NAME] = entry
    parsed = tomllib.loads(result)
    parsed.setdefault('mcp_servers', {})
    if parsed != data:
        raise ValueError('Unexpected edit')
    return result


def edit(raw, tool, entry, *, remove=False):
    text = raw.decode('utf-8')
    bom, text = ('\ufeff', text[1:]) if text.startswith('\ufeff') else ('', text)
    if tool == 'codex':
        result = _toml(text, entry, remove)
    else:
        result = _json(text, 'mcp' if tool == 'opencode' else 'mcpServers', entry, remove)
    return (bom + result).encode('utf-8')
