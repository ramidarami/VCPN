"""Offline dispatch, evidence and integration contracts. No candidate code execution."""
import json
import unittest
from unittest.mock import patch, MagicMock
from test_navigation_candidate import Model, Fake, Navigation
from vcpn import cli, core, navigation, diagnostics, body, models, equalizer, repair
from vcpn.provenance import engine_digest

class CandidateTwo(unittest.TestCase):
    setUp = Navigation.setUp

    def test_distinct_profiles(self):
        groups=[['VERIFIED']*2,['PATCH_REJECTED']*2,['FUNCTIONAL_FAILURE']*2,[]]
        packets=set()
        for history in groups:
            stage=navigation.strategy(history,'Q4_K_M',{},None)
            prompt,_=navigation.packet(self.state.get(),self.node,self.state.snapshot(),None,None,stage,1)
            packets.add(prompt)
        self.assertEqual(len(packets),4)

    def test_engine_cli_and_handoff(self):
        args=cli.build_parser().parse_args(['run','--provider','ollama','--model','local',
            '--sandbox','hyperv','--verified-local-service'])
        model=Model(['    return x'])
        with patch.object(cli,'choose_verifier',return_value=Fake([(True,'PP','')])),patch.object(cli,'ollama_adapter',return_value=model):
            self.assertEqual(cli.execute(args,self.state),0)
        other=Model(['    return x'])
        other.identity=other.resume_identity='other'
        self.assertTrue(core.run(self.state,other,navigator=True,verifier=Fake([(True,'PP',''),(True,'PP','')])))
        events=self.state.events()
        self.assertTrue(any(e['kind']=='HANDOFF_RECHECK' for e in events))
        req=[e for e in events if e['kind']=='REQUEST']
        self.assertEqual(len(req),2)
        for event in req:
            self.assertEqual(event['engine_sha256'],engine_digest())
            self.assertEqual(event['request_mode'],'navigator')
        self.assertTrue(all(v['status']=='DONE' for v in self.state.get()['nodes'].values()))

    def test_repeated_request_stops_before_dispatch(self):
        model=Model(['    return x','    return x','    return str(x)'])
        real_packet=navigation.packet
        guided=[]
        def force_duplicate(*args, **kwargs):
            profile=args[5]
            if profile=='neutral': return guided[0]
            packet=real_packet(*args, **kwargs)
            if profile=='repair': guided.append(packet)
            return packet
        verifier=Fake([(False,'PF','fact_a'),(True,'PP','')])
        with patch.object(navigation,'packet',side_effect=force_duplicate):
            self.assertTrue(core.run(self.state,model,navigator=True,max_attempts=4,verifier=verifier))
        self.assertEqual(self.state.get()['calls'],3)
        self.assertEqual(len(model.prompts),3)
        events=self.state.events()
        self.assertEqual(sum(e['kind']=='DUPLICATE_PREVENTED' for e in events),1)
        transition=next(e for e in events if e.get('reason')=='DUPLICATE_REQUEST')
        self.assertEqual((transition['from'],transition['to'],transition['remaining_attempts']),
                         ('neutral','fresh',2))

    def test_advice_is_revision_bound_and_not_sliced(self):
        model=Model(['    return x','    return x+1','    return str(x)'])
        advisor=MagicMock(identity='different')
        advisor.complete_advice.return_value=(json.dumps({'advice':'x'*2000+'TAIL'}),(3,4))
        self.assertTrue(core.run(self.state,model,mode='E',max_calls=4,navigator=True,
            adviser=advisor,verifier=Fake([(False,'PF','fact_a'),(False,'FP','fact_b'),(True,'PP','')])))
        advised=advisor.complete_advice.call_args.args[0]
        self.assertIn('fact_a',advised)
        self.assertNotIn('fact_b',advised)
        self.assertNotIn('PRIVATE_',advised)
        self.assertIn('TAIL',model.prompts[-1])
        self.assertEqual(self.state.get()['stage2_calls'],1)

    def test_body_prefix_is_verified(self):
        mod='import os\ndef f(\n    a: int,\n): return a'
        orig=mod.split('\n',1)[1]
        new,rules=body.decode_body(json.dumps({'body':'import os\ndef f(a: int): return -a'}),orig,module=mod)
        self.assertEqual(rules,['imports','declaration'])
        self.assertEqual(new,'def f(\n    a: int,\n):\n    return -a\n')
        for changed in ('import sys\ndef f(a: int): return a','def f(b: int): return b','@other\ndef f(a: int): return a'):
            with self.assertRaises(core.PatchError):
                body.decode_body(json.dumps({'body':changed}),orig,module=mod)

    def test_no_expected_values_or_free_prose(self):
        trace='Arguments x=dict{v:list[int]}. Observed TypeError at function line 3. Last line 3, return type NoneType.'
        self.assertEqual(diagnostics.split_facts('VCPN_DIAG '+json.dumps([trace]))[0],[trace])
        self.assertFalse(diagnostics.split_facts('VCPN_DIAG ["Arguments use this answer"]')[0])
        retry=repair.plan_retry({},dict(x=''), 'FUNCTIONAL_FAILURE',targeted=True,
            visible_failures=[dict(function='f',args=['secret'],expected='secret',actual='secret')])
        self.assertNotIn('secret',str(retry.feedback))

    def test_no_byte_ceiling_or_output_cap_and_no_silent_length(self):
        model=models.LocalModel('ollama','http://127.0.0.1:11435','test',8192,seed=42)
        opener=model.opener=MagicMock()
        reply=opener.open.return_value.__enter__.return_value
        reply.read.return_value=b'{"message":{"content":"{}"},"done_reason":"stop"}'
        prompt=navigation.BodyPrompt('한글'*4000+'END')
        model.complete(prompt,self.node,1)
        payload=json.loads(opener.open.call_args.args[0].data)
        self.assertEqual(payload['messages'][-1]['content'],prompt)
        self.assertFalse(payload['truncate'])
        self.assertNotIn('num_predict',payload['options'])
        reply.read.return_value=b'{"done_reason":"length"}'
        with self.assertRaises(core.ContextBudgetError): model.complete(prompt,self.node,1)

    def test_infra_is_not_capability_evidence(self):
        model=Model(['    return x'])
        self.assertFalse(core.run(self.state,model,navigator=True,verifier=Fake([])))
        self.assertEqual(list(self.state.get()['observed_profiles'].values()),[[]])

    def test_matched_control_uses_full_body_but_no_guidance(self):
        model=Model(['    return x','    return str(x)'])
        fake=Fake([(False,'PF','private_marker'),(True,'PP','')])
        self.assertTrue(core.run(self.state,model,navigator=True,mode='A',control_retries=True,verifier=fake))
        self.assertIn('Make records with fields.',model.prompts[0])
        self.assertNotIn('private_marker',model.prompts[1])
        self.assertNotIn('[WHERE WE ARE]',model.prompts[1])
        self.assertTrue(all(e['profile']=='control' for e in self.state.events() if e['kind']=='REQUEST'))

del Navigation

