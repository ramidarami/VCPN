"""Opt-in setup, independent console, reversible integrations and package removal."""
from pathlib import Path
import os
import secrets
import subprocess
import sys
import time

from . import workspace as ws


def commands(parsers):
    profile = parsers.add_parser('user-mcp', help='serve read-only counts for the current registered workspace', allow_abbrev=False)
    profile.add_argument('--client', choices=['codex','claude','opencode','cursor'], required=True)
    setup = parsers.add_parser('setup', help='open the local connection wizard', allow_abbrev=False)
    console = parsers.add_parser('console', help='open the project control window', allow_abbrev=False)
    for p in (setup,console):
        p.add_argument('--no-open', action='store_true', help='print the private URL only')
        p.add_argument('--background', action='store_true', help='run until vcpn stop or console shutdown')
    setup.add_argument('--goal',help='public workspace goal')
    setup.add_argument('--framework',choices=['unittest','pytest'])
    modes=setup.add_mutually_exclusive_group()
    modes.add_argument('--trust-local', action='store_true',
                       help='TRUST this project and later edits to run tests with your OS permissions')
    modes.add_argument('--hyperv',action='store_true',help='use an existing isolated unittest session')
    setup.add_argument('--automatic',action='store_true',help='run checks on stable changes')
    setup.add_argument('--auto-rollback',action='store_true',help='allow automatic restoration on regression')
    setup.add_argument('--connect',action='append',choices=['codex','claude','opencode','cursor'],
                       help='approve project-scoped registration for a named host')
    setup.add_argument('--share-task',action='store_true',help='allow selected hosts to read project brief and notes')
    setup.add_argument('--upstream',help='verified loopback HTTP engine origin')
    setup.add_argument('--trust-engine',action='store_true',help='confirm this endpoint is yours and never forwards data')
    setup.add_argument('--port',type=int,help='reserve this local proxy port instead of an automatically selected one')
    setup.add_argument('--strength',choices=['minimal','standard','strict'],help='enable project context')
    setup.add_argument('--configure-only',action='store_true',help='save settings without starting a console')
    parsers.add_parser('stop',help='stop this project console and watcher')
    disconnect=parsers.add_parser('disconnect',help='restore managed settings and revoke local access')
    disconnect.add_argument('--all',action='store_true',help='disconnect every registered project for this user')
    uninstall=parsers.add_parser('uninstall',help='restore connections before removing the installed package',
                                 allow_abbrev=False)
    uninstall.add_argument('--yes',action='store_true',help='confirm the requested cleanup')
    uninstall.add_argument('--keep-package',action='store_true',
                           help='restore managed settings and disconnect projects without removing VCPN')


def _all():
    home=ws.home()
    if not home.exists():
        return []
    if home.resolve()!=home:
        raise ValueError('Invalid private storage.')
    result=[]
    for folder in sorted(home.iterdir()):
        if folder.resolve()!=folder or ws.core.is_linklike(folder):
            raise ValueError('Check the private workspace directory before removal.')
        if folder.is_dir() and not (folder/'settings.json').is_file() and (
                any(folder.glob('mcp-*.json')) or (folder/'session.json').exists() or (folder/'agent.json').exists()):
            raise ValueError('Missing settings. Preserve the workspace backups before removing VCPN.')
        if folder.is_dir() and (folder/'settings.json').is_file():
            cfg=ws.load(folder/'settings.json')
            if not isinstance(cfg,dict) or not isinstance(cfg.get('root'),str):
                raise ValueError('Unrecognized project settings. Check the private backup.')
            if cfg.get('disconnected') and not (folder/'agent.json').exists() and not any(folder.glob('mcp-*.json')):
                continue
            root=Path(cfg['root'])
            if not root.is_absolute() or ws.identity(root)!=folder.name:
                raise ValueError('Cannot identify a registered project. Review its private backup.')
            result.append((root,folder))
    return result


def _discard(root, folder):
    from . import console
    from .connections import Connections
    console.stop(folder)
    with ws.exclusive(folder), ws.exclusive(folder,agent_only=True):
        cfg=ws.load(folder/'settings.json')
        if not cfg or Path(cfg['root'])!=root or ws.identity(root)!=folder.name:
            raise ValueError('Registration mismatch. Preserve the original project and settings.')
        cfg.update(mode='off',automatic=False,auto_rollback=False, trusted_python=None,
                   upstream='',key=secrets.token_urlsafe(32),inject=False,port=0,disconnected=True)
        ws.save(folder/'settings.json', cfg)
        ws.private(folder/'agent.json').unlink(missing_ok=True)
        hosts=Connections(root,folder)
        if hosts.registered() and cfg['directory']!=ws.binding(root):
            raise ValueError('Project replaced. Restore the original location before disconnecting.')
        for tool in hosts.registered():
            hosts.disconnect(tool)
            ws.private(folder/('seen-'+tool+'.json')).unlink(missing_ok=True)
        if any(folder.glob('mcp-*.json')):
            raise ValueError('Some registrations still need attention.')
        print('Disconnected',root.name)


def _uninstall(targets, confirmed, *, keep_package=False):
    from importlib.metadata import distribution, PackageNotFoundError
    try:
        package=distribution('vcpn')
    except PackageNotFoundError:
        raise ValueError('No installed VCPN package. Use disconnect to remove project links.') from None
    if Path(package.locate_file('vcpn/launcher.py')).resolve()!=Path(__file__).resolve():
        raise ValueError('Run the installed VCPN from its own environment.')
    if _installed()!=str(Path(__file__).resolve()):
        raise ValueError('Different package environment. Use disconnect --all and your package manager.')
    print('Disconnect',len(targets),'managed projects and remove managed integrations for this user.')
    if keep_package:
        print('Keep vcpn',package.version,'installed in',sys.executable)
    else:
        print('Uninstall vcpn',package.version,'from',sys.executable)
    print('Keeps projects, capsules, private notes, snapshots and optional dependencies.')
    print('Revert any API addresses you entered manually in other apps.')
    word = 'DISCONNECT' if keep_package else 'UNINSTALL'
    if not confirmed and (not sys.stdin.isatty() or input(f'Type {word} to continue: ').strip()!=word):
        raise ValueError('Cancelled. No settings changed.')
    from .devices import disconnect_profiles
    from . import plugin
    plugin.remove_managed()
    disconnect_profiles()
    for root,folder in targets:
        _discard(root,folder)
    if _all() or plugin.pending_hooks():
        raise ValueError('An active workspace or managed hook remains. Review the local settings.')
    if keep_package:
        print('Disconnected. VCPN remains installed.')
        return 0
    if os.name=='nt' and Path(sys.argv[0]).name.lower()!='__main__.py':
        # pip cannot delete a running Windows launcher. Leave a verifiable receipt.
        import tempfile
        private=ws.home().parent
        private.mkdir(mode=0o700,exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=private,prefix='uninstall-',suffix='.log',delete=False) as out:
            subprocess.Popen([sys.executable,'-I','-B','-X','utf8','-c',
                              'from vcpn.launcher import _remove_package; _remove_package(True)'],
                             cwd=private,stdin=subprocess.DEVNULL,stdout=out,stderr=subprocess.STDOUT,
                             creationflags=subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP)
        print('Disconnected. Windows removal pending. Check for REMOVED in',out.name)
        return 0
    return _remove_package(False)


def _installed():
    probe = [sys.executable,'-I','-B','-X','utf8','-c',
             "import pip,importlib.metadata as m;from pathlib import Path;"
             "print(next((str(Path(d.locate_file('vcpn/launcher.py')).resolve()) "
             "for d in m.distributions(name='vcpn')),''))"]
    check = subprocess.run(probe,capture_output=True)
    if check.returncode:
        raise ValueError('Cannot verify this installation. Use disconnect --all and your package manager.')
    return check.stdout.decode().strip()


def _remove_package(wait_for_launcher):
    if wait_for_launcher:
        import sysconfig
        wrapper=Path(sysconfig.get_path('scripts'))/'vcpn.exe'
        for _ in range(100):
            time.sleep(.2)
            try:
                with wrapper.open('r+b'):
                    break
            except PermissionError:
                continue
        else:
            raise ValueError('Launcher still busy. Close it and use python -m vcpn uninstall.')
    from . import plugin
    if plugin.pending_hooks() or _all() or _installed()!=str(Path(__file__).resolve()):
        raise ValueError('Active project or changed environment. Removal cancelled.')
    code = subprocess.call([sys.executable,'-I','-m','pip','--isolated','uninstall',
                            '--disable-pip-version-check','--yes','vcpn'])
    if code or _installed():
        raise ValueError('Connections removed. Verify package removal with this environment’s package manager.')
    print('REMOVED')
    return 0


def _setup(service,args):
    if args.auto_rollback and not args.automatic:
        raise ValueError('--auto-rollback requires --automatic')
    if args.automatic and not (args.trust_local or args.hyperv):
        raise ValueError('Choose --trust-local or --hyperv for automatic tests.')
    if args.share_task and not args.connect:
        raise ValueError('Select at least one --connect host.')
    if bool(args.upstream)!=args.trust_engine or args.strength and not args.upstream:
        raise ValueError('Confirm --upstream with --trust-engine before sharing any context.')
    if args.port is not None and not 1<=args.port<=65535:
        raise ValueError('Invalid proxy port.')
    if args.upstream:
        ws.check_endpoint(args.upstream)
    if args.configure_only and (args.background or args.upstream):
        raise ValueError('Runtime engine approval requires an active console.')
    selected = list(dict.fromkeys(args.connect or []))
    clients = {row['id']:row for row in service.clients}
    for tool in selected:
        row=clients[tool]
        if row['status']!='available' and not (row['registered'] and row['share_task']==args.share_task):
            raise ValueError('Resolve the MCP conflict for '+tool+' before setup.')
    if args.goal is not None:
        service.action('memory',dict(goal=args.goal,decisions=service.memory()['decisions']))
    if args.port is not None:
        service._write(dict(service.config,port=args.port))
    if args.framework or args.trust_local or args.hyperv:
        service.action('watch',dict(mode='local' if args.trust_local else 'hyperv' if args.hyperv else 'off',
                       framework=args.framework or service.config['framework'],automatic=args.automatic,
                       auto_rollback=args.auto_rollback,consent=args.auto_rollback,trust=args.trust_local))
    if args.upstream:
        service.action('engine',dict(upstream=args.upstream,trust=True))
        service.action('context',dict(strength=args.strength or 'standard',inject=bool(args.strength)))
    added=[]
    try:
        for tool in selected:
            if not clients[tool]['registered']:
                added.append(tool)
            service.action('connect',dict(id=tool,share_task=args.share_task,consent=True))
    except Exception:
        for tool in reversed(added):
            service.connections.disconnect(tool)
        raise


def _background(args, root, folder):
    from . import console
    if args.command=='setup' and any((args.goal is not None,args.connect,args.framework,args.upstream,
            args.automatic,args.auto_rollback,args.trust_local,args.hyperv,args.share_task,args.configure_only,
            args.strength,args.trust_engine,args.port is not None)):
        raise ValueError('Use the setup window to approve background options.')
    options={'creationflags':subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP} if os.name=='nt' else {'start_new_session':True}
    child = subprocess.Popen([sys.executable,'-I','-B','-m','vcpn','--project',str(root),args.command,'--no-open'],
                             stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,**options)
    for _ in range(120):
        url=console.signal(folder,'ping')
        if url:
            console.show(url + ('#setup' if args.command=='setup' and not args.no_open else ''),args.no_open)
            return 0
        if child.poll() is not None:
            break
        time.sleep(.1)
    raise ValueError('Background start was not confirmed. Use vcpn stop and run in the foreground to diagnose.')


def execute(args):
    if args.workspace is not None:
        if args.command!='mcp' or not args.client or args.project!='.':
            raise ValueError('Workspace IDs are for registered MCP clients only.')
        from . import managed
        managed.run(args.workspace,args.client,args.share_task)
        return 0
    if args.command=='uninstall':
        return _uninstall(_all(),args.yes,keep_package=args.keep_package)
    if args.command=='user-mcp':
        from . import user_mcp
        if args.project!='.':
            raise ValueError('User MCP uses the host working directory.')
        user_mcp.run(args.client)
        return 0
    if args.command=='disconnect' and args.all:
        from .devices import disconnect_profiles
        disconnect_profiles()
        for root, folder in _all():
            _discard(root,folder)
        return 0
    from . import console
    chosen=Path(args.project).absolute()
    if not chosen.is_dir() or ws.core.is_linklike(chosen) or chosen.drive.startswith('\\\\'):
        raise ValueError('Choose an existing local project directory.')
    root=chosen.resolve(strict=True)
    folder=ws.open_store(root,create=args.command in ('setup','console'))
    if args.command=='disconnect':
        _discard(root,folder)
        return 0
    if args.command=='stop':
        console.stop(folder)
        print('Stopped.')
        return 0
    running=console.signal(folder,'ping')
    if running:
        if args.command=='setup' and any((args.connect,args.upstream,args.trust_local,args.hyperv,args.framework,
                args.goal is not None,args.port is not None,args.configure_only,args.automatic,args.auto_rollback,
                args.share_task,args.trust_engine,args.strength)):
            raise ValueError('Use the open console to change settings, or run vcpn stop first.')
        console.show(running + ('#setup' if args.command=='setup' and not args.no_open else ''),args.no_open)
        return 0
    if args.background:
        return _background(args,root,folder)
    with ws.exclusive(folder):
        from .service import Service
        cfg=ws.settings(root,folder,create=True)
        if cfg.pop('disconnected',None):
            if any(folder.glob('mcp-*.json')):
                raise ValueError('Resolve the unfinished disconnect before reconnecting.')
            ws.save(folder/'settings.json',cfg)
        service=Service(root,folder)
        try:
            if args.command=='setup':
                service.setup_page=True
                _setup(service,args)
                print('Test discovery:',service.discovery)
                if args.configure_only:
                    print('Settings saved. Run vcpn console to start monitoring.')
                    return 0
                service.action('discover',{})
            service.start()
            console.host(service,args.no_open)
        finally:
            service.stop()
    return 0
