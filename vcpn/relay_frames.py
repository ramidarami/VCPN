"""Insert one project note without re-encoding the history. Observe responses off the wire."""
import json
import re


def _unique(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError('ambiguous JSON')
    return obj


def _invalid(_):
    raise ValueError('invalid number')


_DECODER = json.JSONDecoder(object_pairs_hook=_unique, parse_constant=_invalid)
_WS = re.compile(r'[ \t\n\r]*')
_REMOTE = re.compile(r'(?:^|[-:/])cloud(?:$|[-:/])|://', re.I)


def decode(body):
    text = body.decode('utf-8')
    packet = _DECODER.decode(text)
    if not isinstance(packet, dict):
        raise ValueError('expected an object')
    # These flags are only a secondary guard. A trusted local upstream is mandatory.
    for key in ('model', 'name'):
        if key in packet:
            name = packet[key]
            if not isinstance(name, str) or _REMOTE.search(name.strip()):
                raise ValueError('local models only')
    if any(packet.get(k) for k in ('remote_model', 'remote_host', 'cloud')):
        raise ValueError('local models only')
    return text, packet


def _field(text, field):
    """Find a top-level value in an already validated JSON object, including escaped keys."""
    pos = _WS.match(text).end() + 1
    while True:
        key, end = _DECODER.raw_decode(text, _WS.match(text, pos).end())
        value = _WS.match(text, _WS.match(text, end).end() + 1).end()
        if key == field:
            return value
        _, end = _DECODER.raw_decode(text, value)
        pos = _WS.match(text, end).end() + 1


def latest_user(packet, route):
    """Inspect the latest user text only."""
    field={'/api/generate':'prompt','/v1/responses':'input'}.get(route,'messages')
    content=packet.get(field)
    if route=='/api/generate' and (packet.get('raw') or packet.get('template')):
        return ''
    if field!='messages' and isinstance(content,str):
        return content
    if not isinstance(content,list):
        return ''
    for item in reversed(content):
        if not isinstance(item,dict) or item.get('role')!='user':
            continue
        message=item.get('content')
        if isinstance(message,str):
            return message
        if isinstance(message,list):
            return '\n'.join(part['text'] for part in message if isinstance(part,dict)
                             and part.get('type') in ('text','input_text') and isinstance(part.get('text'),str))
        return ''
    return ''


def insert(text, packet, route, note):
    """Preserve system and history bytes. No injection into tools, raw templates or image data."""
    if not isinstance(note, str) or not note.strip():
        return None, 'no_context'
    note = '[VCPN project data]\n' + note.strip()
    field = 'messages'
    if route == '/api/generate':
        if packet.get('raw') or packet.get('template'):
            return None, 'raw_template'
        field = 'prompt'
    elif route == '/v1/responses':
        field = 'input'
    content = packet.get(field)
    if field != 'messages' and isinstance(content, str) and content.strip():
        if content.startswith(note + '\n'):
            return None, 'preformatted'
        pos = _field(text, field) + 1
        addition = json.dumps(note + '\n', ensure_ascii=False)[1:-1]
    elif field != 'prompt' and isinstance(content, list):
        latest = next((i for i in reversed(range(len(content)))
                       if isinstance(content[i], dict) and content[i].get('role') == 'user'), None)
        if latest is None:
            return None, 'no_user'
        item = {'role': 'user', 'content': note}
        if latest and content[latest - 1] == item:
            return None, 'preformatted'
        pos = _WS.match(text, _field(text, field) + 1).end()
        for _ in range(latest):
            _, end = _DECODER.raw_decode(text, pos)
            pos = _WS.match(text, _WS.match(text, end).end() + 1).end()
        addition = json.dumps(item, separators=(',', ':'), ensure_ascii=False) + ','
    else:
        return None, 'no_user'
    return (text[:pos] + addition + text[pos:]).encode('utf-8'), None


# Only the side-channel parser has a per-frame buffer. The relay always passes the full bytes.
_OBSERVE_LIMIT = 2 * 1024 * 1024


class Observer:
    def __init__(self, content_type, publish):
        self.publish = publish
        self.stream = content_type in ('text/event-stream', 'application/x-ndjson', 'application/ndjson')
        self.pending = bytearray()
        self.skip = False
        self.counts = dict(input_tokens=None, output_tokens=None, code_blocks=0)
        self.fences = 0
        self.tail = ''
        self.error = False
        self.complete = not self.stream

    def _consume(self, block):
        if self.skip:
            return
        if len(self.pending) + len(block) > _OBSERVE_LIMIT:
            self.skip = True
            self.pending.clear()
        else:
            self.pending.extend(block)

    def feed(self, data):
        if not self.stream:
            self._consume(data)
            return
        offset = 0
        while (end := data.find(b'\n', offset)) != -1:
            self._consume(data[offset:end])
            self.finish()
            offset = end + 1
        self._consume(data[offset:])

    def finish(self):
        raw = bytes(self.pending).strip()
        self.pending.clear()
        self.skip = False
        if raw.startswith(b'data:'):
            raw = raw[5:].lstrip()
        if raw == b'[DONE]':
            self.complete = True
        if not raw.startswith(b'{'):
            return
        try:
            obj = json.loads(raw)
            previous = dict(self.counts)
            self._measure(obj)
            if previous != self.counts:
                self.publish(**self.counts)
        except (ValueError, TypeError, RecursionError, AttributeError):
            # A malformed or unrecognized provider frame cannot change the response.
            pass

    def _measure(self, frame):
        if not isinstance(frame, dict):
            return
        if frame.get('error') or frame.get('type') in ('response.failed', 'response.incomplete'):
            self.error = True
        if frame.get('done') is True or frame.get('type') == 'response.completed':
            self.complete = True
        usage = frame.get('usage') or {}
        if isinstance(frame.get('response'), dict):
            usage = frame['response'].get('usage') or usage
        if not isinstance(usage, dict):
            usage = {}
        for metric, key, native in (('input_tokens', 'prompt_tokens', 'prompt_eval_count'),
                                    ('output_tokens', 'completion_tokens', 'eval_count')):
            n = usage.get(key, usage.get(metric, frame.get(native)))
            if type(n) is int and n >= 0:
                self.counts[metric] = n
        text = frame.get('response')
        if isinstance(frame.get('message'), dict):
            text = frame['message'].get('content')
        elif frame.get('type') == 'response.output_text.delta':
            text = frame.get('delta')
        elif frame.get('choices'):
            choice = frame['choices'][0]
            if choice.get('finish_reason') is not None:
                self.complete = True
            text = (choice.get('delta') or choice.get('message') or {}).get('content')
        if isinstance(text, str) and text:
            combined = self.tail + text
            fence = '\x60' * 3
            self.fences += combined.count(fence)
            self.counts['code_blocks'] = (self.fences + 1) // 2
            self.tail = '\x60' * ((len(combined) - len(combined.rstrip('\x60'))) % 3)
