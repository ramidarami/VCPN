"""Checks bound to the public plan and the cumulative, verified revision."""
from . import architecture, core, properties
from .repair_observation import covers_selection

RESERVED = ('@property.', '@edge.')


def validate(node, source):
    try:
        architecture.validate(node, source)
        properties.validate(node, source)
    except (ValueError, SyntaxError, TypeError) as error:
        raise core.VCPNError(f"Invalid public contract for {node['id']}: {error}") from error


def guidance(node):
    parts = [architecture.guidance(node), *properties.guidance(node)]
    return ' | '.join(p for p in parts if p)


def _edges(node):
    labels = {'requires_calls': 'Missing direct call', 'forbid_calls': 'Forbidden direct call',
              'forbid_imports': 'Forbidden import prefix'}
    for rule, names in node.get('architecture', {}).items():
        for i, name in enumerate(names):
            yield f"@edge.{node['id']}.{i}.{rule}", f'{labels[rule]}: {name}'


def feedback(plan, checks):
    """Only retrieve descriptions from the public plan, never from raw test IDs."""
    labels = {}
    for n in plan['nodes']:
        labels.update({key: n['symbol'] + ' / ' + label for key, label in _edges(n)})
    for key, _, symbol, spec in properties.probes(plan['nodes']):
        labels[key] = symbol + ' / ' + properties.KINDS[spec['kind']].format(**spec)
    return list(dict.fromkeys(label + (' (raised)' if checks['methods'][key] == 'E' else '')
                for key, label in labels.items() if checks['methods'].get(key) in ('F', 'E')))


def bind(verifier, data, current=None):
    nodes = [node for node in data['plan']['nodes']
             if (node == current or data['nodes'][node['id']]['status'] == 'DONE')
             and ('properties' in node or 'architecture' in node)]
    if not nodes:
        return verifier
    if verifier is core.verify or verifier is None:
        raise core.VCPNError('Project contracts require a verifier with revision-bound receipts')
    return ProjectVerifier(verifier, nodes)


class ProjectVerifier:
    """Keep the original files, selectors and revision. Never credit absent probes."""
    def __init__(self, inner, nodes):
        self.inner = inner
        self.nodes = nodes
        self.probes = tuple(properties.probes(nodes))
        self.trace_target = None
        self._clear()

    def _clear(self):
        self.last_development = []
        self.last_revision = self.last_checks = self.last_selections = None
        self.last_facts = []
        self.last_visits = None

    def __call__(self, source, selectors=None, full=False):
        self._clear()
        old_target = getattr(self.inner, 'trace_target', None)
        old_feedback = getattr(self.inner, 'development_feedback', False)
        old_probes = getattr(self.inner, 'project_probes', ())
        try:
            self.inner.trace_target = self.trace_target
            self.inner.development_feedback = getattr(self,'development_feedback',False)
            self.inner.project_probes = self.probes
            ok, kind, detail = self.inner(source, selectors, full)
        finally:
            self.inner.trace_target = old_target
            self.inner.development_feedback = old_feedback
            self.inner.project_probes = old_probes
        if kind not in ('PASS', 'SEMANTIC'):
            return False, kind, detail
        rev = core.revision(source)
        checked = getattr(self.inner, 'last_checks', None)
        selections = getattr(self.inner, 'last_selections', None)
        if (ok != (kind == 'PASS') or getattr(self.inner, 'last_revision', None) != rev
                or not covers_selection(checked, selectors or (), selections)):
            return False, 'INFRA', 'Incomplete contract verification'
        methods = dict(checked['methods'])
        required = {probe[0] for probe in self.probes}
        if any(methods.get(k) == 'S' for k in required):
            return False, 'INFRA', 'Public property skipped or unsupported lazy result'
        if ({k for k in methods if k.startswith(RESERVED)} != required
                or any(methods[k] not in ('P', 'E', 'F') for k in required)
                or any(key.startswith(RESERVED) for ids in (selections or {}).values() for key in ids)
                or ok and any(mark != 'P' for group in checked.values() for mark in group.values())):
            return False, 'INFRA', 'Missing or inconsistent public check receipt'
        for node in self.nodes:
            failures = set(architecture.findings(node, source))
            for key, label in _edges(node):
                methods[key] = 'F' if label in failures else 'P'
                failures.discard(label)
            if failures:
                return False, 'INFRA', 'Unrecognized architecture finding'
        self.last_revision = rev
        self.last_selections = selections
        self.last_checks = {'methods': methods, 'subtests': dict(checked['subtests'])}
        self.last_facts = getattr(self.inner, 'last_facts', ())
        self.last_development = getattr(self.inner,'last_development', ())
        self.last_visits = getattr(self.inner, 'last_visits', None)
        if any(methods[k] != 'P' for k in methods if k.startswith(RESERVED)):
            return False, 'SEMANTIC', 'Project contract violation'
        return ok, kind, detail
