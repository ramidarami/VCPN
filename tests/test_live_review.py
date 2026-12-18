import json
import unittest

from vcpn.live_review import LiveReview


HEADER = """import math
def helper(a, /, b=1, *, unit):
    pass

def target(
    value):
"""
BASE = HEADER + '    pass\n'


class LiveReviewTest(unittest.TestCase):
    def test_chunk_boundaries_and_redaction(self):
        body = '    label = "secret \\" \\n 🧭"\n    return helper(valeu)\n'
        packet = json.dumps({'body': body})
        expected = [dict(line=4, kind='invalid_call', name='helper'),
                    dict(line=4, kind='unresolved_name', name='valeu')]
        for width in (1, 3, 17, len(packet)):
            review = LiveReview(BASE, 'target')
            marks = [m for i in range(0, len(packet), width)
                     for m in review.feed(packet[i:i+width])]
            self.assertEqual(marks, expected)
            self.assertEqual(review.finish(HEADER + body), expected)

    def test_marks_precede_completion_and_are_rechecked(self):
        review = LiveReview(BASE, 'target')
        self.assertEqual(review.feed('{"body": "    v = val'), [])
        self.assertEqual(review.feed('eu\\n')[0]['name'], 'valeu')
        self.assertEqual(review.finish(HEADER + '    return value'), [])

    def test_arity_and_scope(self):
        for call in ('helper(value)', 'helper(a=value, unit=1)', 'helper(value, 1, b=2, unit=3)',
                     'helper(value, unit=1, unknown=3)', 'helper(value, 1, 2, unit=1)'):
            marks = LiveReview(BASE, 'target').finish(HEADER + '    return ' + call)
            self.assertEqual(marks, [dict(line=3, kind='invalid_call', name='helper')])
        for code in ('helper(value, unit=1)', 'helper(*value)', 'helper(**value)',
                     'math.sqrt(value)', '[i for i in value]', 'len(value)'):
            self.assertEqual(LiveReview(BASE, 'target').finish(HEADER + '    return ' + code), [])
        shadow = HEADER + '    helper = value\n    return helper()'
        self.assertEqual(LiveReview(BASE, 'target').finish(shadow), [])

    def test_multiline_string_deferred_and_no_false_source_marks(self):
        body = '    value = """\n    secrets(name)\n    """\n    return valuue'
        review = LiveReview(BASE, 'target')
        self.assertEqual(review.feed(json.dumps({'body': body})), [])
        self.assertEqual(review.finish(HEADER + body),
                         [dict(line=6, kind='unresolved_name', name='valuue')])

    def test_unparseable_deferred(self):
        review = LiveReview(BASE, 'target')
        self.assertEqual(review.feed('{"body":"    return (impo'), [])
        self.assertEqual(review.finish(HEADER + '    return (impo'), [])
