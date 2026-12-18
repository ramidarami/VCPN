"""Client for an operator-verified, already loaded Basalt loopback server."""
import json
from time import monotonic_ns
from urllib.request import Request
from urllib.parse import urlsplit
from .models import Completion, LocalModel, model_messages, _raise_generation_limit
from .core import VCPNError, ContextBudgetError, canon, digest
from .runaway import RunawayGuard


def _collect_stream(stream, model, count):
    """Read Basalt's chat SSE dialect, whose final choice carries usage and timings."""
    guard, parts = RunawayGuard(), []
    finish = request_id = None
    for line in stream:
        line = line.strip()
        if not line or line.startswith(b':'):
            continue
        if not line.startswith(b'data:'):
            raise VCPNError('Unexpected Basalt stream frame')
        payload = line[5:].strip()
        if payload == b'[DONE]':
            if finish is not None:
                return dict(id=request_id, model=model, choices=[dict(index=0, finish_reason=finish,
                            message=dict(role='assistant', content=''.join(parts)))],
                            usage=usage, timings=timings)
            break
        try:
            frame = json.loads(payload)
            choice, = frame['choices']
            delta = choice['delta']
            text = delta.get('content', '')
            identity = frame['id']
            if (finish is not None or not isinstance(identity, str) or not identity
                    or request_id not in (None,identity) or frame['model']!=model
                    or frame.get('error') or choice['index']!=0 or delta.get('tool_calls')
                    or delta.get('reasoning_content') or not isinstance(text, str)):
                raise VCPNError('Unexpected Basalt stream identity or payload')
            request_id, finish = identity, choice['finish_reason']
            parts.append(text)
            if finish is not None:
                usage, timings = frame['usage'], frame['timings']
                if (finish not in ('stop','length') or not isinstance(usage,dict)
                        or not isinstance(timings,dict)):
                    raise VCPNError('Invalid Basalt stream trailer')
            elif (evidence := guard.feed(text)):
                # Exit the response context immediately. Basalt signals cancel
                # on client disconnect. No final frame means unknown output cost.
                return dict(id=request_id, model=model, repetition=evidence,
                            choices=[dict(index=0, finish_reason='repetition',
                                          message=dict(role='assistant', content=''.join(parts)))],
                            usage=dict(prompt_tokens=count, completion_tokens=None), timings={})
        except (KeyError, TypeError, ValueError, AttributeError, RecursionError) as exc:
            raise VCPNError('Malformed Basalt stream') from exc
    raise VCPNError('Truncated Basalt stream')


class Audit:
    """Opt-in local evidence. Store only approved public modules, never test files."""
    def __init__(self, path, state, args):
        self.root = path.resolve()
        if self.root.is_relative_to(state.root.resolve()):
            raise VCPNError('Audit directory must be outside the project')
        self.root.mkdir(parents=True,exist_ok=False)
        self.state, self.args = state, args
        self.index = 0

    def __call__(self, kind, record, *, source=None):
        from .navigation import context_files
        from .provenance import engine_digest
        self.index += 1
        if kind=='request':
            event = self.state.events()[-1]
            packet = record['packet']
            if not (event['kind']=='REQUEST' and event.get('engine_sha256')==engine_digest()
                    and event.get('request_sha256')==digest(canon(packet['messages']))
                    and event.get('request_mode')==('A' if self.args.mode=='A' else 'navigator')
                    and event.get('context')==record['engine']['max_context']
                    and event.get('think') is False
                    and event.get('repair_policy')==(None if self.args.mode=='A' else
                      None if self.args.repair_policy=='guided' else (self.args.repair_policy or 'guarded'))):
                raise VCPNError('Packet does not match the registered dispatch')
            record['event'] = event
        if source is not None:
            record['modules'] = {name:source[name].decode('utf8') for name in context_files(self.state.get())}
        with (self.root/f'{self.index:04}-{kind}.json').open('x',encoding='utf8') as stream:
            json.dump(record,stream,ensure_ascii=True,indent=2)


class BasaltClient(LocalModel):
    guard_repetition = False

    def __init__(self, endpoint, model, context, seed, *, weights=None, timeout=None, audit=None):
        if urlsplit(endpoint).path not in ('','/'):
            raise VCPNError('Basalt requires a loopback origin')
        super().__init__('compatible', endpoint, model, request_timeout=timeout)
        if seed is not None and not 0 <= seed < 2**31:
            raise VCPNError('invalid seed')
        self.provider, self.seed, self.think = 'basalt', seed, False
        self.audit, self.strict_anchors = audit, True
        self.engine = self._info()
        self.context = self.engine['max_context']
        if context and context != self.context:
            raise VCPNError('Requested context differs from the active server')
        if not weights or len(weights) != 64 or any(c not in '0123456789abcdef' for c in weights):
            raise VCPNError('Provide --weights-sha256 for the verified Basalt file')
        self.context_info.update(status='resident', requested=context, mode='explicit' if context else 'auto',
                                 resident=self.context, model_default=None, model_max=None)
        settings = dict(provider='basalt', model=model, digest=weights, seed=seed, temperature=0,
                        thinking=False, **{key:self.engine[key] for key in ('commit','max_context','quant','kv','gpus')})
        fingerprint = digest(canon(settings))
        self.benchmark_model = dict(tag=model, digest=weights, inference_sha256=fingerprint,
                                    details={'quantization_level': self.engine['quant']}, settings=settings)
        self.identity = self.resume_identity = 'basalt:' + weights + ':' + fingerprint

    def _request(self, path, payload=None):
        raw = None if payload is None else json.dumps(payload, ensure_ascii=False).encode()
        request = Request(self.endpoint + path, data=raw, headers={'Content-Type':'application/json'})
        with self.opener.open(request, timeout=self.request_timeout) as stream:
            if path=='/v1/chat/completions' and payload.get('stream'):
                return _collect_stream(stream,self.model,self.context-8-payload['max_tokens'])
            return json.load(stream)

    def _info(self):
        h = self._request('/health')
        e = self._request('/metrics').get('engine', {})
        if not (h.get('service')=='basalt' and h.get('loaded') and not h.get('loading')
                and self.model == h.get('model') == e.get('model')
                and type(h.get('max_context')) is int and h['max_context']==e.get('max_context')
                and all(e.get(k) for k in ('commit','quant','kv','gpus'))):
            raise VCPNError('Basalt identity or residency mismatch')
        return {k:e[k] for k in ('max_context','commit','quant','kv','gpus')}

    def complete_measured(self, prompt, *, advice=False):
        self.last_metrics = None
        if advice or self._info()!=self.engine:
            raise VCPNError('Basalt engine changed or unsupported call')
        messages = model_messages(prompt)
        started = monotonic_ns()
        count = self._request('/v1/messages/count_tokens',
            dict(model=self.model, system=messages[0]['content'], messages=messages[1:],
                 thinking={'type':'disabled'})).get('input_tokens')
        # Basalt reserves eight positions. Use the entire remaining physical window.
        if type(count) is not int or not 0 < count < self.context-8:
            raise ContextBudgetError('No room in active Basalt context')
        packet = dict(model=self.model, messages=messages, temperature=0, enable_thinking=False,
                      response_format={'type':'json_object'}, stream=self.guard_repetition is True,
                      max_tokens=self.context-8-count)
        if self.seed is not None:
            packet['seed'] = self.seed
        if self.audit:
            self.audit('request', dict(packet=packet, count=count, engine=self.engine))
        obj = self._request('/v1/chat/completions', packet)
        elapsed = monotonic_ns()-started
        if self.audit:
            self.audit('response', obj)
        choice, = obj['choices']
        usage, timing = obj['usage'], obj['timings']
        if packet['stream'] and choice.get('finish_reason')=='repetition':
            from .core import RepeatedGeneration
            error = RepeatedGeneration('Repeated code cycle. Stream closed without accepting the draft.')
            error.incomplete_metrics = dict(input_tokens=count, output_tokens=None, wall_ns=elapsed,
                prompt_eval_ns=None, eval_ns=None, load_ns=None, total_ns=None,
                response_sha256=digest(choice['message']['content']), repetition=obj['repetition'])
            raise error
        n = usage.get('completion_tokens')
        if (choice.get('finish_reason') not in ('stop','length') or usage.get('prompt_tokens')!=count
                or type(n) is not int or not 0<n<=packet['max_tokens'] or not isinstance(choice['message'].get('content'),str)
                or choice['message'].get('tool_calls')
                or usage.get('completion_tokens_details',{}).get('reasoning_tokens',0)):
            raise VCPNError('Invalid Basalt completion or token accounting')
        prefill, decode = (round(timing[k]*1_000_000) for k in ('prompt_ms','predicted_ms'))
        if prefill < 0 or decode <= 0 or prefill+decode > elapsed+20_000_000:
            raise VCPNError('Invalid Basalt timing')
        if choice['finish_reason']=='length':
            _raise_generation_limit(None, n, dict(prompt_eval_count=count, message=choice['message'],
                                    prompt_eval_duration=prefill, eval_duration=decode, load_duration=0,
                                    total_duration=prefill+decode), start_ns=started)
        return Completion(choice['message']['content'], count, n, elapsed, load_ns=0,
                          prompt_eval_ns=prefill, eval_ns=decode, total_ns=prefill+decode)
