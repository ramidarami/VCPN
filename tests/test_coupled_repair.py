import unittest

from vcpn import core, coupled_repair


class CoupledRepairTests(unittest.TestCase):
    source = {'flow.py':b'def writer():\n    return 0\n\n\ndef reader():\n    return 0\n'}
    data = {'name':'Test flow','plan': {'nodes': [
        {'id':'writer','file':'flow.py','symbol':'writer','goal':'Prepare a record.'},
        {'id':'reader','file':'flow.py','symbol':'reader','goal':'Use the prepared record.'},
    ]}}
    bindings = {'dev.test_writer':'writer','dev.test_reader':'reader'}

    def receipt(self,source,marks):
        return dict(revision=core.revision(source),checks={'methods':dict(zip(
            (*self.bindings,'dev.test_prior'),marks)),'subtests':{}})

    def test_bind_only_current_failed_targets_and_reject_scope_expansion(self):
        initial = self.receipt(self.source,'FPP')
        scope = coupled_repair._scope(self.data,self.source,initial,self.bindings)
        self.assertEqual(set(scope),{'writer'})
        with self.assertRaises(core.PatchError):
            coupled_repair.apply(self.source,scope,'{"bodies":{"reader":"    return 1"}}')
        with self.assertRaises(core.PatchError):
            coupled_repair.apply(self.source,scope,'{"bodies":{"writer":"    return 1","writer":"    return 2"}}')
        with self.assertRaises(core.VCPNError):
            coupled_repair.packet(self.data,{'flow.py':b''},initial,self.bindings,1)

    def test_same_file_group_retains_earlier_passes_and_retry_budget(self):
        initial = self.receipt(self.source,'FFP')
        calls = []
        def send(prompt,event):
            calls.append(event)
            return '{"bodies":{"writer":"    return 1","reader":"    return 1"}}' if len(calls)==1 else (
                '{"bodies":{"writer":"    return 2","reader":"    return 2"}}')
        def verify(source):
            marks = 'PPF' if b'return 1' in source['flow.py'] else 'PPP'
            return self.receipt(source,marks)
        changed,receipt,events = coupled_repair.repair(
            self.data,self.source,initial,self.bindings,send,verify)
        self.assertEqual([e['outcome'] for e in events],['REGRESSION','PASS'])
        self.assertEqual(calls[0]['revision'],calls[1]['revision'])
        self.assertEqual(changed['flow.py'].count(b'return 2'),2)
        self.assertEqual(set(receipt['checks']['methods'].values()),{'P'})
