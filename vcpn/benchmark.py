"""Paired static trials on bundled synthetic tasks. Never executes candidates."""

import argparse
from dataclasses import asdict
from hashlib import sha256
import json
from pathlib import Path
from time import monotonic_ns
from urllib.request import Request

from . import core
from .models import LocalModel


ENDPOINT = 'http://127.0.0.1:11434'
MODELS = tuple('qwen2.5-coder:7b-instruct-' + quant for quant in
               ('q3_K_M', 'q4_K_M', 'q5_K_M', 'q8_0')) + ('gemma4:26b',)
TASKS = (
    ('discount', 'shop/cart.py', 'Return total times (1 minus rate) for a fractional rate.',
     'def discount(total: float, rate: float) -> float:\n    return total - rate\n'),
    ('shipping', 'shop/checkout.py', 'Return 0 for subtotal >= 50 and 5 otherwise.',
     'from shop.cart import discount\n\n'
     'def shipping(subtotal: float) -> int:\n    return 5\n\n'
     'def checkout(total: float, rate: float) -> float:\n'
     '    subtotal = discount(total, rate)\n    return subtotal + shipping(subtotal)\n'),
)


def metadata(client, path, payload=None):
    data = None if payload is None else json.dumps(payload).encode()
    request = Request(ENDPOINT + path, data=data, headers={'Content-Type': 'application/json'})
    with client.opener.open(request, timeout=5) as response:
        body = response.read(2_000_001)
    if len(body) > 2_000_000:
        raise core.VCPNError('oversized metadata response')
    result = json.loads(body)
    if not isinstance(result, dict):
        raise core.VCPNError('invalid metadata response')
    return result


def residency(client):
    return [
        {key: model.get(key) for key in ('name', 'digest', 'size', 'size_vram', 'context_length')}
        for model in metadata(client, '/api/ps')['models']
    ]


def run_trials(model, seed, repeats, output):
    client = LocalModel('ollama', ENDPOINT, model, seed=seed)
    policy = core.profile('low')
    source = {file: code.encode() for _, file, _, code in TASKS}
    report = {
        'schema': 1, 'kind': 'STATIC_PAIRED_PILOT', 'status': 'STARTED',
        'source_revision': core.revision(source),
        'harness_sha256': sha256(Path(__file__).read_bytes()).hexdigest(),
        'core_sha256': sha256(Path(core.__file__).read_bytes()).hexdigest(),
        'transport_sha256': sha256(Path(__file__).with_name('models.py').read_bytes()).hexdigest(),
        'model': model, 'seed': seed, 'repeats': repeats, 'context': client.context,
        'temperature': 0, 'output_token_cap': None,
        'request_cap': repeats * len(TASKS) * 2, 'rows': [],
        'semantic_verification': 'NOT_RUN', 'paid_calls': 0,
    }

    # Reserve the report path without overwriting evidence from a prior run.
    with output.open('x', encoding='utf-8') as stream:
        json.dump(report, stream)
    try:
        report['runtime_version'] = metadata(client, '/api/version').get('version')
        entries = metadata(client, '/api/tags')['models']
        entry = next((item for item in entries if item.get('name') == model), None)
        if not entry or not entry.get('digest'):
            raise core.VCPNError('selected model is missing from local inventory')
        show = metadata(client, '/api/show', {'model': model})
        if show.get('remote_model') or show.get('remote_host') or entry.get('remote_model'):
            raise core.VCPNError('remote-backed models are unsupported')
        report['model_digest'] = entry['digest']
        report['settings_sha256'] = {
            key: sha256(show[key].encode()).hexdigest()
            for key in ('template', 'parameters', 'system') if isinstance(show.get(key), str)
        }
        state = {'name': 'mini_shop', 'nodes': {
            task: {'status': 'PENDING'} for task, *_ in TASKS
        }}
        for repeat in range(repeats):
            for index, (task, file, goal, _) in enumerate(TASKS):
                node = {'id': task, 'file': file, 'symbol': task, 'goal': goal, 'tests': []}
                modes = ('A', 'C') if (repeat + index) % 2 == 0 else ('C', 'A')
                for mode in modes:
                    row = {'pair': [repeat, task], 'mode': mode, 'status': 'PREPARING',
                           'dispatch_attempted': False, 'semantic_verification': 'NOT_RUN'}
                    report['rows'].append(row)
                    prompt = core.packet(state, node, source, policy['start'], policy, mode,
                                         None, client.input_byte_budget, whole_lines=True)
                    row['prompt_sha256'] = sha256(prompt.encode()).hexdigest()
                    row['prompt_bytes'] = core.message_bytes(prompt)
                    row['residency_before'] = residency(client)
                    row.update(status='DISPATCHING', dispatch_attempted=True)
                    core.write_json(output, report)
                    start = monotonic_ns()
                    try:
                        result = client.complete_measured(prompt)
                    except Exception as error:
                        row.update(status='REQUEST_FAILED', error_type=type(error).__name__)
                        raise
                    finally:
                        row['attempt_wall_ns'] = monotonic_ns() - start
                    metrics = asdict(result)
                    raw = metrics.pop('text')
                    row.update(metrics, raw_response=raw,
                               raw_response_sha256=sha256(raw.encode()).hexdigest())
                    try:
                        candidate, delta = core.apply_patch(
                            source, node, raw, policy['ceiling'], whole_lines=True)
                        row.update(status='STRUCTURE_ACCEPTED', changed_lines=delta,
                                   candidate_revision=core.revision(candidate))
                    except core.PatchError as error:
                        row.update(status='STRUCTURE_REJECTED', reason=str(error))
                    core.write_json(output, report)
                    row['residency_after'] = residency(client)
                    core.write_json(output, report)
        report['status'] = 'COMPLETE_STATIC'
    except KeyboardInterrupt:
        report['status'] = 'INTERRUPTED'
        raise
    except Exception as error:
        report.update(status='INCOMPLETE', error_type=type(error).__name__)
        raise
    finally:
        core.write_json(output, report)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--model', choices=MODELS, required=True)
    parser.add_argument('--seed', type=int, default=42)
    parser.add_argument('--repeats', type=int, choices=range(1, 5), default=2)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--verified-local-service', action='store_true',
                        help='Confirm that you verified the listener is Ollama and cannot proxy inference externally.')
    args = parser.parse_args(argv)
    if not args.verified_local_service:
        parser.error('verify ownership and local-only operation of the Ollama listener first')
    try:
        run_trials(args.model, args.seed, args.repeats, args.output)
    except KeyboardInterrupt:
        return 130
    except (OSError, ValueError, KeyError, TypeError, core.VCPNError) as error:
        parser.exit(2, f'Benchmark stopped ({type(error).__name__}). Check the report if created.\n')
    print(args.output)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
