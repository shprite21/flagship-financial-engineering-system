from __future__ import annotations

import json
from pathlib import Path
import shutil
import subprocess
import sys
import unittest

import numpy as np

from frontier import (CASH, MULTIPLIER, OPTION_FEE, SCENARIOS, _account, expected_shortfall,
                      hedge_target, replay, stock_terms, study)
from runtime_benchmark import benchmark, parity


class FrontierTests(unittest.TestCase):
    def test_nested_option_and_stock_book_by_hand(self):
        prices = [100.,102.,104.]
        model = [(5.,.4),(6.,.6),(8.,.8)]
        flow = [-1,1,0]
        scenario = SCENARIOS[0]
        out = replay(prices,model,flow,scenario,0,audit=True)
        buy, opening_fee, buy_slippage = stock_terms(102.,40,scenario)
        sell, closing_fee, sell_slippage = stock_terms(104.,-40,scenario)
        expected = CASH+(5.-6.)*MULTIPLIER-2*OPTION_FEE-40*buy-opening_fee+40*sell-closing_fee
        self.assertAlmostEqual(out['terminal_pnl'],expected-CASH,places=9)
        self.assertAlmostEqual(out['stock_cost'],opening_fee+closing_fee+buy_slippage+sell_slippage,places=9)
        self.assertEqual(out['option_cost'],.04)
        self.assertEqual(out['trace'],
                         [(0,0,'option',-1,True),(0,1,'stock',40,True),
                          (1,1,'option',1,True),(1,2,'stock',-40,True)])
        wider=replay(prices,model,flow,scenario,15,audit=True)
        self.assertEqual([x[3] for x in wider['trace'] if x[2]=='stock'],[25,-10])
        self.assertEqual(wider['trace'][-1],(2,2,'terminal-modeled-liquidation',-15,True))
        shifted=replay([100.,102.,200.],model,flow,scenario,0,audit=True)
        self.assertEqual([a for a in out['trace'] if a[1]<2],[a for a in shifted['trace'] if a[1]<2])
        self.assertNotEqual(shifted['terminal_pnl'],out['terminal_pnl'])

    def test_true_band_and_fractional_es(self):
        a=_account()
        a.contracts=-1
        self.assertIsNone(hedge_target(a,.15,15))
        self.assertIsNone(hedge_target(a,.399,40))
        self.assertEqual(hedge_target(a,.413,15),26)
        self.assertAlmostEqual(expected_shortfall([5,4,3,2,1],.3),(5+.5*4)/1.5)
        self.assertAlmostEqual(expected_shortfall([-1,-2,-3],.05),-1)
        np.testing.assert_allclose(expected_shortfall([[5,4,3,2,1],[1,2,3,4,5]],.3),[14/3,14/3])

    def test_common_fixture_and_point_frontier(self):
        result=study(paths=16,events=20,bootstraps=100)
        self.assertEqual(result,study(paths=16,events=20,bootstraps=100))
        a,b,c=result['scenarios']
        self.assertEqual(a['common_spot_tape_sha256'],b['common_spot_tape_sha256'])
        self.assertNotEqual(a['common_spot_tape_sha256'],c['common_spot_tape_sha256'])
        for case in (a,b,c):
            base,*rest=case['arms']
            self.assertTrue(all(x['difference']==0 and x['interval95']==[0.,0.]
                                for x in base['paired_vs_band_0'].values()))
            self.assertTrue(all(x['metrics']['option_cost']==base['metrics']['option_cost'] for x in rest))
            self.assertTrue(any(x['point_frontier'] for x in case['arms']))
            self.assertEqual(rest[-1]['metrics']['mean_stock_friction'],0.)
            self.assertEqual(rest[-1]['metrics']['stock_units'],0.)
        self.assertFalse(result['executions_authorized'])

    def test_cli_repeat_and_scope(self):
        args=[sys.executable,'-B',str(Path(__file__).with_name('frontier.py')),
              '--paths','16','--events','20','--bootstraps','100']
        first=subprocess.check_output(args)
        self.assertEqual(first,subprocess.check_output(args))
        self.assertIsNotNone(json.loads(first)['id'])


class BenchmarkTests(unittest.TestCase):
    def test_parity_fail_closed(self):
        value = [[0., 1., None, 3., 4., 5.]]
        self.assertEqual(parity(value,value,1)['gamma']['undefined_count'],1)
        for wrong in ([],[[0.,1.,2.,3.,4.,5.]],[[0.,1.,None,3.,4.,6.]],
                      [[0.,1.,None,3.,4.,float('inf')]]):
            with self.assertRaises(ValueError):
                parity(value,wrong,1)

    @unittest.skipUnless(shutil.which('g++') or shutil.which('clang++') or
                         __import__('importlib').util.find_spec('ziglang'),'native compiler required')
    def test_same_packet_and_native_outputs(self):
        row=benchmark(count=20,repeats=2,launches=2)
        self.assertEqual(row['parity']['gamma']['undefined_count'],4)
        self.assertEqual(row['rows'],20)
        for stage in row['stages'].values():
            self.assertGreater(stage['median_warm_compute_seconds'],0)
            self.assertGreater(stage['median_subprocess_wall_seconds'],0)
        self.assertEqual(row['stages']['python']['samples'][0]['input_bytes'],
                         row['stages']['cpp']['samples'][0]['input_bytes'])


if __name__=='__main__':
    unittest.main()
