"""Transport-only tests. No loaded models or generated programs."""
import io
import json
import unittest
from unittest.mock import Mock

from vcpn.core import ContextBudgetError, VCPNError
from vcpn.models import LocalModel


def frame(content='', done=False, **values):
    return json.dumps({'done': done, 'message': {'content': content}, **values},
                      ensure_ascii=False).encode() + b'\n'


class StreamTransportTests(unittest.TestCase):
    def setUp(self):
        self.model = LocalModel('ollama', 'http://127.0.0.1:1', 'test',
                                context=32768, seed=42, think=False)
        self.model.opener = Mock()
        self.seen = []
        self.model.stream_observer = self.seen.append

    def respond(self, body):
        self.model.opener.open.return_value = io.BytesIO(body)

    def packet(self):
        return json.loads(self.model.opener.open.call_args.args[0].data)

    def test_incremental_content_and_terminal_metrics(self):
        pieces = ['{"bo', 'dy":"    ', '한글', '\\n', '"}']
        wire = b''.join(frame(piece) for piece in pieces[:-1])
        wire += frame(pieces[-1], True, done_reason='stop', prompt_eval_count=18,
                      eval_count=7, load_duration=1, prompt_eval_duration=2,
                      eval_duration=3, total_duration=6)
        self.respond(wire)
        response = self.model.opener.open.return_value
        positions = []
        def observe(piece):
            positions.append(response.tell())
            self.seen.append(piece)
        self.model.stream_observer = observe
        text, counts = self.model.complete('sample', {}, 1)
        self.assertEqual(self.seen, pieces)
        self.assertLess(positions[0], len(wire))
        self.assertEqual(text, ''.join(pieces))
        self.assertEqual(counts, (18, 7))
        self.assertEqual([self.model.last_metrics[k] for k in
                          ('load_ns', 'prompt_eval_ns', 'eval_ns', 'total_ns')], [1, 2, 3, 6])
        payload = self.packet()
        self.assertTrue(payload['stream'])
        self.assertFalse(payload['truncate'])
        self.assertFalse(payload['think'])
        self.assertEqual(payload['options'], {'seed': 42, 'num_ctx': 32768, 'temperature': 0})

    def test_never_accept_partial_or_failed_response(self):
        for wire in (b'', frame('ok'), frame('', True), frame('x') + b'{"error":"private"}\n',
                     frame('x') + b'{bad', frame('x', True) + frame('late'),
                     frame('x', True, done_reason='cancelled'), frame(2, True),
                     frame('ok', 1),frame('x') + frame('', True, error='private')):
            with self.subTest(wire=wire):
                self.respond(wire)
                with self.assertRaises(VCPNError) as raised:
                    self.model.complete('sample', {}, 1)
                self.assertNotIn('private', str(raised.exception))
                self.assertIsNone(self.model.last_metrics)
        self.respond(frame('x', True, done_reason='length'))
        with self.assertRaises(ContextBudgetError):
            self.model.complete_measured('sample')

    def test_observer_failure_aborts_without_silent_retry(self):
        self.respond(frame('x') + frame('', True))
        self.model.stream_observer = Mock(side_effect=RuntimeError('review error'))
        with self.assertRaises(RuntimeError):
            self.model.complete_measured('sample')
        self.model.opener.open.assert_called_once()
        self.assertTrue(self.model.opener.open.return_value.closed)

    def test_advice_is_not_streamed(self):
        self.respond(frame('hello', True))
        self.assertEqual(self.model.complete_measured('sample', advice=True).text, 'hello')
        self.assertFalse(self.packet()['stream'])
        self.assertEqual(self.seen, [])
