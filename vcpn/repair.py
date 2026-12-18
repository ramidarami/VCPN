"""Build a bounded second attempt from an independently observed failure."""

from dataclasses import dataclass
import json


MAX_PROBES = 3
MAX_PROBE_BYTES = 720


@dataclass(frozen=True)
class Retry:
    source: dict
    feedback: tuple[str, str]


def plan_retry(base, candidate, status, *, patch_reason=None, visible_failures=(), targeted):
    """Use the last valid candidate and reveal only task-approved probe failures."""
    if status == 'PATCH_REJECTED':
        detail = 'The first patch was rejected. Recheck the patch contract and retry.'
        if targeted and patch_reason:
            detail += f' Verifier rejection: {patch_reason[:220]}'
        return Retry(base, ('PATCH', detail))
    if status != 'FUNCTIONAL_FAILURE' or candidate is None:
        return None

    detail = 'The first candidate failed independent verification. Review the complete rule and retry.'
    if targeted:
        selected = []
        for failure in visible_failures:
            if len(selected) == MAX_PROBES:
                break
            line = json.dumps({field: failure[field] for field in ('function',)},
                              ensure_ascii=True, separators=(',', ':'))
            combined = '\n'.join([*selected, line])
            if len(combined.encode('ascii')) <= MAX_PROBE_BYTES:
                selected.append(line)
        if selected:
            detail += (' Evaluate these diagnostic cases, then recheck nearby boundaries and preserve existing behavior.\n'
                       + '\n'.join(selected))
    return Retry(candidate, ('FUNCTIONAL', detail))
