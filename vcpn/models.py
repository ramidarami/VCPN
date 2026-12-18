"""Explicit loopback-only inference clients; no cloud, redirects or ambient proxy."""
from __future__ import annotations
import ipaddress, json, urllib.request, urllib.parse, urllib.error
from dataclasses import dataclass
from http.client import HTTPException
from time import monotonic_ns
from .core import VCPNError, ContextBudgetError, OutputBudgetError, canon, digest, model_messages


@dataclass(frozen=True)
class Completion:
    text: str
    input_tokens: int | None
    output_tokens: int | None
    wall_ns: int
    load_ns: int | None = None
    prompt_eval_ns: int | None = None
    eval_ns: int | None = None
    total_ns: int | None = None


def _nonnegative_int(value):
    return value if type(value) is int and value >= 0 else None


def _context_length(value):
    if isinstance(value, str) and value.isascii() and value.isdecimal():
        try:
            value = int(value)
        except ValueError:
            return None
    return _nonnegative_int(value) or None


def _model_max(info):
    # A composite model may also advertise its vision encoder's window.
    architecture = info.get('general.architecture')
    if isinstance(architecture, str) and architecture:
        return _context_length(info.get(architecture + '.context_length'))
    candidates = [value for key, value in info.items() if key.endswith('.context_length')]
    return _context_length(candidates[0]) if len(candidates) == 1 else None


def _raise_generation_limit(max_output_tokens, count, frame=None, parts=(), start_ns=None):
    if max_output_tokens is not None and (type(count) is not int or count >= max_output_tokens):
        error = OutputBudgetError('OUTPUT_LIMIT: incomplete generation with --max-output-tokens enabled')
    else:
        error = ContextBudgetError('Incomplete generation. Check the output and context window.')
    if isinstance(frame, dict):
        metrics = {k+'_ns':_nonnegative_int(frame.get(k+'_duration'))
                   for k in ('load','prompt_eval','eval','total')}
        metrics.update(input_tokens=_nonnegative_int(frame.get('prompt_eval_count')),
                       output_tokens=_nonnegative_int(count),
                       wall_ns=monotonic_ns()-start_ns if start_ns is not None else None)
        msg = frame.get('message')
        if isinstance(msg, dict) and isinstance(msg.get('content'), str):
            metrics['response_sha256'] = digest(''.join(parts) + msg['content'])
        error.incomplete_metrics = metrics
    raise error


def _read_chat_stream(response, observer, *, max_output_tokens=None, start_ns=None):
    """Observe provisional content only. A clean final frame authorizes assembly."""
    parts = []
    final = None
    while True:
        line = response.readline()
        if not line:
            break
        if not line.strip():
            continue
        if final is not None:
            raise VCPNError('unexpected data after stream completion')
        try:
            frame = json.loads(line)
        except (ValueError, RecursionError):
            raise VCPNError('malformed stream frame') from None
        if not isinstance(frame, dict) or 'error' in frame or type(frame.get('done')) is not bool:
            raise VCPNError('invalid or failed provider stream')
        if frame.get('done_reason') == 'length':
            _raise_generation_limit(max_output_tokens, frame.get('eval_count'), frame, parts, start_ns)
        if frame.get('done_reason') not in ((None, 'stop') if frame['done'] else (None,)):
            raise VCPNError('unexpected provider stop reason')
        msg = frame.get('message')
        if (not isinstance(msg, dict) or msg.get('role', 'assistant') != 'assistant'
                or msg.get('tool_calls') or not isinstance(msg.get('content'), str)):
            raise VCPNError('invalid stream message')
        if msg['content']:
            parts.append(msg['content'])
            observer(msg['content'])
        if frame['done']:
            final = frame
    if final is None or not parts:
        raise VCPNError('incomplete or empty provider stream')
    final['message'] = {'content': ''.join(parts)}
    return final


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs): raise VCPNError('redirect refused')

class LocalModel:
    def __init__(self, provider, endpoint, model, context=None, json_mode=False, *, seed=None,
                 request_timeout=None, think=None, max_output_tokens=None):
        u=urllib.parse.urlsplit(endpoint)
        try: loopback=ipaddress.ip_address(u.hostname or '').is_loopback
        except ValueError: loopback=False
        if not loopback or u.scheme!='http' or u.username or u.password or u.query or u.fragment: raise VCPNError('endpoint must be explicit HTTP loopback IP (127.0.0.1 or ::1)')
        if context is not None and (type(context) is not int or context<=0): raise VCPNError('invalid configured context')
        if provider not in ('ollama','compatible'): raise VCPNError('unknown provider')
        if request_timeout is not None and request_timeout<=0: raise VCPNError('request timeout must be positive')
        self.request_timeout=request_timeout
        if max_output_tokens is not None and (provider!='ollama' or type(max_output_tokens) is not int
                                              or max_output_tokens<=0):
            raise VCPNError('max output tokens requires a positive integer on Ollama')
        self.max_output_tokens=max_output_tokens
        if seed is not None and (provider != 'ollama' or type(seed) is not int or not 0 <= seed < 2**31):
            raise VCPNError('seed must be a nonnegative 32-bit signed integer for Ollama')
        self.seed = seed
        self.provider=provider; self.endpoint=endpoint.rstrip('/'); self.model=model; self.context=context
        self.json_mode=bool(json_mode); self.input_byte_budget=None
        self.identity=f'{provider}:{model}:ctx={context or "auto"}:json={int(self.json_mode)}'
        self._installed_digest = None
        self.context_info = dict(mode='auto' if context is None else 'explicit', requested=context,
                                 model_max=None, model_default=None, resident=None, status='unknown')
        if seed is not None:
            self.identity += f':seed={seed}'
        self.opener=urllib.request.build_opener(urllib.request.ProxyHandler({}),NoRedirect())
        self.resume_identity=self.identity
        self.last_metrics=None
        self.stream_observer=None
        self.strict_anchors=False
        if think is not None and (provider != 'ollama' or type(think) is not bool):
            raise VCPNError('think requires an explicit boolean on Ollama')
        self.think=think
        self.identity += f':think={think}' if think is not None else ''
        if max_output_tokens is not None:
            self.identity += f':max_output_tokens={max_output_tokens}'
    def ollama_metadata(self,path,payload=None):
        if self.provider!='ollama' or path not in ('/api/tags','/api/show','/api/ps','/api/version'):
            raise VCPNError('unsupported Ollama metadata request')
        body=json.dumps(payload).encode() if payload is not None else None
        req=urllib.request.Request(self.endpoint+path,data=body,headers={'Content-Type':'application/json'})
        with self.opener.open(req,timeout=8) as response:
            blob=response.read(4_000_001)
        if len(blob)>4_000_000: raise VCPNError('oversized Ollama metadata')
        metadata=json.loads(blob)
        if not isinstance(metadata,dict): raise VCPNError('invalid Ollama metadata')
        return metadata
    def refresh_context(self):
        """Observe effective runtime capacity, never infer it from a model specification."""
        info = self.context_info
        info.update(resident=None, status='unknown')
        if self.provider != 'ollama' or not self._installed_digest:
            return dict(info)
        try:
            rows = self.ollama_metadata('/api/ps').get('models')
        except (OSError, ValueError, VCPNError, RecursionError, HTTPException):
            # Residency telemetry is optional. Never discard or retry a completed answer.
            rows = None
        if not isinstance(rows, list) or not all(isinstance(row, dict) for row in rows):
            info['status'] = 'unavailable'
            return dict(info)
        named = [row for row in rows if self.model in (row.get('name'), row.get('model'))]
        matches = [row for row in rows if row.get('digest') == self._installed_digest]
        if any(row.get('digest') and row['digest'] != self._installed_digest for row in named):
            info['status'] = 'mismatch'
            return dict(info)
        # A digest also identifies an alias. An exact tag takes precedence if several
        # contexts for the same artifact are reported by the runtime.
        matches = named or matches
        if not matches:
            info['status'] = 'unloaded'
        elif len(matches) > 1:
            info['status'] = 'ambiguous'
        else:
            info['resident'] = _context_length(matches[0].get('context_length'))
            info['status'] = 'resident' if info['resident'] else 'unknown'
        return dict(info)

    def confirm_installed(self):
        tags=self.ollama_metadata('/api/tags')
        aliases={self.model,self.model+':latest'} if ':' not in self.model.rsplit('/',1)[-1] else {self.model}
        entry=next((row for row in tags.get('models',[]) if row.get('name') in aliases),None)
        if entry is None: raise VCPNError('requested model is not installed on the local Ollama service')
        model_digest=entry.get('digest')
        if not isinstance(model_digest,str) or len(model_digest)!=64 or any(c not in '0123456789abcdef' for c in model_digest):
            raise VCPNError('installed model has no valid digest')
        info=self.ollama_metadata('/api/show',{'model':entry['name']})
        if info.get('remote_host') or info.get('remote_model') or entry.get('remote_model'):
            raise VCPNError('remote-backed Ollama models are disabled')
        self.model=entry['name']
        self._installed_digest=model_digest
        self.resume_identity=f'ollama:{model_digest}'
        self.identity+=f':digest={model_digest}'
        self.strict_anchors=True
        parameters={}
        for line in (info.get('parameters') or '').splitlines():
            parts=line.split(maxsplit=1)
            if len(parts)==2: parameters.setdefault(parts[0], []).append(parts[1])
        model_info=info.get('model_info') or {}
        if not isinstance(model_info,dict):
            model_info={}
        self.context_info.update(model_max=_model_max(model_info),
                                 model_default=_context_length(parameters.get('num_ctx',[None])[-1]))
        self.refresh_context()
        directives=sorted(line.strip() for line in (info.get('modelfile') or '').splitlines()
                          if line.startswith(('RENDERER ', 'PARSER ')))
        inference={'template':info.get('template') or '', 'system':info.get('system') or '',
                   'parameters':parameters, 'directives':directives,
                   'thinking_disabled':self.think is False}
        if self.think is not False:
            inference['think']=self.think
        return {'tag':self.model,'digest':model_digest,'details':info.get('details',{}),
                'context_info':dict(self.context_info),
                'template_sha256':digest(inference['template']),
                'inference_sha256':digest(canon(inference)),
                'stop_sequences':parameters.get('stop',[]), 'chat_directives':directives,
                'capabilities':info.get('capabilities',[]),'installed_bytes':entry.get('size'),'think':self.think,
                'experts':{key:value for key,value in model_info.items()
                           if key.endswith(('.expert_count','.expert_used_count'))}}

    def unload_installed(self):
        """Unload the confirmed benchmark tag without sending a generation prompt."""
        if self.provider!='ollama' or not self.strict_anchors:
            raise VCPNError('unload requires a confirmed installed Ollama tag')
        request=urllib.request.Request(self.endpoint+'/api/generate',
            data=json.dumps({'model':self.model,'keep_alive':0,'stream':False}).encode(),
            headers={'Content-Type':'application/json'})
        with self.opener.open(request,timeout=20) as response:
            result=json.loads(response.read(65536))
        if result.get('done_reason')!='unload':
            raise VCPNError('Ollama did not confirm model unload')
        self.context_info.update(resident=None,status='unloaded')

    def raw_prompt_tokens(self, text):
        """Count a standalone string with Ollama's model tokenizer using one decode token."""
        payload={'model':self.model,'prompt':text,'raw':True,'stream':False,'keep_alive':'2m',
                 'truncate':False,'options':{'temperature':0,'num_predict':1}}
        if self.context is not None: payload['options']['num_ctx']=self.context
        if self.think is not None: payload['think']=self.think
        request=urllib.request.Request(self.endpoint+'/api/generate',data=json.dumps(payload).encode(),
                                       headers={'Content-Type':'application/json'})
        with self.opener.open(request,timeout=self.request_timeout) as response:
            result=json.loads(response.read())
        count=_nonnegative_int(result.get('prompt_eval_count'))
        if not count or not result.get('done'): raise VCPNError('Ollama did not report a complete header token count')
        return count
    def validate_prompt(self,prompt,*,advice=False):
        # The provider's tokenizer determines capacity. UTF-8 size is not a token count.
        if not isinstance(prompt,str):
            raise VCPNError('expected text prompt')
    def complete(self,prompt,node,attempt):
        return self._record(self.complete_measured(prompt))

    def complete_advice(self,prompt):
        return self._record(self.complete_measured(prompt, advice=True))

    def _record(self,result):
        self.last_metrics={name:getattr(result,name) for name in (
            'input_tokens','output_tokens','wall_ns','load_ns','prompt_eval_ns','eval_ns','total_ns')}
        counts = (result.input_tokens, result.output_tokens)
        return result.text, counts if None not in counts else None

    def complete_measured(self, prompt, *, advice=False):
        self.last_metrics = None
        self.validate_prompt(prompt, advice=advice)
        messages=model_messages(prompt, advice=advice)
        observer = self.stream_observer if self.provider=='ollama' and not advice else None
        if self.provider=='ollama':
            path='/api/chat'; payload={'model':self.model,'messages':messages,'stream':callable(observer),'format':'json','options':{'temperature':0}}
            if self.context is not None: payload['options']['num_ctx']=self.context
            if self.max_output_tokens is not None: payload['options']['num_predict']=self.max_output_tokens
            if advice:
                payload['format']={'type':'object','properties':{'advice':{'type':'string'}},
                                   'required':['advice'],'additionalProperties':False}
            if self.seed is not None:
                payload['options']['seed'] = self.seed
            payload['truncate']=False
            if self.think is not None:
                payload['think']=self.think
        else:
            path='/v1/chat/completions'; payload={'model':self.model,'messages':messages,'stream':False,'temperature':0}
            # Opt-in: not every compatible server accepts response_format.
            if self.json_mode: payload['response_format']={'type':'json_object'}
        req=urllib.request.Request(self.endpoint+path,data=json.dumps(payload,ensure_ascii=False).encode('utf-8'),headers={'Content-Type':'application/json'},method='POST')
        start_ns = monotonic_ns()
        try:
            with self.opener.open(req,timeout=self.request_timeout) as response:
                if callable(observer):
                    obj=_read_chat_stream(response, observer,max_output_tokens=self.max_output_tokens,start_ns=start_ns)
                else:
                    obj=json.loads(response.read())
        except urllib.error.HTTPError as e:
            # Explicit server-side context rejection is distinct from local preflight.
            # Avoid persisting raw server error text (may contain user data).
            with e:
                detail=e.read(16384).decode('utf-8','replace').lower()
            if e.code in (400,413,422) and any(x in detail for x in ('context_length_exceeded','maximum context length','context window exceeded','context length exceeded','exceeds the context window')):
                raise ContextBudgetError('CONTEXT_LIMIT: server rejected context; dispatch attempted; increase available context or reduce task') from None
            raise VCPNError(f'provider HTTP status {e.code}') from None
        if self.provider=='ollama':
            if obj.get('done_reason')=='length':
                _raise_generation_limit(self.max_output_tokens,obj.get('eval_count'),obj,start_ns=start_ns)
            text=obj['message']['content']; counts=(obj.get('prompt_eval_count'),obj.get('eval_count'))
        else:
            if obj['choices'][0].get('finish_reason')=='length':
                raise ContextBudgetError('Provider stopped at the configured context or output limit.')
            text=obj['choices'][0]['message']['content']; usage=obj.get('usage') or {}; counts=(usage.get('prompt_tokens'),usage.get('completion_tokens'))
        if not isinstance(text,str): raise VCPNError('invalid model content')
        timing = {}
        if self.provider == 'ollama':
            timing = {
                name + '_ns': _nonnegative_int(obj.get(name + '_duration'))
                for name in ('load', 'prompt_eval', 'eval', 'total')
            }
        result = Completion(text, *map(_nonnegative_int, counts), monotonic_ns() - start_ns, **timing)
        if self._installed_digest:
            self.refresh_context()
        return result

from ._demo import ScriptedModel
