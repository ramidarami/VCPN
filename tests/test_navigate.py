"""Trusted offline fixtures: only the authored functions below may run locally."""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from vcpn import core, development, diagnostics, cli
from vcpn.local_verifier import LocalVerifier
from test_navigation_candidate import Model

API = 'def scale(x):\n'
TEST = '''import unittest
from sample import scale
class Cases(unittest.TestCase):
    def test_negative(self):
        self.assertEqual(scale(-19), -38, "NEVER_SEND_MESSAGE")
    def test_zero(self):
        self.assertEqual(scale(0), 0)
'''
NODE = dict(id='a',file='sample.py',symbol='scale',goal='Scale the input.',
            tests=['tests.test_dev.Cases'])
GOOD = '    return x * 2'
BAD = '    return x'


class TestNavigate(unittest.TestCase):
    def run_case(self, bodies, mode='D', test=TEST, start=False):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        root = Path(folder.name)
        (root/'sample.py').write_text(API+'    pass\n')
        (root/'tests').mkdir()
        (root/'tests/test_dev.py').write_text(test)
        state = core.State.init(root,{'nodes':[NODE]},name='Example')
        self.addCleanup(state.db.close)
        model = Model(bodies)
        ok = core.run(state,model,mode=mode,navigator=True,control_retries=mode=='A',
                      initial_navigation=start,development_feedback=True,verifier=LocalVerifier(),
                      max_attempts=len(bodies),verified_repair=mode=='D',
                      repair_policy='navigate' if mode=='D' else None)
        requests = [e for e in state.events() if e['kind']=='REQUEST']
        return ok, state, requests, model.prompts

    def test_equal_basic_reports_and_early_guidance(self):
        a,_,ar,ap = self.run_case([BAD, GOOD],mode='A')
        d,_,dr,dp = self.run_case([BAD, GOOD])
        self.assertTrue(a and d)
        self.assertEqual(ap[0],dp[0])
        self.assertNotEqual(ap[1],dp[1])
        self.assertEqual(ar[1]['development_reports'],dr[1]['development_reports'])
        for prompt in [ap[1],dp[1]]:
            self.assertIn('test_negative AssertionError assertEqual(int, int), left > right',prompt)
            for private in ['NEVER_SEND_MESSAGE','-38','-19','tests.test_dev']:
                self.assertNotIn(private,prompt)
        self.assertEqual(dr[1]['profile'],'locate')
        self.assertEqual(dr[1]['observation_revision'],dr[1]['edit_revision'])
        self.assertIn('Keep passing: test_zero',dp[1])
        self.assertIn('Source: return x',dp[1])

    def test_repeated_draft_switches_without_extra_calls(self):
        done,s,r,p = self.run_case([BAD,BAD,GOOD],start=True)
        self.assertTrue(done)
        self.assertIn('Current target: scale',p[0])
        self.assertEqual([e['profile'] for e in r],['control','locate','reconsider'])
        self.assertIn('different implementation',p[2])
        self.assertEqual(s.get()['calls'],3)
        self.assertEqual(r[2]['retained_revision'],r[1]['edit_revision'])
        self.assertFalse(any(e['kind']=='VERIFIED_REPAIR_TRIAL' for e in s.events()))

    def test_repeated_answer_removes_failed_draft_and_stale_locations(self):
        ok,s,r,p = self.run_case([BAD,BAD,GOOD],start=True)
        self.assertTrue(ok)
        self.assertTrue(r[2]['restart_from_committed'])
        self.assertEqual(r[2]['edit_revision'],r[0]['edit_revision'])
        self.assertIsNone(r[2]['observation_revision'])
        self.assertEqual(r[2]['development_reports'],[])
        self.assertNotIn('return x',p[2])
        self.assertNotIn('function line',p[2])
        self.assertIn('return x',p[1])
        self.assertIn('Scale the input.',p[2])

    def test_duplicate_names_never_appear_in_both_lists(self):
        from vcpn.navigation import active_check_names
        checks = {'methods':{'tests.test_dev.Cases.test_a':'F','tests.test_dev.Other.test_a':'P',
                             'tests.test_dev.Cases.test_b':'P','tests.test_dev.Other.test_c':'P'}}
        self.assertEqual(active_check_names(checks,NODE),(['test_a'],['test_b']))
        self.assertEqual(active_check_names(checks,{'tests':['tests.test_dev']}),(['test_a'],['test_b','test_c']))

    def test_fresh_after_tie_keeps_coverage_and_budget(self):
        ok,s,r,p = self.run_case([BAD,'    return x * 3','    return -38'])
        self.assertFalse(ok)
        self.assertEqual(len(r),3)
        self.assertTrue(r[2]['restart_from_committed'])
        self.assertEqual(r[2]['retained_revision'],r[1]['edit_revision'])
        self.assertNotIn('return x',p[2])
        self.assertNotIn('return -38',(s.root/'sample.py').read_text())
        self.assertEqual(s.get()['nodes']['a']['status'],'BLOCKED')

    def test_regression_does_not_contaminate_diagnosis(self):
        ok,_,req,p = self.run_case([BAD,'    return -38',GOOD])
        self.assertTrue(ok)
        self.assertEqual(req[2]['development_reports'],req[1]['development_reports'])
        self.assertNotIn('return -38',p[2])
        self.assertNotIn('test_zero AssertionError',p[2])
        self.assertIn('fixed check test_negative but broke check test_zero',p[2])
        self.assertEqual(req[2]['public_tradeoff']['retained_revision'],req[2]['edit_revision'])
        self.assertNotEqual(req[2]['public_tradeoff']['rejected_revision'],req[2]['edit_revision'])

    def test_realign_nonoverlapping_regions_and_abstain_on_overlap(self):
        from vcpn.repair_search import _merge_blocks
        base = ['def f(x):\n','    a = x + 1\n','    b = 2\n','    return a + b\n']
        left = [base[0],'    a = x\n','    a *= 2\n',*base[2:]]
        right = [*base[:2],'    b = 3\n',base[3]]
        merged, = _merge_blocks(base,left,right)
        self.assertEqual(merged[-1],''.join(left[:3]+right[2:]))
        other = [base[0],'    a = x - 1\n',*base[2:]]
        self.assertFalse(list(_merge_blocks(base,left,other)))

    def test_no_contrast_for_different_public_check_sets(self):
        from vcpn.navigation import contrast
        a='tests.test_dev.Cases.test_a'
        b='tests.test_dev.Cases.test_b'
        before=dict(revision='a',checks={'methods':{a:'P',b:'F'},'subtests':{}})
        after={'methods':{a:'F',b:'P'},'subtests':{}}
        self.assertIsNone(contrast(NODE,before,after,'a'))
        after['methods']['tests.Other.test_secret']='F'
        self.assertIsNone(contrast(NODE,before,after,'b'))

    def test_navigation_prerequisites_and_actual_callers(self):
        from vcpn.interfaces import orientation
        pred = dict(id='p',file='values.py',symbol='pair')
        node = dict(NODE,depends=['p'])
        data = {'plan':{'nodes':[pred,node,{'id':'c','symbol':'combine','file':'client.py','depends':['a']}]},
                'nodes':{'p':{'status':'DONE'}}}
        source = {'values.py':b'def pair():\n    return 1, 2\n',
                  'sample.py':b'def scale(x):\n    pass\n',
                  'tests/test_secret.py':b'from sample import scale\ndef hidden(): return scale(PRIVATE)',
                  'client.py':b'from sample import scale as f\ndef combine(n):\n    return f(n)\n'}
        index = orientation(data,node,source)
        self.assertIn('tuple of 2',index)
        self.assertIn('combine calls f(n)',index)
        self.assertNotIn('PRIVATE',index)
        data['nodes']['p']['status']='PENDING'
        self.assertNotIn('tuple of 2',orientation(data,node,source))

    def test_exception_works_without_instruction_positions(self):
        ok,_,_,p = self.run_case(['    return x / 0',GOOD])
        self.assertTrue(ok)
        self.assertIn('ZeroDivisionError',p[1])
        self.assertIn('function line 2',p[1])
        self.assertNotIn('NoneType',p[1])

    def test_restart_retains_selected_contracts_without_identifying_arguments(self):
        from vcpn.navigation import restart_targets
        method = NODE['tests'][0] + '.test_path'
        binding = dict(node='a',base='snapshot')
        record = dict(binding=binding,revision='trial',checks=dict(
            methods={method:'F',method+'2':'F','tests.other.test_not_selected':'F'},
            subtests={method+" (contract='unchanged')":'P',method+" (contract='affected')":'E',
                      method+"2 (contract='affected')":'P',method+" (data='private')":'F',
                      method+" (contract='skip')":'S',"tests.other.test_not_selected (contract='hidden')":'F'}))
        goal = restart_targets(record,binding,NODE,'trial')
        self.assertEqual(goal['contracts'],dict(failed=['affected'],passed=['unchanged']))

    def test_partial_verified_edit_keeps_budget_and_fresh_observation(self):
        ok,state,req,p = self.run_case(['    return math.floor(x)',GOOD])
        self.assertTrue(ok)
        self.assertEqual(len(req),2)
        event, = [e for e in state.events() if e['kind']=='REPAIR_RETRY_EVIDENCE']
        self.assertEqual(event['revision'],req[1]['edit_revision'])
        self.assertEqual(event['remaining_attempts'],1)
        self.assertIn('import math',p[1])
        self.assertIn('test_negative AssertionError',p[1])
        self.assertNotIn('NameError',p[1])
        self.assertFalse(any(e['kind']=='VERIFIED_REPAIR_ACCEPTED' for e in state.events()))

    def test_differing_component_never_exports_data_or_trusts_mutated_result(self):
        for expression,key in [('(a,b)',0),('[a,b]',0),("{'ab': a,'cd': b}",'ab')]:
            for mutate in ([False] if expression.startswith('(') else [False,True]):
                with self.subTest(expression=expression,mutate=mutate):
                    body = '    a = x\n    b = x + 1\n    return '+expression
                    flag = '        got['+repr(key)+'] = 9002\n' if mutate else ''
                    other = "{'ab': 9001,'cd': 2}" if isinstance(key,str) else expression.replace('a','9001').replace('b','2')
                    test = ('import unittest\nfrom sample import scale\nclass Cases(unittest.TestCase):\n'
                            '    def test_public(self):\n        got = scale(1)\n'+flag+
                            '        self.assertEqual('+other+', got)\n')
                    _,_,r,p = self.run_case([body,BAD],test=test)
                    self.assertEqual(len(r),2)
                    self.assertEqual('assigned at function line 2' in p[1],not mutate)
                    self.assertNotIn('9001',p[1])
                    self.assertNotIn('9002',p[1])

    def test_two_partial_drafts_require_a_full_recheck(self):
        test = '''import unittest
from sample import scale
class Cases(unittest.TestCase):
    def test_left(self):
        self.assertEqual(scale(-1), -2)
    def test_right(self):
        self.assertEqual(scale(1), 2)
'''
        a = '    if x > 0:\n        return x\n    return x * 2'
        b = '    if x > 0:\n        return x * 2\n    return x'
        ok,state,req,_ = self.run_case([a,b],test=test)
        self.assertTrue(ok)
        self.assertEqual(len(req),2)
        approved, = [e for e in state.events() if e['kind']=='VERIFIED_REPAIR_ACCEPTED']
        self.assertEqual(approved['rule'],'complementary_edits')
        self.assertEqual(approved['revision'],core.revision(state.snapshot()))
        # Both drafts also passed this check, but combining their changes violates it.
        interaction = test + '    def test_combined(self):\n        self.assertNotEqual(scale(2)-scale(-2),8)\n'
        ok,state,req,_ = self.run_case([a,b,BAD],test=interaction)
        self.assertFalse(ok)
        self.assertEqual(len(req),3)
        self.assertFalse(any(e['kind']=='VERIFIED_REPAIR_ACCEPTED' for e in state.events()))
        self.assertEqual((state.root/'sample.py').read_text(),API+'    pass\n')

    def test_reject_cross_revision_or_missing_check_merge(self):
        from vcpn.repair_search import _combine,Draft
        src={'sample.py':(API+'    a = 0\n    return a').encode()}
        binding={'base':core.revision(src)}
        a={'sample.py':src['sample.py'].replace(b'= 0',b'= 1')}
        b={'sample.py':src['sample.py'].replace(b'return a',b'return -a')}
        prior=dict(binding=binding,content=a['sample.py'].decode(),revision=core.revision(a),
                   checks={'methods':{'l':'P','r':'F'},'subtests':{}},facts=[])
        current=Draft(b,{'methods':{'l':'F','r':'P'},'subtests':{}},(),'log',1)
        def mix(record):
            return list(_combine(src,NODE,binding,record,current,16,True))
        self.assertEqual(len(mix(prior)),1)
        self.assertFalse(mix(dict(prior,revision='stale')))
        self.assertFalse(mix(dict(prior,binding={})))
        current.checks['methods']['l']='E'
        self.assertEqual(len(mix(prior)),1)
        current.checks['subtests']['other']='P'
        self.assertFalse(mix(prior))

    def test_subtest_error_is_distinct_from_wrong_result(self):
        test = '''import unittest
from sample import scale
class Cases(unittest.TestCase):
    def test_public(self):
        with self.subTest(contract='changed'):
            self.assertEqual(scale(-3), -6)
        with self.subTest(contract='stable'):
            self.assertEqual(scale(0), 0)
'''
        ok,_,req,p=self.run_case(['    return 1 / 0 if x else 0',BAD,GOOD],test=test)
        self.assertTrue(ok)
        self.assertTrue(req[2]['exception_to_assertion'])
        self.assertIn('Keep public contracts: stable',p[2])
        self.assertIn('Public contracts that failed: changed',p[2])
        self.assertNotIn('ZeroDivisionError',p[2])

    def test_project_alias_must_cover_every_observed_site(self):
        from vcpn.verified_repair import missing_import
        src={'sample.py':(API+'    if x:\n        return rounded(x)\n    return rounded(0)\n').encode(),
             'other.py':b'from math import floor as rounded\n'}
        def evidence(line):
            return dict(event='exception',type='NameError',operation='missing rounded',line=line)
        proof = [evidence(3),evidence(4)]
        self.assertIsNone(missing_import(src,NODE,proof))
        self.assertIsNone(missing_import(src,NODE,[*proof,evidence(2)],public=['other.py']))
        fix = missing_import(src,NODE,proof,public=['other.py'])
        self.assertIn('from math import floor as rounded',fix[1])
        src['other.py'] += b'rounded = None\n'
        self.assertIsNone(missing_import(src,NODE,proof,public=['other.py']))

    def test_private_operand_names_are_not_exported(self):
        import ast
        fact = diagnostics.exception_fact('TypeError',2,ast.parse('x+y').body[0].value,
                    "unsupported operand type(s) for +: 'PrivateThing' and 'int'")
        self.assertEqual(fact['operand_types'],[])
        self.assertFalse(diagnostics.valid_fact(dict(fact,operand_types=['PrivateThing'])))
        self.assertTrue(diagnostics.valid_fact(fact))

    def test_local_shadow_is_not_a_call_and_actual_consumer_is_quoted(self):
        from vcpn.interfaces import orientation
        d = {'plan':{'nodes':[NODE],'read_only_modules':['read.py']}}
        src = {'sample.py':(API+'    pass').encode(),'read.py':b'from sample import scale as f\n'
               b'def hidden(f,x): return f(x)\ndef use(x): return f(x)[0]\n'}
        header=orientation(d,NODE,src)
        self.assertIn('use calls f(x) / direct use: f(x)[0]',header)
        self.assertNotIn('hidden calls',header)
        src['sample.py']+=b'\nscale = other\ndef local(x): return scale(x)\n'
        self.assertNotIn('local calls',orientation(d,NODE,src))

    def test_unknown_summary_and_unselected_methods_do_not_escape(self):
        selected = {'tests.Public':['tests.Public.test_a']}
        checks = {'methods':{'tests.Public.test_a':'F','tests.Other.test_x':'E'}}
        spoof = 'VCPN_DEV {"tests.Public.test_a":[["AssertionError","assertEqual","str","str","SECRET"]],"tests.Other.test_x":[["ValueError"]]}'
        self.assertEqual(development.extract(spoof,checks,selected),[])
        self.assertFalse(diagnostics.valid_fact('Failing path exited at function line 2 with return type bool. '
                                              'Path split after function line 0: failing next 3, passing next 5.'))

    def test_trace_window_is_not_evidence_of_common_entry(self):
        ok,_,_,p=self.run_case(['    for n in range(160):\n        x += 0\n    return x',GOOD])
        self.assertTrue(ok)
        self.assertNotIn('Paths diverged after',p[1])

    def test_cli_explicit_policies(self):
        args = cli.build_parser().parse_args(['run','--repair-policy','navigate','--initial-navigation'])
        self.assertEqual(args.repair_policy,'navigate')
        self.assertTrue(args.initial_navigation)
        self.assertIsNone(args.max_output_tokens)
        self.assertIsNone(args.request_timeout)

    def test_restart_keeps_public_names_without_the_failed_draft(self):
        ok,_,r,p = self.run_case([BAD,BAD,GOOD],start=True)
        self.assertTrue(ok)
        self.assertEqual(r[2]['prior_public_checks'],dict(prior_revision=r[1]['edit_revision'],
                                                       failed=['test_negative'],passed=['test_zero']))
        self.assertIn('Previously failing public checks to address: test_negative',p[2])
        self.assertIn('Previously passing public checks to preserve: test_zero',p[2])
        self.assertIsNone(r[2]['observation_revision'])
        for text in ['return x','function line','NEVER_SEND_MESSAGE','assertEqual','tests.test_dev','-38','-19']:
            self.assertNotIn(text,p[2])

    def test_restart_filters_public_names_and_refuses_stale_history(self):
        from vcpn.navigation import restart_targets
        binding = {'node':'a','base':'a1'}
        receipt = {'binding':binding,'revision':'b1','checks':{'methods':{
            'tests.test_dev.Cases.test_a':'E','tests.test_dev.Cases.test_b':'P',
            'tests.test_dev.Cases.test_skipped':'S','tests.other.Other.test_hidden':'F'},
            'subtests':{'private':'F'}}}
        self.assertEqual(restart_targets(receipt,binding,NODE,'b1'),
                         dict(prior_revision='b1',failed=['test_a'],passed=['test_b']))
        for other,rev in [(binding,'b2'),(dict(binding,base='a2'),'b1')]:
            with self.assertRaises(core.VCPNError):
                restart_targets(receipt,other,NODE,rev)

    def test_reached_assertion_uses_new_observation_without_promotion(self):
        ok,_,r,p=self.run_case(['    return x if x >= 0 else 1 / 0',BAD,GOOD])
        self.assertTrue(ok)
        self.assertEqual(len(r),3)
        self.assertTrue(r[2]['exception_to_assertion'])
        self.assertNotIn('restart_from_committed',r[2])
        self.assertEqual(r[2]['profile'],'locate')
        self.assertEqual(r[2]['observation_revision'],r[2]['edit_revision'])
        self.assertNotEqual(r[2]['retained_revision'],r[2]['edit_revision'])
        self.assertIn('test_negative AssertionError',p[2])
        self.assertNotIn('ZeroDivisionError',p[2])

    def test_check_changes_need_the_same_ids_and_pass_floor(self):
        from vcpn.navigation import reached_assertion
        def receipt(a,b):
            return {'methods':{'f':a,'g':b},'subtests':{}}
        old=receipt('E','P')
        self.assertTrue(reached_assertion(receipt('F','P'),old))
        for adverse in [receipt('F','F'),receipt('S','P'),receipt('E','P'),
                        {'methods':{'other':'F','g':'P'},'subtests':{}}]:
            self.assertFalse(reached_assertion(adverse,old))

    def test_call_limit_preserves_unspent_attempts_in_both_arms(self):
        for mode in ('A','D'):
            with self.subTest(mode=mode), TemporaryDirectory() as folder:
                root=Path(folder)
                (root/'sample.py').write_text(API+'    pass\n')
                (root/'tests').mkdir()
                (root/'tests/test_dev.py').write_text(TEST)
                state=core.State.init(root,{'nodes':[NODE]},name='Budget')
                try:
                    model=Model([BAD,BAD,GOOD])
                    options=dict(mode=mode,verifier=LocalVerifier(),navigator=True,control_retries=mode=='A',
                                 verified_repair=mode=='D',repair_policy='navigate' if mode=='D' else None,
                                 max_attempts=3,development_feedback=True)
                    self.assertFalse(core.run_project(state,model,max_calls=1,**options))
                    self.assertEqual(state.get()['nodes']['a']['status'],'ACTIVE')
                    pause=[e for e in state.events() if e['kind']=='CALL_LIMIT_PAUSED']
                    self.assertEqual([e['remaining_attempts'] for e in pause],[2])
                    self.assertFalse(core.run_project(state,model,max_calls=1,**options))
                    self.assertEqual(state.get()['calls'],1)
                    self.assertTrue(core.run_project(state,model,max_calls=3,**options))
                    self.assertEqual(state.get()['calls'],3)
                finally:
                    state.db.close()
