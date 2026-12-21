from pathlib import Path
import shutil
import tempfile
import unittest

from vcpn import agent, core, structural
from vcpn.structure_store import Reference
from vcpn.watch_store import Store


class CommercialContracts(unittest.TestCase):
    def test_python_allows_only_optional_keyword_extension(self):
        old=b'def price(n, *, floor=0): return max(n,floor)\n'
        contract=structural.Contract({'local.py':old},agent.DEFAULT)
        for body,expected in ((b'def price(n, *, floor=0, audit=False): return n\n','intact'),
                              (b'def price(n, *, floor=0, audit): return n\n','violation'),
                              (b'def price(n, *, floor=1, audit=False): return n\n','violation')):
            self.assertEqual(contract.compare({'local.py':body})['state'],expected)

    @unittest.skipUnless(shutil.which('node'),'Node.js required')
    def test_named_optional_types_and_trailing_options_preserve_real_breaks(self):
        for head in ('interface Opt {count: number}', 'type Opt = {count: number}'):
            before=head+'; export function amount({count}: Opt) {return count;}\n'
            approved=structural.Contract({'cost.ts':before.encode()},agent.DEFAULT)
            after=before.replace('number}', 'number; round?: boolean}').replace('{count}', '{count, round=false}')
            self.assertEqual(approved.compare({'cost.ts':after.encode()})['state'],'intact')
            self.assertEqual(approved.compare({'cost.ts':after.replace('round?:','round:').encode()})['state'],'violation')
        before='export function amount(count:number){return count;}\n'
        approved=structural.Contract({'cost.ts':before.encode()},agent.DEFAULT)
        self.assertEqual(approved.compare({'cost.ts':before.replace('count:number','count:number, round?: boolean').encode()})['state'],'intact')
        self.assertEqual(approved.compare({'cost.ts':before.replace('count:number','count:number, round: boolean').encode()})['state'],'violation')

    @unittest.skipUnless(shutil.which('node'),'Node.js required')
    def test_property_method_and_local_argument_advice_are_masked(self):
        head='export function send(bus, region, units) {const subtotal = units * 2; '
        for expr in ('region.rate','subtotal'):
            with self.subTest(expr=expr):
                stored=head+f'return bus.publish(units, {expr});}}'
                check=structural.Contract({'call.mjs':stored.encode()},agent.DEFAULT)
                notes=[]
                changed=stored.replace(f'publish(units, {expr})','publish(units, 123.45)')
                result=check.compare({'call.mjs':changed.encode()},js_advice=notes)
                self.assertEqual(result['state'],'intact')
                self.assertEqual([(n['code'],n['current_call']) for n in notes],[('argument_review','bus.publish(units, [literal])')])

    @unittest.skipUnless(shutil.which('node'),'Node.js required')
    def test_ts_symbol_restore_keeps_neighboring_edits_and_unicode(self):
        with tempfile.TemporaryDirectory() as directory:
            base=Path(directory).resolve()
            project=base/'project'
            project.mkdir()
            path=project/'cost.ts'
            before='// 🚚\r\nexport function cost(n:number, rate=2){return n*rate;}\r\nexport const count=4;\r\n'
            after=before.replace('rate=2','rate=3').replace('count=4','count=9')
            path.write_bytes(before.encode('utf-8-sig'))
            store=Store(project,base/'cache')
            ref=Reference(store)
            source=store.scan()
            ref.enable(source,core.revision(source),agent.DEFAULT)
            path.write_bytes(after.encode('utf-8-sig'))
            source=store.scan()
            ref=Reference(store)
            ref.inspect(source)
            self.assertEqual(ref.result['symbol_targets'],{'cost.ts':['cost']})
            ref.restore(source,'cost.ts',symbol='cost')
            self.assertEqual(path.read_bytes(),before.replace('count=4','count=9').encode('utf-8-sig'))
