"""Multi-host local plugin adapter (Codex, Claude Code, and universal MCP).

Installation never grants hook or project trust. Existing host settings are preserved.
"""
from __future__ import annotations

import base64
import json
import os
from pathlib import Path
import shlex
import shutil
import subprocess
import sys

from . import __version__

MARKET = 'vcpn-local'
PLUGIN = 'vcpn'
ID = PLUGIN + '@' + MARKET
EVENTS = ('SessionStart', 'UserPromptSubmit', 'PostToolUse', 'PostCompact', 'Stop')
CLAUDE_EVENTS = ('SessionStart', 'UserPromptSubmit', 'PostToolUse', 'Stop')
HOSTS = ('codex', 'claude-code', 'mcp')
CLAUDE_ARGS = ('-I', '-B', '-X', 'utf8', '-m', 'vcpn.plugin', 'hook')


def commands(parsers):
    cmd = parsers.add_parser('plugin', help='configure or inspect native agent integrations (Codex, Claude Code, MCP)')
    sub = cmd.add_subparsers(dest='operation', required=True)
    p_ins = sub.add_parser('install', help='install the local VCPN integration for a coding agent host')
    p_ins.add_argument('--host', choices=('codex', 'claude-code'), default='codex',
                       help='target agent host (default: codex)')
    p_ins.add_argument('--scope', choices=('user', 'project'), default='user',
                       help='settings scope for claude-code (default: user)')
    p_rem = sub.add_parser('remove', help='remove the VCPN integration from a coding agent host')
    p_rem.add_argument('--host', choices=('codex', 'claude-code'), default='codex',
                       help='target agent host (default: codex)')
    p_rem.add_argument('--scope', choices=('user', 'project'), default='user',
                       help='settings scope for claude-code (default: user)')
    p_exp = sub.add_parser('export', help='export machine-local host configuration without installing it')
    p_exp.add_argument('destination', type=Path)
    p_exp.add_argument('--host', choices=HOSTS, default='codex',
                       help='target host bundle format (default: codex)')
    sub.add_parser('status', help='show the current folder’s structural and handoff state')
    sub.add_parser('disconnect', help='stop sharing this folder with agent sessions')


def _quote(python):
    # No command fragments, environment expansion, executable lookup or project code.
    if not python.is_absolute() or any(c in str(python) for c in '\r\n\0'):
        raise ValueError('An absolute Python executable is required.')
    if os.name == 'nt':
        if any(c in str(python) for c in "%&|<>^$;'"+chr(34)+'\x60'):
            raise ValueError('Choose an interpreter and storage path without shell metacharacters.')
        # PowerShell treats #, spaces, brackets and parentheses as syntax outside quotes.
        exe = "'" + str(python) + "'"
    else:
        exe = shlex.quote(str(python))
    return exe


def _command(python):
    from . import workspace as ws
    exe = _quote(python)
    if os.name == 'nt' and exe.startswith("'"):
        exe = '& ' + exe
    return exe+' -I -B -X utf8 -m vcpn.plugin hook '+_quote(ws.home().parent)


def _mcp_config(python):
    from . import workspace as ws
    return dict(mcpServers={'vcpn_guard': dict(
        command=str(python),
        args=['-I', '-B', '-X', 'utf8', '-m', 'vcpn.plugin', 'mcp', str(ws.home().parent)]
    )})


def catalogue(*, python=None, version=None):
    python = Path(sys.executable).absolute() if python is None else python
    command = _command(python)
    entries = {event:[{'hooks':[{'type':'command', 'command':command, 'timeout':15,
                                  'statusMessage':'Checking VCPN project state'}]}] for event in EVENTS}
    # A new session receives a fresh snapshot at the first user prompt. Resumed
    # sessions and compactions must also work without another owner message.
    entries['SessionStart'][0]['matcher']='^(resume|clear|compact|fork)$'
    manifest = dict(name=PLUGIN, version=version or __version__, description='Remember approved project decisions and report Python and JS/TS structural damage after edits.',
                    skills='./skills/', mcpServers='./.mcp.json',
                    interface=dict(displayName='VCPN', shortDescription='Preserve project intent and catch structural regressions',
                                   category='Developer Tools'))
    # MCP hosts may discard environment variables. Both paths must use the same store.
    mcp = _mcp_config(python)
    market = dict(name=MARKET,interface=dict(displayName='VCPN local'),plugins=[
        dict(name=PLUGIN,source=dict(source='local',path='./plugins/'+PLUGIN),
             policy=dict(installation='AVAILABLE',authentication='ON_INSTALL'),category='Productivity')])
    prefix='plugins/'+PLUGIN+'/'
    raw={'.agents/plugins/marketplace.json':market, prefix+'.codex-plugin/plugin.json':manifest,
         prefix+'.mcp.json':mcp, prefix+'hooks/hooks.json':dict(hooks=entries)}
    files={p:(json.dumps(v,ensure_ascii=False,indent=2)+'\n').encode() for p,v in raw.items()}
    files[prefix+'skills/navigator/SKILL.md']=(Path(__file__).parent/'plugin_data/SKILL.md').read_bytes()
    return files


def claude_hooks():
    """Return official Claude Code hooks dictionary for VCPN."""
    from . import workspace as ws
    hook = {'type':'command', 'command':str(Path(sys.executable).absolute()),
            'args':[*CLAUDE_ARGS,str(ws.home().parent)], 'timeout':15}
    return {
        'SessionStart': [{'matcher': 'resume|clear|compact', 'hooks': [hook]}],
        'UserPromptSubmit': [{'hooks': [hook]}],
        'PostToolUse': [{'matcher': 'Write|Edit|MultiEdit', 'hooks': [hook]}],
        'Stop': [{'hooks': [hook]}],
    }


def claude_bundle():
    python = Path(sys.executable).absolute()
    raw = {
        '.claude/settings.json': {'hooks': claude_hooks()},
        '.mcp.json': _mcp_config(python),
    }
    return {p: (json.dumps(v, ensure_ascii=False, indent=2) + '\n').encode() for p, v in raw.items()}


def mcp_bundle():
    python = Path(sys.executable).absolute()
    raw = {
        '.mcp.json': _mcp_config(python),
    }
    return {p: (json.dumps(v, ensure_ascii=False, indent=2) + '\n').encode() for p, v in raw.items()}


def _claude_settings_path(scope='user', project=None):
    """Bind the selected scope before creating a settings file or receipt."""
    def configured(name):
        value = os.environ.get(name)
        if value is None:
            return None
        path = Path(value)
        if (not path.is_absolute() or '..' in path.parts or path == path.parent
                or any(c in value for c in '\r\n') or path.drive.startswith('\\\\')):
            raise ValueError(f'Use an absolute local path without parent traversal for {name}.')
        return path

    default = Path.home().absolute() / '.claude' / 'settings.json'
    profile = configured('CLAUDE_CONFIG_DIR')
    override = configured('VCPN_CLAUDE_SETTINGS')
    user = profile / 'settings.json' if profile is not None else default
    if scope == 'project':
        base = Path('.' if project is None else project).absolute()
        target = base / '.claude' / 'settings.json'
        if (project == '' or base == base.parent or target in (default, user, override)
                or not base.is_dir() or base.resolve() != base):
            raise ValueError('Choose an existing project directory separate from the Claude user profile.')
        return target
    if scope != 'user':
        raise ValueError('Unknown Claude settings scope.')
    if override is not None and profile is not None and override != user:
        raise ValueError('VCPN_CLAUDE_SETTINGS conflicts with CLAUDE_CONFIG_DIR. Select one Claude profile.')
    return override if override is not None else user


def _managed_claude_hook(handler, home):
    if not isinstance(handler,dict) or handler.get('type')!='command':
        return False
    command=handler.get('command')
    if not isinstance(command,str):
        return False
    if 'args' in handler:
        args=handler['args']
    else:
        # Recognize the old full command for this store.
        try:
            command,*args=shlex.split(command)
        except ValueError:
            return False
    return (isinstance(args,list) and args==[*CLAUDE_ARGS,str(home)]
            and Path(command).is_absolute()
            and Path(command).name.lower().startswith('python'))


def _without_managed(entries, home):
    if not isinstance(entries,list):
        raise ValueError('Each Claude hook event must contain a list of matchers.')
    kept=[]
    removed=0
    for entry in entries:
        handlers=entry.get('hooks') if isinstance(entry,dict) else None
        if not isinstance(handlers,list):
            kept.append(entry)
            continue
        other=[h for h in handlers if not _managed_claude_hook(h,home)]
        delta=len(handlers)-len(other)
        if not delta:
            kept.append(entry)
        elif other:
            kept.append(dict(entry,hooks=other))
        removed+=delta
    return kept,removed


def _receipt(host, target):
    from . import workspace as ws
    base=ws.home().parent
    base.mkdir(mode=0o700, parents=True, exist_ok=True)
    if base.resolve()!=base or ws.core.is_linklike(base):
        raise ValueError('Check the private plugin store.')
    return ws.private(base/('hook-'+host+'-'+ws.identity(target)+'.json'))


def _profile():
    return Path(os.environ.get('CODEX_HOME',Path.home()/'.codex')).resolve()


def pending_hooks():
    from . import workspace as ws
    return sorted(ws.home().parent.glob('hook-*.json'))


def remove_managed():
    """Resolve only installations recorded by this private store."""
    from . import workspace as ws
    for path in pending_hooks():
        row=ws.load(path)
        target=Path(row['target'])
        host=row['host']
        if (host not in ('codex','claude') or not target.is_absolute()
                or path!=_receipt(host,target) or row['python']!=ws.interpreter()):
            raise ValueError('Check the private hook receipt and original Python environment.')
        if host=='codex':
            if target!=_profile():
                raise ValueError('Use the original Codex profile to remove its plugin first.')
            manage(False)
        else:
            _claude(False,target)
    if pending_hooks():
        raise ValueError('Plugin cleanup incomplete. Keep the installed package.')


def manage_claude(install, *, scope='user', project=None):
    return _claude(install,_claude_settings_path(scope=scope,project=project))


def _claude(install,target):
    """Update only managed handlers in this Claude Code settings file."""
    from . import core, progress, workspace as ws
    target = ws.private(target)
    if target.resolve()!=target:
        raise ValueError('Choose a non-linked Claude settings path.')
    receipt=_receipt('claude',target)
    prior=ws.load(receipt)
    if prior and prior['python']!=ws.interpreter():
        raise ValueError('Use the original Python environment for this Claude registration.')
    original=target.read_bytes() if target.exists() else None
    data=json.loads(original.decode('utf-8-sig'),object_pairs_hook=progress.unique_keys) if original is not None else {}
    if not isinstance(data,dict):
        raise ValueError('Existing Claude settings.json must be a JSON object.')
    hooks=data.get('hooks',{})
    if not isinstance(hooks,dict):
        raise ValueError('Existing hooks field in Claude settings.json must be an object.')
    before=hooks.copy()
    desired=claude_hooks() if install else {}
    home=ws.home().parent
    removed=0
    for event in dict.fromkeys([*hooks,*desired]):
        entries,delta=_without_managed(hooks.get(event,[]),home)
        removed+=delta
        combined=entries+desired.get(event,[])
        if combined:
            hooks[event]=combined
        elif delta:
            hooks.pop(event,None)
    if not install and prior:
        for entries in hooks.values():
            for entry in entries:
                for handler in entry.get('hooks',[]) if isinstance(entry,dict) else []:
                    if isinstance(handler,dict) and 'vcpn.plugin' in str(handler) and str(home) in (handler.get('args') or []):
                        raise ValueError('A managed hook has been edited. Review it before uninstalling.')
    if hooks==before and (not install or prior):
        if not install:
            receipt.unlink(missing_ok=True)
        print('VCPN Claude Code hook settings are already up to date.')
        return
    if hooks:
        data['hooks']=hooks
    else:
        data.pop('hooks',None)
    target.parent.mkdir(mode=0o700,parents=True,exist_ok=True)
    if target.resolve()!=target or (ws.private(target).read_bytes() if target.exists() else None)!=original:
        raise ValueError('Claude settings changed during this operation. Review them and retry.')
    output=(json.dumps(data,ensure_ascii=False,indent=2)+'\n').encode('utf-8')
    if install:
        # Keep an exact private copy only for an unmodified round trip.
        backup=base64.b64encode(original).decode('ascii') if original is not None and not removed else None
        ws.save(receipt,dict(host='claude',target=str(target),python=ws.interpreter(),
                             installed=core.digest(output),backup=backup,created=original is None))
    elif prior and original is not None and core.digest(original)==prior['installed']:
        if prior['created']:
            output=None
        elif prior['backup'] is not None:
            output=base64.b64decode(prior['backup'],validate=True)
    if target.resolve()!=target or (ws.private(target).read_bytes() if target.exists() else None)!=original:
        raise ValueError('Claude settings changed. Resolve them before continuing.')
    if output is None:
        target.unlink()
    else:
        core.atomic_write(target,output)
    if not install:
        receipt.unlink(missing_ok=True)
    if install:
        print('VCPN Claude Code hooks installed. Start a new session to register a project.')
    else:
        print(f'VCPN removed {removed} Claude Code handler(s). Existing settings and local snapshots remain.')


def export(dest, *, host='codex'):
    from . import core
    dest=dest.absolute()
    if dest.resolve()!=dest or (dest.parent.exists() and core.is_linklike(dest.parent)):
        raise ValueError('Choose a non-linked parent directory.')
    if host == 'claude-code':
        files = claude_bundle()
    elif host == 'mcp':
        files = mcp_bundle()
    else:
        files = catalogue()
    dest.mkdir(mode=0o700,parents=True,exist_ok=False)
    for rel, data in files.items():
        path=dest/rel
        path.parent.mkdir(mode=0o700,parents=True,exist_ok=True)
        with path.open('xb') as out:
            out.write(data)
    return dest


def _codex(*args):
    exe=shutil.which('codex')
    if not exe or not Path(exe).is_absolute() or Path(exe).resolve().parent==Path.cwd().resolve():
        raise ValueError('Put a trusted Codex executable on PATH, outside the current folder.')
    run=subprocess.run([exe,'plugin',*args],stdout=subprocess.PIPE,stderr=subprocess.PIPE,
                       encoding='utf8',errors='replace',timeout=90,check=False)
    if run.returncode:
        raise ValueError('Codex plugin command failed. '+(run.stderr.strip() or run.stdout.strip()))
    return run.stdout


def _read_catalogue(dest, expected):
    from . import workspace as ws, core
    if not dest.is_dir() or core.is_linklike(dest) or dest.resolve()!=dest:
        raise ValueError('Invalid catalogue directory.')
    directories={parent.as_posix() for name in expected for parent in Path(name).parents}
    actual={}
    for p in dest.rglob('*'):
        name=p.relative_to(dest).as_posix()
        if core.is_linklike(p) or p.resolve()!=p:
            raise ValueError('Links are not permitted in the local catalogue.')
        if p.is_dir() and name in directories:
            continue
        if name not in expected or not p.is_file():
            raise ValueError('Unexpected entry in the local catalogue.')
        actual[name]=ws.private(p).read_bytes()
    return actual


def _unmodified_previous(actual):
    # Reconstruct all five files from data only. Never run the old interpreter.
    prefix='plugins/'+PLUGIN+'/'
    try:
        python=json.loads(actual[prefix+'.mcp.json'])['mcpServers']['vcpn_guard']['command']
        version=json.loads(actual[prefix+'.codex-plugin/plugin.json'])['version']
        if not isinstance(python,str) or not isinstance(version,str):
            return False
        release,sep,build=version.rpartition('.dev')
        if not sep or release!=__version__.rpartition('.dev')[0] or not build.isdecimal():
            return False
        return actual==catalogue(python=Path(python),version=version)
    except (KeyError,TypeError,ValueError):
        return False


def manage(install):
    from . import workspace as ws, core
    dest=ws.home().parent/'codex-marketplace'
    expected=catalogue()
    # A removed plugin can leave its generated catalogue behind. Keep that
    # directory intact and pin a separate path to this build and interpreter.
    alternate=dest.with_name(dest.name+'-'+core.digest(core.canon([__version__,str(sys.executable)]))[:20])
    response=json.loads(_codex('marketplace','list','--json'))
    matches=[x for x in response['marketplaces'] if x['name']==MARKET]
    if matches:
        registered=Path(matches[0].get('root',''))
        if len(matches)!=1 or registered not in (dest,alternate) or registered.resolve()!=registered:
            raise ValueError('Another marketplace uses this name. No changes made.')
        dest=registered
    def verify():
        if _read_catalogue(dest,expected)!=expected:
            raise ValueError('Local plugin files or Python version differ. Review the catalogue before replacing it.')
    present=False
    if matches:
        verify()
        entries=json.loads(_codex('list','--marketplace',MARKET,'--json'))['installed']
        for item in entries:
            if item['marketplaceName']!=MARKET:
                continue
            if (item['pluginId']!=ID or item['version']!=__version__
                    or Path(item['source']['path']).resolve()!=dest/'plugins'/PLUGIN):
                raise ValueError('Conflicting installation. Review the Codex plugin list.')
            present=True
    receipt=_receipt('codex',_profile())
    if receipt.exists() and ws.load(receipt)['python']!=ws.interpreter():
        raise ValueError('Use the original Codex Python environment.')
    if install:
        if any(path!=receipt for path in dest.parent.glob('hook-codex-*.json')):
            raise ValueError('Use the original Codex profile or a separate private store.')
        if present:
            ws.save(receipt,dict(host='codex',target=str(_profile()),python=ws.interpreter()))
            print('VCPN already installed. Current enable and trust settings were preserved.')
            return
        dest.parent.mkdir(mode=0o700,parents=True,exist_ok=True)
        if not matches and os.path.lexists(dest):
            actual=_read_catalogue(dest,expected)
            if actual!=expected:
                if receipt.exists() or not _unmodified_previous(actual):
                    raise ValueError('Review the existing Codex catalogue and registration. No files replaced.')
                dest=alternate
        if not os.path.lexists(dest):
            export(dest)
        verify()
        had_receipt=receipt.exists()
        ws.save(receipt,dict(host='codex',target=str(_profile()),python=ws.interpreter()))
        added=False
        try:
            if not matches:
                _codex('marketplace','add',str(dest))
                added=True
            _codex('add',ID,'--json')
        except ValueError:
            if added:
                _codex('marketplace','remove',MARKET)
            if not had_receipt and not matches:
                receipt.unlink(missing_ok=True)
            raise
        print('VCPN installed. Start a new local Codex session, review the five hooks in /hooks, then request project registration.')
    elif matches:
        if present:
            _codex('remove',ID)
        _codex('marketplace','remove',MARKET)
        print('VCPN removed from Codex. The private catalogue and local snapshots remain on this PC.')
    else:
        print('No VCPN catalogue registered in this profile.')
    if not install:
        receipt.unlink(missing_ok=True)


def execute(args):
    op=args.operation
    host=getattr(args,'host','codex')
    if op=='export':
        print(export(args.destination, host=host))
    elif op in ('install','remove'):
        if host=='claude-code':
            manage_claude(op=='install', scope=getattr(args,'scope','user'), project=getattr(args,'project',None))
        else:
            try:
                manage(op=='install')
            except (KeyError,TypeError,subprocess.TimeoutExpired) as exc:
                raise ValueError('Check your installed Codex CLI and plugin settings.') from exc
    else:
        from . import agent
        root=Path(args.project).absolute()
        if op=='disconnect':
            agent.disconnect(root)
            print('VCPN sharing disabled in this workspace. Local snapshots retained.')
        else:
            print(json.dumps(agent.status(root),ensure_ascii=False,indent=2))
    return 0


def main():
    from . import agent, progress
    if len(sys.argv)==3 and sys.argv[1] in ('hook','mcp'):
        os.environ['VCPN_HOME']=sys.argv.pop()
    if sys.argv[1:]==['mcp']:
        progress.serve_session(agent.Reader(Path.cwd()))
    elif sys.argv[1:]==['hook']:
        try:
            payload=json.loads(sys.stdin.buffer.read(),object_pairs_hook=progress.unique_keys)
            reply=agent.event(payload)
        except Exception:
            # Avoid returning source lines, local paths or credentials from exceptions.
            reply={'systemMessage':'VCPN could not verify the project. Review the folder and reference before claiming completion.'}
        sys.stdout.buffer.write((json.dumps(reply)+'\n').encode())
    else:
        return 2
    return 0


if __name__=='__main__':
    raise SystemExit(main())
