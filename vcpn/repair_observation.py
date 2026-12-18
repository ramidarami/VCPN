"""Track test outcomes and bind repair evidence to the source that was verified."""

import json
import re


MARKER = 'VCPN_TEST_CHECKS '


def split_receipt(output):
    lines = output.splitlines(keepends=True)
    markers = [line for line in lines if line.startswith(MARKER)]
    if len(markers)!=1:
        return None,output
    try:
        checks = json.loads(markers[0][len(MARKER):])
    except ValueError:
        return None,output
    if (not isinstance(checks,dict) or checks.keys()!={'methods','subtests'} or not checks['methods']
        or not all(isinstance(group,dict) and all(
            isinstance(status,str) and status in {'P','F','E','S','X','U','N'} for status in group.values())
                   for group in checks.values())):
        return None,output
    return checks,''.join(line for line in lines if line!=markers[0])


def passing_checks(checks):
    return {(group,name) for group,cases in checks.items() for name,status in cases.items() if status=='P'}


def split_selections(output):
    prefix = 'VCPN_TEST_SELECTIONS '
    lines = output.splitlines(keepends=True)
    markers = [line for line in lines if line.startswith(prefix)]
    if len(markers) != 1:
        return None, output
    try:
        selected = json.loads(markers[0][len(prefix):])
    except ValueError:
        return None, output
    if not isinstance(selected, dict):
        return None, output
    return selected, ''.join(line for line in lines if line != markers[0])


def covers_selection(checks, selectors, selected):
    """Require observed outcomes for every method the guest loader resolved."""
    if not checks:
        return False
    methods = checks['methods']
    if selected is None:
        return set(selectors) <= methods.keys()
    if set(selectors) != selected.keys():
        return False
    return all(isinstance(ids, list) and ids and
               all(isinstance(name, str) and name in methods for name in ids) and
               len(ids) == len(set(ids)) for ids in selected.values())


def preserves_checks(checks, previous):
    return (checks is not None and checks['methods'].keys()==previous['methods'].keys()
            and passing_checks(checks)>=passing_checks(previous))


def improves_checks(checks, previous):
    return preserves_checks(checks,previous) and passing_checks(checks)>passing_checks(previous)


def failed_contracts(checks):
    """Use public development method names, without subtest inputs or expectations."""
    return _contract_names(checks, passes=False)


def passed_contracts(checks):
    return _contract_names(checks, passes=True)


def _contract_names(checks, *, passes):
    names = {key.rsplit('.', 1)[-1] for key, mark in checks['methods'].items() if (mark == 'P') == passes}
    return sorted(name for name in names if re.fullmatch(r'[A-Za-z_][A-Za-z_0-9]{0,100}', name))
