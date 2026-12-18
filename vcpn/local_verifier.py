"""Consent-based subprocess verification for a trusted local project."""

from ._test_script import OBSERVATION_SCRIPT
from .core import _verify_local, revision
from .diagnostics import instrument, split_facts, split_visits
from .repair_observation import covers_selection, split_receipt, split_selections


class LocalVerifier:
    trace_target = None

    def __call__(self, source, test_ids=None, full=False):
        from . import development
        self.last_development = []
        self.last_facts = []
        self.last_visits = None
        self.last_checks = self.last_selections = self.last_revision = None
        from .properties import instrument as add_properties
        script = add_properties(OBSERVATION_SCRIPT, getattr(self, 'project_probes', ()))
        report = getattr(self, 'development_feedback', False)
        script = development.instrument(script, report)
        outcome, result = _verify_local(source, test_ids, full, instrument(script, self.trace_target))
        if result is None:
            return outcome
        if result.returncode not in (0, 1):
            return False, 'INFRA', 'local test process ended unexpectedly'
        checks, output = split_receipt(result.stdout)
        selections, output = split_selections(output)
        if selections is None or not covers_selection(checks, test_ids or (), selections):
            return False, 'INFRA', 'local test observations missing or invalid'
        self.last_facts, output = split_facts(output)
        if self.trace_target:
            self.last_visits, output = split_visits(output)
        self.last_checks, self.last_selections = checks, selections
        self.last_revision = revision(source)
        if report:
            self.last_development = development.extract(output, checks, selections)
        return outcome[0], outcome[1], (output + result.stderr)[-3000:]
