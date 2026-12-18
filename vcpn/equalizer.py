"""Choose bounded prompt support from independently verified calibration."""

from enum import Enum

from . import core


class Scaffold(str, Enum):
    COMPACT = 'compact'
    ANCHOR = 'anchor'
    CONTRACT = 'contract'
    FULL = 'full'


ANCHOR_SUPPORT = (
    'Copy the unique old lines verbatim from the target function, including indentation. '
    'Encode line breaks as newline escapes inside the JSON strings. Check that the replacement '
    'fits between the unchanged adjacent source lines.'
)
CONTRACT_SUPPORT = (
    'Before returning the patch, mentally check below, at and above any stated boundary. '
    'Preserve verified behavior and public contracts. '
    'Return only the patch object after those checks.'
)
SUPPORT = {
    Scaffold.COMPACT: (),
    Scaffold.ANCHOR: (ANCHOR_SUPPORT,),
    Scaffold.CONTRACT: (CONTRACT_SUPPORT,),
    Scaffold.FULL: (ANCHOR_SUPPORT, CONTRACT_SUPPORT),
}


def calibrated_scaffold(outcomes):
    """Two distinct completed probes are required before reducing support.

    The caller binds these outcomes to the exact model and runtime identity.
    Missing results or infrastructure failures keep the full scaffold.
    """
    outcomes = tuple(outcomes)
    supported = {'VERIFIED', 'PATCH_REJECTED', 'FUNCTIONAL_FAILURE'}
    if len(outcomes) < 2 or not set(outcomes) <= supported:
        return Scaffold.FULL
    failures = set(outcomes) - {'VERIFIED'}
    return {
        frozenset(): Scaffold.COMPACT,
        frozenset({'PATCH_REJECTED'}): Scaffold.ANCHOR,
        frozenset({'FUNCTIONAL_FAILURE'}): Scaffold.CONTRACT,
    }.get(frozenset(failures), Scaffold.FULL)


def build_packet(state, node, source, feedback, input_budget, scaffold):
    """Change optional support while keeping identity, goal and scope invariant."""
    profile = core.profile('low')
    budget = input_budget
    prompt = core.packet(state, node, source, profile['start'], profile, 'C',
                         feedback, budget, whole_lines=True)
    for guidance in SUPPORT[scaffold]:
        expanded = f'{prompt}\n{guidance}'
        if budget is None or core.message_bytes(expanded) <= budget:
            prompt = expanded
    return prompt
