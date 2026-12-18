"""In-memory Python fixtures only. No model call or generated-code execution."""
import io
import json
import unittest
from unittest.mock import Mock, patch

from vcpn import core
from vcpn.basalt import BasaltClient
from vcpn.runaway import RunawayGuard


BLOCK = ('    while backlog:\n        item = backlog.pop()\n'
         '        output.append(item.upper())\n        count += 1\n')


class GuardTests(unittest.TestCase):
    def test_raw_json_split_across_escapes_and_tokens(self):
        for newline in ('\\n', '\\u000a', '\\u000A'):
            text = json.dumps({'body': '    note = "quote and \\\\n and 띄"\n' + BLOCK * 10})
            text = text.replace('while backlog:\\n', 'while backlog:' + newline)
            expected = RunawayGuard().feed(text)
            self.assertEqual(expected['period_lines'], 4)
            self.assertEqual(expected['repeats'], 8)
            self.assertEqual(expected['matched_lines'], 32)
            for step in (1, 2, 7, 43):
                guard = RunawayGuard()
                data = [guard.feed(text[i:i+step]) for i in range(0, len(text), step)]
                self.assertEqual([x for x in data if x], [expected])

    def test_no_cutoff_on_normal_code_data_or_incomplete_tokens(self):
        varied = ''.join('    line_%s = value + %s\n' % (i, i) for i in range(6000))
        for body in (varied, BLOCK*7, '    values = [\n'+BLOCK*9,
                     '    note = """\n'+BLOCK*10+'    """\n',
                     '    "many lines of data"\n    "in a literal"\n'*40,
                     '    # a long helpful comment\n    # describing a decision\n'*40):
            with self.subTest(prefix=body[:24]):
                self.assertIsNone(RunawayGuard().feed(json.dumps({'body':body})))
        self.assertIsNone(RunawayGuard().feed(json.dumps({'comment': BLOCK*10})))

    def test_unrolled_straight_line_block_needs_confirmation(self):
        block = '    carry = (carry + offset) % limit\n    ledger.append(carry)\n'
        self.assertIsNone(RunawayGuard().feed(json.dumps({'body':block*16+'    return ledger\n'})))
        alarm = RunawayGuard().feed(json.dumps({'body':block*40}))
        self.assertEqual(alarm['matched_lines'],64)


def sse(text='', finish=None, identity='run'):
    choice = dict(index=0, delta={'content':text} if not finish else {}, finish_reason=finish)
    data = dict(model='local', id=identity, choices=[choice])
    if finish:
        data.update(usage=dict(prompt_tokens=80,completion_tokens=42),
                    timings=dict(prompt_ms=.01,predicted_ms=.02))
    return b'data: '+json.dumps(data, ensure_ascii=False).encode()+b'\n\n'


DONE = b'data: [DONE]\n\n'


class Response(io.BytesIO):
    def close(self):
        self.unread = len(self.getvalue()) - self.tell()
        super().close()


class BasaltStreamTests(unittest.TestCase):
    def client(self, data, guard=True):
        engine = dict(max_context=32768,commit='test',quant='unit',kv='int8',gpus='one')
        info = patch.object(BasaltClient, '_info', return_value=engine)
        info.start()
        self.addCleanup(info.stop)
        self.logs = []
        client = BasaltClient('http://127.0.0.1:1245', 'local', None, 42, weights='e'*64,
                              audit=lambda k,r: self.logs.append((k,r)))
        self.response = Response(data)
        client.opener.open = Mock(side_effect=[io.BytesIO(b'{"input_tokens":80}'),self.response])
        if guard:
            client.guard_repetition = True
        return client

    def test_completed_stream_preserves_usage_and_raw_content(self):
        text = '{"body":"    return 42"}'
        client = self.client(b': keep-alive\n\n'+sse()+sse(text[:8])+sse(text[8:])+sse(finish='stop')+DONE)
        self.assertEqual(client.complete('source',{},1), (text,(80,42)))
        self.assertEqual(client.last_metrics['eval_ns'],20000)
        self.assertTrue(self.logs[0][1]['packet']['stream'])
        self.assertEqual(self.logs[0][1]['packet']['max_tokens'],32768-8-80)
        self.assertEqual(self.logs[1][1]['choices'][0]['message']['content'],text)
        self.assertTrue(self.response.closed)

    def test_cancel_closes_before_reading_trailer_and_keeps_known_cost(self):
        text = json.dumps({'body':BLOCK*8})[:-2]
        tail = sse('additional text')+sse(finish='stop')+DONE
        client = self.client(sse(text[:12])+sse(text[12:])+tail)
        with patch('vcpn.basalt.monotonic_ns',side_effect=[100,500]):
            with self.assertRaises(core.RepeatedGeneration) as caught:
                client.complete('source',{},1)
        self.assertTrue(self.response.closed)
        self.assertEqual(self.response.unread,len(b'\n'+tail))  # SSE blank separator is unread
        metrics = caught.exception.incomplete_metrics
        self.assertIsNone(client.last_metrics)
        self.assertEqual(metrics['input_tokens'],80)
        self.assertIsNone(metrics['output_tokens'])
        self.assertIsNone(metrics['eval_ns'])
        self.assertEqual(metrics['wall_ns'],400)
        self.assertEqual(metrics['response_sha256'],core.digest(text))
        self.assertEqual(metrics['repetition']['period_lines'],4)
        self.assertEqual(self.logs[1][1]['choices'][0]['finish_reason'],'repetition')
        self.assertEqual(self.logs[1][1]['choices'][0]['message']['content'],text)

    def test_physical_limit_also_preserves_actual_counts(self):
        for stream in (True,False):
            text = '{"body":"    return'
            full = dict(choices=[dict(message=dict(content=text),finish_reason='length')],
                        usage=dict(prompt_tokens=80,completion_tokens=42),
                        timings=dict(prompt_ms=.01,predicted_ms=.02))
            data = sse(text)+sse(finish='length')+DONE if stream else json.dumps(full).encode()
            client = self.client(data,guard=stream)
            with self.assertRaises(core.ContextBudgetError) as caught:
                client.complete('source',{},1)
            metrics = caught.exception.incomplete_metrics
            self.assertEqual(self.logs[0][1]['packet']['stream'],stream)
            self.assertEqual(metrics['input_tokens'],80)
            self.assertEqual(metrics['output_tokens'],42)
            self.assertEqual(metrics['response_sha256'],core.digest(text))
            self.assertEqual(metrics['eval_ns'],20000)

    def test_malformed_or_mixed_stream_never_returns_a_draft(self):
        for data in (sse()+DONE,sse()+sse(finish='stop'), sse()+sse(identity='another'),
                     sse()+b'data: {\n\n', sse()+sse(finish='stop')+sse()+DONE):
            with self.assertRaises(core.VCPNError):
                self.client(data).complete('source',{},1)
            self.assertTrue(self.response.closed)
