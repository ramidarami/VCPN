"""Shared unittest entry point for the local and Hyper-V verifiers."""

UNITTEST_SCRIPT = '''import sys, unittest, json, importlib.util, importlib.machinery, ast
from pathlib import Path
sys.path.insert(0, '.')
ids=json.loads(sys.argv[1])
loader=unittest.TestLoader()
# Keep canonical tests.* identifiers across explicit loads and discovery.
# Namespace roots must not be shadowed by an unrelated installed tests package.
root=Path('tests').resolve()
if not root.is_dir(): sys.exit('Missing tests directory')
namespace=not (root/'__init__.py').is_file()
if namespace:
    spec=importlib.machinery.ModuleSpec('tests',loader=None,is_package=True)
    spec.submodule_search_locations=[str(root)]
    sys.modules['tests']=importlib.util.module_from_spec(spec)
suites=[]
if ids: suites.append(loader.loadTestsFromNames(ids))
if not ids or sys.argv[2]=='1':
    if namespace:
        # Conventional unittest test*.py modules, including nested namespaces.
        # Do not silently omit unsupported names or custom package load_tests.
        modules=[]
        for path in sorted(root.rglob('test*.py')):
            parts=path.relative_to(root).with_suffix('').parts
            if not all(part.isidentifier() for part in parts):
                sys.exit('Unsupported unittest module path: '+str(path.relative_to(root)))
            modules.append('tests.'+'.'.join(parts))
        for path in sorted(root.rglob('__init__.py')):
            # Namespace discovery does not promise package load_tests semantics.
            if any(isinstance(n,(ast.FunctionDef,ast.AsyncFunctionDef)) and n.name=='load_tests' for n in ast.parse(path.read_bytes()).body):
                sys.exit('Custom package load_tests requires an importable tests root')
        suites.append(loader.loadTestsFromNames(modules))
    else: suites.append(loader.discover('tests',top_level_dir='.'))
def flatten(suite):
    for item in suite:
        if isinstance(item,unittest.TestSuite): yield from flatten(item)
        else: yield item
seen=set(); combined=unittest.TestSuite()
for suite in suites:
    for case in flatten(suite):
        key=case.id()
        if key not in seen: seen.add(key); combined.addTest(case)
n=combined.countTestCases()
r=unittest.TextTestRunner(verbosity=1).run(combined)
sys.exit(0 if n and r.wasSuccessful() else 1)
'''


OBSERVATION_SCRIPT = UNITTEST_SCRIPT[:UNITTEST_SCRIPT.index('r=unittest.TextTestRunner')]
OBSERVATION_SCRIPT = OBSERVATION_SCRIPT.replace(
    'if ids: suites.append(loader.loadTestsFromNames(ids))',
    '''selected={}
for name in ids or ():
    isolate_loader=unittest.TestLoader()
    suite=isolate_loader.loadTestsFromName(name)
    selected[name]=[] if isolate_loader.errors else sorted({case.id() for case in suite_cases(suite)})
    suites.append(suite)''',
)
OBSERVATION_SCRIPT = OBSERVATION_SCRIPT.replace('suites=[]', '''def suite_cases(suite):
    for case in suite:
        if isinstance(case,unittest.TestSuite): yield from suite_cases(case)
        else: yield case
suites=[]''', 1)
OBSERVATION_SCRIPT += '''
class Receipt(unittest.TextTestResult):
    def __init__(self, *args):
        super().__init__(*args)
        self.methods=dict.fromkeys(seen,'N')
        self.subtests={}

    def addSuccess(self,test):
        super().addSuccess(test)
        if self.methods[test.id()]=='N': self.methods[test.id()]='P'

    def addFailure(self,test,err):
        super().addFailure(test,err)
        if test.id() in self.methods and self.methods[test.id()]!='E': self.methods[test.id()]='F'

    def addError(self,test,err):
        super().addError(test,err)
        if test.id() in self.methods: self.methods[test.id()]='E'

    def addSkip(self,test,reason):
        super().addSkip(test,reason)
        if test.id() in self.methods: self.methods[test.id()]='S'
        elif hasattr(test,'test_case'):
            if self.subtests.get(test.id()) not in ('F','E'): self.subtests[test.id()]='S'
            if self.methods[test.test_case.id()]=='N': self.methods[test.test_case.id()]='S'

    def addExpectedFailure(self,test,err):
        super().addExpectedFailure(test,err); self.methods[test.id()]='X'

    def addUnexpectedSuccess(self,test):
        super().addUnexpectedSuccess(test); self.methods[test.id()]='U'

    def addSubTest(self,test,subtest,err):
        super().addSubTest(test,subtest,err)
        # A subtest may fail before reaching any assertion. Repeated IDs must
        # never overwrite an observed exception or failure with a later pass.
        mark = 'P' if err is None else ('F' if issubclass(err[0],test.failureException) else 'E')
        rank = 'PSFE'
        previous = self.subtests.get(subtest.id(),'P')
        self.subtests[subtest.id()] = max(previous,mark,key=rank.index)
        if err is not None and self.methods[test.id()]!='E':
            self.methods[test.id()] = mark

r=unittest.TextTestRunner(verbosity=1,resultclass=Receipt).run(combined)
print(flush=True)  # keep receipt markers separate from unterminated output
print('VCPN_TEST_CHECKS '+json.dumps({'methods':r.methods,'subtests':r.subtests},
                                   separators=(',',':'),ensure_ascii=True),flush=True)
print('VCPN_TEST_SELECTIONS '+json.dumps(selected,separators=(',',':'),ensure_ascii=True),flush=True)
sys.exit(0 if n and r.wasSuccessful() else 1)
'''
