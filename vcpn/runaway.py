"""Conservative early exit for a repeating code block in a streamed JSON body.

The minimum evidence below is not a generation budget. Nonrepeating code can
use the whole context. A positive is a reason to retry, never to accept a body.
"""
import io
import json
import tokenize


class RunawayGuard:
    """Consume the assistant's raw content deltas, not the enclosing SSE frames."""
    def __init__(self):
        self._prefix = '{"body":"'
        self._unicode = 0
        self._escaped = False
        self._encoded = []
        self._lines = []
        self._last = {}
        self._defer = {}
        self._offset = 0
        self._done = False

    def _cycle(self):
        lines = self._lines
        end = len(lines)
        # A short repeated suffix nominates a lag. Check the *entire* block
        # literally, including indentation. No hash alone can trigger a stop.
        edge = tuple(lines[-3:])
        prior = self._last.get(edge)
        self._last[edge] = end
        if prior is None or end < 32:
            return
        period = end - prior
        if period < 2 or end < 8 * period or lines[-period:] != lines[-2*period:-period]:
            return
        motif = lines[-period:]
        code = [s for s in motif if s.strip() and not s.lstrip().startswith('#')]
        if len(set(code)) < 2:
            return
        chars = len(''.join(''.join(code).split()))
        copies = max(8, (32+len(code)-1)//len(code), (512+chars-1)//chars)
        length = copies * period
        if end < length or lines[-length:] != motif * copies:
            return

        # Tokenize only on a confirmed repeated suffix. Do not treat literal
        # data, unfinished containers or comments as completed code statements.
        # On a long repeated data block avoid retokenizing every line.
        deferred = self._defer.get(period)
        self._defer[period] = end
        if deferred is not None and end - deferred <= period:
            return
        statements, named, control_flow = set(), False, False
        try:
            for t in tokenize.generate_tokens(io.StringIO('\n'.join(lines)+'\n').readline):
                if t.type == tokenize.ERRORTOKEN:
                    return
                if t.type == tokenize.NAME:
                    named = True
                    if t.start[0] > end-period and t.string in ('for','while','if','elif','try','match','return'):
                        control_flow = True
                if t.type == tokenize.NEWLINE:
                    if named and t.start[0] > end-period:
                        statements.add(lines[t.start[0]-1])
                    named = False
        except (tokenize.TokenError, SyntaxError, ValueError, OverflowError):
            return
        if len(statements) < 2:
            return
        # Straight-line code may be a deliberate unrolling. Require a second
        # complete evidence window before interrupting it.
        if not control_flow:
            if end < 2*length or lines[-2*length:-length] != lines[-length:]:
                self._defer.pop(period,None)
                return
            copies *= 2
            length *= 2
        return dict(period_lines=period, repeats=copies, matched_lines=length,
                    observed_chars=self._offset, observed_lines=end)

    def feed(self, delta):
        """Report the first high-confidence cycle, or None. Never execute code."""
        for c in delta:
            if self._done:
                break
            self._offset += 1
            if self._prefix:
                if c in ' \r\n\t':
                    continue
                if c != self._prefix[0]:
                    self._done = True
                self._prefix = self._prefix[1:]
                continue
            if not self._escaped and c == '"':
                self._done = True
                break
            self._encoded.append(c)
            if self._unicode:
                self._unicode -= 1
                if self._unicode or ''.join(self._encoded[-4:]).lower() != '000a':
                    continue
            elif not self._escaped:
                self._escaped = c == '\\'
                continue
            else:
                self._escaped = False
                if c != 'n':
                    self._unicode = 4 if c == 'u' else 0
                    continue
            try:
                line = json.loads('"' + ''.join(self._encoded) + '"')
            except ValueError:
                self._done = True
                break
            self._encoded.clear()
            self._lines.append(line.rstrip('\r\n'))
            case = self._cycle()
            if case:
                self._done = True
                return case
        return None
