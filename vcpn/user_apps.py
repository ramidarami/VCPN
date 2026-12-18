"""Read-only desktop discovery. Never run launchers or edit browser/extension state."""
from __future__ import annotations

import json
import os
from pathlib import Path
import re
import shutil

from . import core, workspace as ws
from .connections_config import _invalid, _unique


def _local(path):
    """Metadata may name files. Do not follow links, UNC names, or relative paths."""
    if (not path.is_absolute() or path.anchor.startswith(('\\\\', '//'))
            or '..' in path.parts or ':' in str(path)[len(path.anchor):]):
        return False
    try:
        return not any(core.is_linklike(p) for p in reversed((path, *path.parents)))
    except (OSError, ValueError):
        return False


def _metadata(path):
    if not _local(path) or not path.is_file():
        return {}
    try:
        with ws.private(path).open('rb') as stream:
            data = stream.read(262145)
        if len(data) > 262144:
            return {}
        value = json.loads(data.decode('utf-8-sig'), object_pairs_hook=_unique, parse_constant=_invalid)
        return value if isinstance(value, dict) else {}
    except (OSError, ValueError, RecursionError):
        return {}


def engine_origins():
    """Installed Strata launch profiles, including offline engines.

    Installation defaults and profile history can describe unrelated ports.
    Only read the active launch folder. Never infer trust from the port.
    """
    raw = os.environ.get('LOCALAPPDATA')
    default = Path.home() / 'AppData' / 'Local' / 'Strata' / 'launch'
    launch = Path(raw) / 'Strata' / 'launch' if raw else default
    if os.name == 'nt' and not _local(launch):
        launch = default
    if not _local(launch) or not launch.is_dir():
        return []
    ports = {}
    try:
        profiles = list(launch.glob('*.json'))
    except OSError:
        return []
    for path in profiles:
        if path.name.lower().endswith('.choices.json'):
            continue
        profile = _metadata(path)
        port = profile.get('port')
        if (profile.get('host') not in ('127.0.0.1', 'localhost')
                or type(port) is not int or not 1 <= port <= 65535
                or profile.get('exe') != 'component:strata-engine'):
            continue
        # No credentials are forwarded. Unclear or inconsistent profiles require
        # manual review, even if another profile on the same port looks open.
        prefs = _metadata(path.with_suffix('.choices.json'))
        guarded = not (prefs.get('access') == 'local' and prefs.get('port') == port
                       and prefs.get('no_key') is True and not prefs.get('key'))
        ports[port] = ports.get(port, False) or guarded
    return [dict(label='Strata', origin=f'http://127.0.0.1:{port}', auth_required=ports[port])
            for port in sorted(ports)]


def _extensions():
    for editor in ('.vscode', '.vscode-insiders', '.cursor'):
        folder = Path.home() / editor / 'extensions'
        if not _local(folder) or not folder.is_dir():
            continue
        try:
            for path in folder.iterdir():
                if not path.name.lower().startswith(('saoudrizwan.claude-dev-', 'continue.continue-')):
                    continue
                package = _metadata(path / 'package.json')
                yield (str(package.get('publisher', '')) + '.' + str(package.get('name', ''))).lower()
        except OSError:
            continue


def scan():
    """Manual clients have no proven safe write interface. Return no paths or secrets."""
    rows = []
    def manual(identifier, label, reason):
        rows.append(dict(id=identifier, label=label, detected=True, registered=False,
                         status='unavailable', reason=reason, seen=None,
                         fingerprint=core.digest(core.canon([identifier, label]))))

    installed = set(_extensions())
    hint = 'Manual setup in client settings: use the selected proxy URL and its local key.'
    if 'saoudrizwan.claude-dev' in installed:
        manual('cline', 'Cline', hint)
    if 'continue.continue' in installed:
        manual('continue', 'Continue', hint)
    if shutil.which('open-webui'):
        manual('open-webui', 'Open WebUI', hint)
    # Optional user-owned installation markers. Never accept adapter metadata
    # from the project, eval commands, or grant trust on discovery.
    apps = _metadata(ws.home().parent / 'universal' / 'local-apps.json').get('apps', [])
    if isinstance(apps, list):
        seen = {row['label'].casefold() for row in rows}
        for item in apps:
            if not isinstance(item, dict):
                continue
            label, marker = item.get('label'), item.get('marker')
            if (not isinstance(label, str) or not re.fullmatch(r'[\w][\w .()+-]{0,63}', label)
                    or label.casefold() in seen or not isinstance(marker, str)):
                continue
            if _local(Path(marker)) and Path(marker).is_file():
                seen.add(label.casefold())
                manual('local-' + core.digest(label)[:16], label,
                       'No verified settings adapter. Use a proxy endpoint only if the host supports it.')
    return rows


def registered():
    return []


def connect(identifier, fingerprint, origin, key):
    raise ValueError('Use the client settings for this manual connection.')


def disconnect(identifier):
    raise ValueError('This client has no managed settings to restore.')
