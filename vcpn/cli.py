from __future__ import annotations

import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import socket
import sys
from urllib.parse import urlsplit

from .core import DEFAULT_LIMITS, State, VCPNError, read_json, recover, revision, run, verify
from .models import LocalModel, ScriptedModel


def execution_options(parser):
    choices = parser.add_mutually_exclusive_group()
    choices.add_argument('--allow-exec', action='store_true', help='scripted fixture only, runs project tests with local permissions after consent')
    choices.add_argument('--allow-local-exec', action='store_true',
                         help='allow candidate Python to execute with your OS user permissions')
    choices.add_argument('--sandbox', choices=['hyperv'], help='use a verified disposable Hyper-V session')
    parser.add_argument('--hyperv-session', type=Path)
    parser.add_argument('--hyperv-media', type=Path, help='directory with verified boot and runtime media')


def confirm_consent(state, endpoint, local_exec, *, rollback=False):
    mode = 'local-rollback' if rollback else 'local-exec' if local_exec else 'local-service'
    key = sha256(f'{socket.gethostname()}\n{state.root}\n{mode}\n{endpoint}'.encode()).hexdigest()
    path = state.cap / f'{mode}-consent.json'
    if path.is_file() and read_json(path).get('confirmation') == key:
        return
    if not sys.stdin.isatty():
        raise VCPNError(f'first {mode} consent requires an interactive terminal')
    if rollback:
        print('Rollback restores the original file and discards the staged edit. '
              'It runs no candidate code and preserves spent attempts.')
    elif local_exec:
        print('Candidate Python runs with your OS permissions and can access files, credentials, and the network.')
        print('A disposable Hyper-V session is recommended for untrusted code.')
    if endpoint:
        print(f'Trust the local Ollama service at {endpoint} to receive the task context. Verify that it is yours.')
    if input('Type ALLOW to accept: ').strip() != 'ALLOW':
        raise VCPNError('execution consent declined')
    # Consent is scoped to this machine, project path, endpoint, and mode.
    with state.writer():
        path.write_text(json.dumps({'confirmation': key}) + '\n', encoding='utf-8')


def choose_verifier(args, state, *, real, endpoint=''):
    if args.sandbox == 'hyperv':
        from .hyperv import HyperVVerifier
        session = args.hyperv_session or os.environ.get('VCPN_HYPERV_SESSION')
        media = args.hyperv_media or os.environ.get('VCPN_HYPERV_MEDIA')
        if not session or not media:
            raise VCPNError('Hyper-V requires both a verified session and the pinned media directory')
        return HyperVVerifier(Path(session), Path(media))
    if args.allow_local_exec:
        from .local_verifier import LocalVerifier
        confirm_consent(state, endpoint, local_exec=True)
        return LocalVerifier()
    if not real and args.allow_exec:
        # A scripted response does not make the selected project's tests trusted.
        confirm_consent(state, '', local_exec=True)
        return verify
    raise VCPNError('use --allow-local-exec or --sandbox hyperv' if real
                    else 'choose --allow-exec, --allow-local-exec, or --sandbox hyperv')


def context_arg(value):
    if value.lower()=='auto':
        return None
    n=int(value)
    if n<=0:
        raise argparse.ArgumentTypeError('expected auto or a positive token count')
    return n


def build_parser():
    parser = argparse.ArgumentParser(prog='vcpn', description='Different Models. One Destination.')
    parser.add_argument('--project', default='.', help='project directory')
    parser.add_argument('--workspace', help=argparse.SUPPRESS)
    commands = parser.add_subparsers(dest='command', required=True)
    from . import plugin
    plugin.commands(commands)
    from . import launcher
    launcher.commands(commands)
    from . import onboarding, board, rejection_contract
    commands.add_parser('demo', help='try a regression and handoff offline in a disposable sample')
    onboarding.add_parser(commands)
    board.add_parser(commands)
    rejection_contract.add_parser(commands)
    brief = commands.add_parser('next', help='read the next task or export an editable copy')
    brief.add_argument('--json', action='store_true')
    brief.add_argument('--draft', type=Path, help='create a new file outside the project')
    review = commands.add_parser('review', help='preview a draft diff, or verify and apply that exact revision')
    review.add_argument('draft', type=Path)
    review.add_argument('--apply', metavar='SHA256', help='verify the previewed candidate in Hyper-V before writing')
    review.add_argument('--hyperv-session', type=Path)
    review.add_argument('--hyperv-media', type=Path)
    mcp = commands.add_parser('mcp', help='serve read-only progress over stdio')
    mcp.add_argument('--client', help=argparse.SUPPRESS)
    mcp.add_argument('--share-task', action='store_true', help='also expose goals, decisions, targets and check names')
    init = commands.add_parser('init')
    init.add_argument('--plan', required=True)
    init.add_argument('--name')
    init.add_argument('--objective',help='project goal persisted and sent to the local model')
    remember=commands.add_parser('remember',help='record a public project decision locally')
    remember.add_argument('key')
    remember.add_argument('text')
    remember.add_argument('--node',default='',help='apply to this node and dependents')
    history=commands.add_parser('memory',help='read decisions and archived module versions')
    history.add_argument('--revision')
    history.add_argument('--file')
    commands.add_parser('clear-cache',help='drop only reconstructible VCPN context')
    init.add_argument('--max-files', type=int, default=DEFAULT_LIMITS['max_files'])
    init.add_argument('--max-source-mib', type=int, default=DEFAULT_LIMITS['max_bytes']//1024**2)
    init.add_argument('--max-file-mib', type=int, default=DEFAULT_LIMITS['max_file_bytes']//1024**2)
    step = commands.add_parser('run')
    step.add_argument('--continue-independent',action='store_true',
                      help='run eligible independent branches after draft failures, exit 2 if incomplete')
    step.add_argument('--provider', choices=['fixture', 'ollama', 'basalt'], default='fixture')
    step.add_argument('--no-cycle-watch',action='store_true',
                      help='Basalt navigate only: keep full non-streaming output even for repeated code')
    step.add_argument('--weights-sha256', help='verified local Basalt weights digest')
    step.add_argument('--initial-navigation',action='store_true',help='include verified prerequisites in the first D request')
    step.add_argument('--reopen-to',type=Path,help='use final retry to repair an attributed predecessor in a new verified branch')
    step.add_argument('--audit-dir',type=Path,help='new private directory outside project for Basalt packets and checked drafts')
    step.add_argument('--model')
    step.add_argument('--endpoint', default='http://127.0.0.1:11434')
    step.add_argument('--context',type=context_arg,default=None,help='auto (runtime setting) or explicit tokens')
    step.add_argument('--profile', choices=['low', 'mid', 'high'], default='low')
    step.add_argument('--mode', choices=list('ABCDE'), default='D')
    step.add_argument('--attempts', type=int, default=3)
    step.add_argument('--repair-policy', choices=('guarded','adaptive','guided','shadow','navigate'),
                      help='Hyper-V D: guarded (default), navigate (first-failure guidance), adaptive, guided or shadow')
    step.add_argument('--development-feedback',action='store_true',
                      help='send selected development failure summaries on retries (A control or D navigate)')
    step.add_argument('--navigator', action=argparse.BooleanOptionalAction, default=None,
                      help='use project contracts and revision-bound repair with Ollama and an explicit verifier')
    step.add_argument('--live-review', action='store_true',
                      help='stream draft checks, targeted repair and pre-promotion regression checks (Hyper-V, mode D)')
    step.add_argument('--control-retries', action='store_true',
                      help='apply the same attempt cap to the mode A benchmark control')
    step.add_argument('--max-calls', type=int)
    step.add_argument('--seed', type=int)
    step.add_argument('--think', action=argparse.BooleanOptionalAction, default=None,
                      help='set Ollama thinking explicitly (default: model configuration)')
    step.add_argument('--request-timeout',type=int,help='optional socket inactivity timeout in seconds')
    step.add_argument('--max-output-tokens',type=int,help='optional Ollama output token limit per request')
    step.add_argument('--adviser-model', help='installed local adviser for mode E')
    step.add_argument('--fixture-behavior', choices=['repair', 'pass', 'invalid'], default='repair')
    step.add_argument('--verified-local-service', action='store_true',
                      help='attest that you verified ownership of the loopback Ollama service')
    step.add_argument('--header-log', type=Path, help='append exact navigation headers locally (may contain task text)')
    step.add_argument('--response-log', type=Path, help='append raw model outputs locally (may contain project data)')
    execution_options(step)
    recovery = commands.add_parser('recover')
    execution_options(recovery)
    recovery.add_argument('--rollback', action='store_true',
                          help='restore the original for a local promotion without execution '
                               '(requires --allow-local-exec and separate consent)')
    for name in ('status', 'events', 'hud'):
        commands.add_parser(name)
    return parser


def ollama_adapter(args, tag):
    if urlsplit(args.endpoint).path not in ('', '/'):
        raise VCPNError('the Ollama endpoint must be a loopback origin without a path')
    model = LocalModel('ollama', args.endpoint, tag, args.context, seed=args.seed,
                       request_timeout=args.request_timeout,think=args.think,max_output_tokens=args.max_output_tokens)
    model.benchmark_model = model.confirm_installed()
    return model


def execute(args, state):
    basalt = args.provider == 'basalt'
    if args.no_cycle_watch and not (basalt and args.mode=='D' and args.repair_policy=='navigate'):
        raise VCPNError('--no-cycle-watch requires Basalt and mode D with navigate')
    real = args.provider in ('ollama','basalt')
    if basalt and (args.sandbox!='hyperv' or args.live_review or not args.verified_local_service
                   or args.mode not in ('A','D') or args.think or args.max_output_tokens
                   or args.navigator is False or (args.mode=='A' and not args.control_retries)):
        raise VCPNError('Basalt requires a verified loopback service, Hyper-V, navigator A with control retries or D, and thinking disabled')
    if not basalt and (args.weights_sha256 or args.audit_dir):
        raise VCPNError('Basalt options require --provider basalt')
    if args.max_output_tokens is not None and (not real or args.max_output_tokens<=0):
        raise VCPNError('--max-output-tokens requires Ollama and a positive token count')
    eligible = real and (args.sandbox=='hyperv' or args.allow_local_exec) and args.mode in ('A','D','E')
    if args.navigator is None:
        args.navigator = eligible and (args.mode!='A' or args.control_retries)
    if args.navigator and not eligible:
        raise VCPNError('--navigator requires Ollama, --sandbox hyperv or --allow-local-exec, and mode A, D or E')
    if args.continue_independent and (not args.navigator or args.mode not in ('A','D') or args.reopen_to):
        raise VCPNError('--continue-independent requires navigator A or D without --reopen-to')
    if args.live_review and not (args.navigator and args.mode=='D' and args.sandbox=='hyperv'):
        raise VCPNError('--live-review requires Ollama navigator, mode D and --sandbox hyperv')
    protected = args.navigator and args.mode=='D' and args.sandbox=='hyperv' and not args.live_review
    if args.initial_navigation and not (args.navigator and args.mode=='D'):
        raise VCPNError('initial navigation requires D')
    if args.reopen_to and not (protected and args.repair_policy=='adaptive' and args.initial_navigation):
        raise VCPNError('reopen requires Hyper-V D, adaptive and initial navigation')
    policy = getattr(args,'repair_policy',None)
    if args.development_feedback and not (args.navigator and (
            (args.mode=='A' and args.control_retries) or (args.mode=='D' and policy=='navigate'))):
        raise VCPNError('--development-feedback needs A control retries or D navigate')
    if policy and not protected:
        raise VCPNError('--repair-policy requires navigator D, --sandbox hyperv and live review disabled')
    if real and not args.model:
        raise VCPNError('--model is required for the selected provider')
    if args.control_retries and args.mode != 'A':
        raise VCPNError('--control-retries requires mode A')
    if args.mode == 'E' and (not real or not args.adviser_model or args.max_calls is None):
        raise VCPNError('mode E requires Ollama, --adviser-model and --max-calls')
    if args.adviser_model and args.mode != 'E':
        raise VCPNError('--adviser-model requires mode E')
    verified_policy = (policy or 'guarded') if protected and policy != 'guided' else None
    effective_policy = verified_policy or ('legacy' if not args.navigator else
                                           'control' if args.mode == 'A' else 'guided')
    print(f'Repair policy: {effective_policy} | mode: {args.mode} | '
          f'attempt cap: {args.attempts if args.mode in ("D", "E") or args.control_retries else 1}')
    if real and args.allow_local_exec and args.mode == 'D' and args.navigator:
        print('Warning: local D uses guided repair. Guarded, adaptive and shadow require --sandbox hyperv.',
              file=sys.stderr)
    if real and args.mode == 'A' and not args.navigator and not args.control_retries:
        print('Warning: mode A defaults to one legacy attempt. Use --control-retries '
              'with the navigator for a matched control.', file=sys.stderr)
    endpoint = args.endpoint if real else ''
    verifier = choose_verifier(args, state, real=real, endpoint=endpoint)
    if real and args.sandbox and not args.verified_local_service:
        confirm_consent(state, endpoint, local_exec=False)
    if real:
        print('Engine:', 'VCPN navigator' if args.navigator else 'legacy patch compatibility',
              '| requested context:', args.context or 'auto', '| output:',args.max_output_tokens or 'provider default',
              '| thinking:', False if basalt else args.think if args.think is not None else 'model default')
    if basalt:
        from .basalt import BasaltClient, Audit
        audit = Audit(args.audit_dir, state, args) if args.audit_dir else None
        verifier.audit = audit
        model = BasaltClient(args.endpoint,args.model,args.context,args.seed,weights=args.weights_sha256,
                             timeout=args.request_timeout,audit=audit)
        if effective_policy=='navigate':
            model.disable_cycle_watch=args.no_cycle_watch
            print('Cycle watch:', 'disabled' if args.no_cycle_watch else 'active (streaming)')
    else:
        model = ollama_adapter(args, args.model) if real else ScriptedModel(
            args.model or 'fixture-A', args.fixture_behavior)
    if getattr(model,'context_info',None):
        info=model.context_info
        print('Model maximum:',info['model_max'] or 'unknown','| configured default:',info['model_default'] or 'unknown',
              '| resident:',info['resident'] or info['status'])
    adviser = ollama_adapter(args, args.adviser_model) if args.adviser_model else None
    if adviser and model.resume_identity == adviser.resume_identity:
        raise VCPNError('the adviser must have a different installed model digest')

    def observe(header):
        with args.header_log.open('a', encoding='utf-8') as stream:
            stream.write(json.dumps({'header': header}, ensure_ascii=False) + '\n')

    def observe_response(kind, metrics, raw):
        with args.response_log.open('a', encoding='utf-8') as stream:
            stream.write(json.dumps({'kind': kind, **metrics, 'raw_response': raw}, ensure_ascii=False) + '\n')

    dispatch, extra = run, {}
    if args.development_feedback or policy=='navigate':
        extra['development_feedback']=True
    if args.continue_independent:
        from .core import run_project
        dispatch = run_project
    if args.initial_navigation:
        extra['initial_navigation']=True
    if args.reopen_to:
        from .reopen import run_with_reopen
        dispatch = run_with_reopen
        extra['reopen_to']=args.reopen_to
    ok = dispatch(state, model, args.profile, args.mode, args.attempts, verifier=verifier,
             max_calls=args.max_calls, observe_header=observe if args.header_log else None,
             observe_response=observe_response if args.response_log else None, adviser=adviser,
             control_retries=args.control_retries, navigator=args.navigator,live_review=args.live_review,
             verified_repair=verified_policy is not None, repair_policy=verified_policy, **extra)
    d = state.get()
    if ok and args.reopen_to and (args.reopen_to/'active-project.json').is_file():
        fork=State(args.reopen_to/'reopened-project')
        try:
            d=fork.get()
            print('Verified branch:',fork.root)
        finally:
            fork.db.close()
    count = sum(node['status'] == 'DONE' for node in d['nodes'].values())
    context_stop = any(node.get('reason', '').startswith('CONTEXT_LIMIT:') for node in d['nodes'].values())
    label = 'VERIFIED' if ok else 'CONTEXT_LIMIT (resumable)' if context_stop else 'BLOCKED'
    print(f'{label} | {count}/{len(d["nodes"])} DONE')
    if not ok or (basalt and effective_policy=='navigate'):
        show_repeats(d, state.events())
    return 0 if ok else 2


def show_repeats(data, events):
    interrupted=[e for e in events if e['kind']=='MODEL_INCOMPLETE' and e.get('stop')=='repetition']
    if interrupted:
        print(f'Cycle interruptions in project: {len(interrupted)} | '
              'partial outputs discarded | output tokens and server savings unknown')
    repeated = [row for row in events if row['kind']=='MODEL_RESPONSE' and 'repeated_body_of' in row]
    if not repeated:
        return
    def total(key, divisor=1):
        values = [row.get(key) for row in repeated]
        if any(type(x) is not int or x < 0 for x in values):
            return 'unknown'
        return str(sum(values)) if divisor==1 else f'{sum(values)/divisor:.2f}s'
    print(f"Repeated code in project: {len(repeated)} responses | "
          f"output tokens used: {total('output_tokens')} | decode time used: {total('eval_ns',10**9)}")
    item = repeated[-1]
    current = data['nodes'].get(item['node'],{})
    if (current.get('status')=='BLOCKED' and current.get('attempts')==item['attempt']
            and current.get('last_failure_kind') in ('NO_CHANGE','NO_PROGRESS')):
        print(f"{item['node']} repeated attempt {item['repeated_body_of']}. "
              "Inspect the failed checks or resume the same capsule with another model.")


def display(command, state):
    d = state.get()
    d['source_matches'] = revision(state.snapshot()) == d['revision']
    if command == 'status':
        print(json.dumps(d, indent=2, ensure_ascii=False))
    elif command == 'events':
        print(json.dumps(state.events(), indent=2, ensure_ascii=False))
    else:
        count = sum(v['status'] == 'DONE' for v in d['nodes'].values())
        total = len(d['nodes'])
        bars = 20 * count // total
        print(f'VCPN GPS | {d["name"]} | {d["revision"][:12]}')
        print(f'Source: {"MATCH" if d["source_matches"] else "STALE (progress not current)"} | Model: {d["model"]}')
        print(f'[{"#"*bars}{"-"*(20-bars)}] {count}/{total} recorded DONE | adapter calls: {d["calls"]} | paid: {d["paid_calls"]}')
        active = (d.get('model') or {})
        if isinstance(active,dict) and active.get('source') in ('candidate-2','candidate-3','candidate-6'):
            info=active.get('context_info',{})
            print(f"Requested context {active.get('context') or 'auto'} | model max {info.get('model_max') or '?'} | "
                  f"model default {info.get('model_default') or '?'} | last resident {info.get('resident') or '?'} "
                  f"({info.get('status','unknown')}) | tokens in/out {d['input_tokens']}/{d['output_tokens']} | unknown usage calls {d['unknown_usage_calls']}")
            print('Goal:',(d.get('identity') or {}).get('objective') or 'unregistered')
            events=state.events()
            by_revision={e['candidate_revision']:e['visits'] for e in events if e['kind']=='PATH_OBSERVATION'}
            for node, record in d['nodes'].items():
                seen=by_revision.get((record.get('evidence') or {}).get('candidate_revision'))
                if seen is not None:
                    count=f"{seen['reached']}/{seen['total']}" if seen['total'] else 'n/a'
                    print(f"At acceptance | {node} | target frame entries {seen['calls']} | "
                          f"explicit arm lines visited {count}")
            contracts=[e for e in events if e['kind']=='PROJECT_CONTRACT_CHECK']
            if contracts:
                last_check=contracts[-1]
                print(f"Draft checks | {last_check['node']} | revision {last_check['candidate_revision'][:12]} | "
                      f"project violations {len(last_check['violations'])}")
                for violation in last_check['violations']:
                    print('  ' + violation)
            requests=[e for e in events if e['kind']=='REQUEST']
            if requests:
                last=requests[-1]
                print(f"Profile {last.get('profile')} | quantization {last.get('quantization')} | attempt {last['model_attempt']} | engine {last.get('engine_sha256','')[:12]}")
                policy=last.get('repair_policy') or ('control' if last.get('request_mode')=='A' else 'guided')
                print(f"Policy {policy} | "
                      f"verified edits {sum(e['kind']=='VERIFIED_REPAIR_ACCEPTED' for e in events)} | "
                      f"diagnostic requests {sum(bool(e.get('diagnostic_kind')) for e in requests)}")
        else:
            print(f'Scope target: {d["scope"]} changed lines | token counts unknown for {d["unknown_usage_calls"]} calls | savings: UNKNOWN')
        show_repeats(d, state.events())
        reviews=[e for e in state.events() if e['kind']=='DRAFT_REVIEW']
        if reviews:
            latest=reviews[-1]
            print(f"Draft review | {latest['node']} | {latest['revision'][:12]} | "
                  f"{len(latest['provisional'])} provisional | {len(latest['confirmed'])} after parsing")
            for mark in latest['confirmed']:
                print(f"  L{mark['line']} {mark['kind']} {mark['name']}")
            guards=[e for e in state.events() if e['kind']=='PROJECT_REVIEW'
                    and e['candidate_revision']==latest['revision']]
            if guards:
                last=guards[-1]
                print(f"Project checks | preserved={last['preserved']} | lost={last['lost']}")
        for n in d['plan']['nodes']:
            print(f'{n["id"]:<18} {d["nodes"][n["id"]]["status"]:<12} deps={n.get("depends",[])}')
        for event in state.events()[-5:]:
            print(f'#{event["seq"]} {event["kind"]} {event.get("node", "")}')


def main(argv=None):
    parser = build_parser()
    if not (sys.argv[1:] if argv is None else argv):
        parser.print_help()
        return 0
    args = parser.parse_args(argv)
    state = None
    try:
        if args.command == 'plugin':
            from . import plugin
            return plugin.execute(args)
        if args.workspace is not None or args.command in ('setup','console','disconnect','stop','uninstall','user-mcp'):
            from . import launcher
            return launcher.execute(args)
        if args.command == 'demo':
            from .walkthrough import main as demo
            demo()
            return 0
        if args.command in ('contract-check','contract-export'):
            from . import rejection_contract
            return rejection_contract.execute(args)
        if args.command == 'start':
            from . import onboarding
            return onboarding.execute(args, Path(args.project))
        root = Path(args.project).resolve()
        if args.command == 'board':
            from . import board
            return board.execute(args, root)
        if args.command == 'mcp':
            if args.client:
                raise VCPNError('Use --workspace for a registered client.')
            from .progress import serve
            serve(root, args.share_task)
            return 0
        if args.command in ('next', 'review'):
            from . import bridge
            return bridge.execute(args, root)
        if args.command == 'init':
            limits = {'max_files': args.max_files, 'max_bytes': args.max_source_mib * 1024**2,
                      'max_file_bytes': args.max_file_mib * 1024**2}
            state = State.init(root, read_json(Path(args.plan)), args.name, limits,objective=args.objective)
            print('Initialized', state.get()['id'])
        else:
            state = State(root)
            from . import memory
            if args.command=='remember':
                print('Recorded decision',memory.record(state,args.key,args.text,args.node))
                return 0
            if args.command=='memory':
                result=memory.recall(state.db,args.revision,args.file)
                if isinstance(result,str):
                    if hasattr(sys.stdout,'buffer'):
                        sys.stdout.buffer.write(result.encode('utf-8'))
                    else:
                        sys.stdout.write(result)
                else:
                    result['identity']=state.get()['identity']
                    print(json.dumps(result,ensure_ascii=False,indent=2))
                return 0
            if args.command=='clear-cache':
                with state.writer(),state.db:
                    if not memory.enabled(state.db):
                        raise VCPNError('legacy capsule has no active context cache')
                    print('Cleared projections:',memory.collect(state.db))
                return 0
            if args.command == 'run':
                return execute(args, state)
            if args.command == 'recover':
                if args.rollback:
                    if not args.allow_local_exec:
                        raise VCPNError('--rollback requires --allow-local-exec')
                    from .local_verifier import LocalVerifier
                    confirm_consent(state, '', local_exec=True, rollback=True)
                    changed = recover(state, LocalVerifier(), rollback=True)
                    print('Rolled back to the original revision' if changed else 'Nothing to recover')
                    return 0
                model = state.get()['model'] or {}
                identity = model if isinstance(model, str) else model.get('id', '')
                real = identity.startswith(('ollama:', 'compatible:', 'basalt:'))
                verifier = choose_verifier(args, state, real=real)
                print('Recovered' if recover(state, verifier) else 'Nothing to recover')
            else:
                display(args.command, state)
        return 0
    except (VCPNError, ValueError, OSError, EOFError) as error:
        print('VCPN:', error, file=sys.stderr)
        return 2
    finally:
        if state:
            state.db.close()
