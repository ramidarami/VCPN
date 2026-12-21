"""Actions run by the Windows installer with its private Python runtime."""
import base64
import json
import sys
import tomllib

from vcpn import launcher, plugin, progress


def codex_files():
    ws = launcher.ws
    settings = plugin._profile() / 'config.toml'
    receipt = ws.private(ws.home().parent / ('setup-codex-' + ws.identity(settings) + '.json'))
    return settings, receipt


def raw(path):
    path = launcher.ws.private(path)
    return path.read_bytes() if path.exists() else None


def connect_codex():
    settings, receipt = codex_files()
    before = raw(settings)
    plugin.manage(True)
    if not receipt.exists():
        after = raw(settings)
        launcher.ws.save(receipt, {
            'before': base64.b64encode(before).decode('ascii') if before is not None else None,
            'installed': launcher.ws.core.digest(after) if after is not None else None,
        })


def restore_codex_format(settings, receipt, before_removal):
    ws = launcher.ws
    stored = ws.load(receipt)
    if stored is None:
        return
    observed = ws.core.digest(before_removal) if before_removal is not None else None
    if observed == stored['installed']:
        original = base64.b64decode(stored['before'], validate=True) if stored['before'] is not None else None
        after = raw(settings)
        # Native removal comes first. Restore only formatting when its result
        # has exactly the original preferences and the profile had no later edits.
        if after != original and tomllib.loads((after or b'').decode('utf-8-sig')) == tomllib.loads((original or b'').decode('utf-8-sig')):
            if raw(settings) != after:
                raise ValueError('Codex settings changed during removal. Review the settings before retrying.')
            if original is None:
                settings.unlink(missing_ok=True)
            else:
                ws.core.atomic_write(settings, original)
    receipt.unlink()


def connect_claude():
    target = launcher.ws.private(plugin._claude_settings_path())
    if target.resolve() != target:
        raise ValueError('Choose a non-linked Claude settings path.')
    settings = json.loads(target.read_text(encoding='utf-8-sig'), object_pairs_hook=progress.unique_keys) if target.exists() else {}
    for entries in settings.get('hooks', {}).values():
        for entry in entries:
            for hook in entry.get('hooks', ()):
                command = hook.get('command', '')
                args = hook.get('args', ())
                if (isinstance(command, str) and 'vcpn.plugin' in command
                        or isinstance(args, (list, tuple)) and 'vcpn.plugin' in args):
                    if not plugin._managed_claude_hook(hook, launcher.ws.home().parent):
                        raise ValueError('Another VCPN is registered in this Claude profile. Remove it from its original installation first.')
    plugin.manage_claude(True)


def remove():
    from vcpn.devices import disconnect_profiles

    projects = launcher._all()
    settings, receipt = codex_files()
    before_codex_removal = raw(settings) if receipt.exists() else None
    plugin.remove_managed()
    restore_codex_format(settings, receipt, before_codex_removal)
    disconnect_profiles()
    for root, folder in projects:
        launcher._discard(root, folder)
    if launcher._all() or plugin.pending_hooks():
        raise ValueError('Managed connections remain. The installed files were kept.')
    print('Managed connections removed. Project files and snapshots were kept.')


def main():
    try:
        action = sys.argv[1]
        if action == 'claude':
            connect_claude()
        elif action == 'codex':
            connect_codex()
        elif action == 'remove':
            remove()
        else:
            raise ValueError('Unknown installer action.')
    except (ValueError, OSError, KeyError, TypeError, AttributeError, IndexError) as exc:
        print(exc, file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
