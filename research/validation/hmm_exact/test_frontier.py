"""Deterministic synthetic coverage of exact fee replay and Pareto criteria."""
from datetime import date,timedelta
import math
from pathlib import Path
import sys
import unittest

HERE = Path(__file__).resolve().parent
sys.path.insert(0,str(HERE))
from frontier import analyze_fee_grid, turnover_sharpe_frontier


class FrontierTests(unittest.TestCase):
    def test_pareto_tradeoff_ties_and_missing_metrics(self):
        keys = [
            ('A',2,.3), ('B',1,.3), ('C',4,.5), ('D',4,.5),
            ('E',4,.49),('cash',0,None),('missing',None,.8),
            ('invalid',1,math.inf),('low',.5,-.2)
        ]
        rows=turnover_sharpe_frontier([
            dict(arm_key=k,annual_turnover=t,net_sharpe=s,fee_bps=5,contract_id='paired')
            for k,t,s in keys
        ])
        got={x['arm_key']:x for x in rows}
        self.assertEqual([x['arm_key'] for x in rows if x['point_frontier']],['B','C','D','low'])
        self.assertEqual(got['A']['dominated_by'],['B'])
        self.assertEqual(got['E']['dominated_by'],['C','D'])
        self.assertEqual(got['cash']['status'],'unavailable_metrics')
        self.assertEqual(got['invalid']['net_sharpe'],None)
        self.assertFalse(got['cash']['point_frontier'])
        self.assertEqual(turnover_sharpe_frontier([]),[])

    def test_reject_mixed_fee_or_unmatched_design(self):
        original=dict(arm_key='a',annual_turnover=1,net_sharpe=2,fee_bps=5,contract_id='a')
        for edit in (dict(fee_bps=0),dict(contract_id='b'),dict(annual_turnover=-1)):
            with self.assertRaises(ValueError):
                turnover_sharpe_frontier([original,original | {'arm_key':'b'} | edit])


DATES = ('2021-01-04','2021-01-05','2021-01-06')


def _fixture(net_cagr, *, turnover=3, dates=DATES, contract_id='synthetic-comparable'):
    return dict(net_cagr=net_cagr, annual_turnover=turnover, net_sharpe=None,
                dates=dates, contract_id=contract_id)


class FeeGridTests(unittest.TestCase):
    def test_every_registered_cost_reexecutes_both_arms_and_exposes_nonmonotonicity(self):
        fees=[0,2,5,10,20]
        net=[.02,-.01,0.,.03,-.05]
        calls=[]
        def execute(key,fee):
            calls.append((key,fee))
            return _fixture(net[fees.index(fee)] if key=='hmm' else -.015) | {
                'executed_fee_bps':fee,'replay_id':f'{key}/{fee}'}
        out=analyze_fee_grid('hmm',fees,execute,baseline_key='static')
        self.assertEqual(calls,[(key,fee) for fee in fees for key in ('hmm','static')])
        self.assertEqual(out['dates'],list(DATES))
        absolute=out['absolute_break_even']
        self.assertEqual(absolute['status'],'exact_grid_zeros_and_sign_changes')
        self.assertEqual(absolute['exact_zero_bps'],[5])
        self.assertEqual([(x['lower_bps'],x['upper_bps'],x['direction']) for x in
                          absolute['adjacent_sign_change_brackets']],[(0,2,'above_to_below'),(10,20,'above_to_below')])
        self.assertEqual(absolute['adjacent_upward_steps'],[dict(lower_bps=2,upper_bps=5),
                                                            dict(lower_bps=5,upper_bps=10)])
        self.assertIsNone(absolute['interpolated_root_bps'])
        self.assertAlmostEqual(out['fee_rows'][2]['net_cagr_gap'],.015)
        self.assertEqual(out['relative_break_even']['objective'],'candidate_net_cagr_minus_matched_baseline_zero')

    def test_upward_crossing_and_no_missing_span_or_extrapolation(self):
        def run(values, turn=3):
            fees=list(range(len(values)))
            return analyze_fee_grid('x',fees,lambda _,f:_fixture(values[int(f)],turnover=turn))['absolute_break_even']
        self.assertEqual(run([.02,None,-.03])['status'],'unresolved_missing_grid_values')
        self.assertEqual(run([.02,None,-.03])['adjacent_sign_change_brackets'],[])
        self.assertEqual(run([.02,.01])['status'],'above_zero_on_registered_grid')
        self.assertEqual(run([-.02,-.01])['status'],'below_zero_on_registered_grid')
        self.assertEqual(run([None,None])['status'],'unavailable')
        self.assertEqual(run([0,0],0)['status'],'no_turnover')
        self.assertEqual(run([-.05,.03])['adjacent_sign_change_brackets'][0]['direction'],'below_to_above')
        self.assertTrue(all(v['interpolated_root_bps'] is None for v in (run([.02,.01]),run([-.02,.1]))))

    def test_sharpe_break_even_is_not_the_cagr_break_even(self):
        scores = {0: .2, 5: -.1, 10: -.2}
        out = analyze_fee_grid('active', list(scores), lambda arm, fee:
            _fixture(.02) | {'net_sharpe': scores[fee] if arm == 'active' else -.05},
            baseline_key='equal')
        self.assertEqual(out['absolute_break_even']['status'], 'above_zero_on_registered_grid')
        self.assertEqual(out['sharpe_break_even']['objective'], 'candidate_net_sharpe_zero')
        self.assertEqual(out['sharpe_break_even']['adjacent_sign_change_brackets'][0]['upper_bps'], 5)
        self.assertEqual(out['relative_sharpe_break_even']['objective'],
                         'candidate_net_sharpe_minus_matched_baseline_zero')
        self.assertIsNone(out['sharpe_break_even']['interpolated_root_bps'])

    def test_bad_registration_or_account_receipt_rejected(self):
        for fees in ([0],[2,0],[0,0],[0,-1],[0,math.nan],[False,5]):
            with self.assertRaises(ValueError):
                analyze_fee_grid('x',fees,lambda _,f:_fixture(f))
        with self.assertRaises(ValueError):
            analyze_fee_grid('x',[0,5],lambda _,f:_fixture(f,contract_id=f'contract_{f}'))
        with self.assertRaises(ValueError):
            analyze_fee_grid('x',[0,5],lambda _,f:_fixture(f,dates=DATES if f==0 else DATES[1:]))
        with self.assertRaises(ValueError):
            analyze_fee_grid('x',[0,5],lambda _,f:_fixture(f) | {'executed_fee_bps':0})
        with self.assertRaises(ValueError):
            analyze_fee_grid('x',[0,5],lambda _,f:_fixture(f) | {'replay_id':'same-run'})
        with self.assertRaises(ValueError):
            analyze_fee_grid('x',[0,5],lambda _,f:_fixture(f,dates=(DATES[0],DATES[1],DATES[1])))

    def test_real_account_uses_new_whole_share_sizes_at_each_fee(self):
        # Pure fixture; this is the product account with no real price data,
        # proving costs can change the next rebalance size and thus turnover.
        sys.path.insert(0,str(HERE.parents[2]/'apps'/'engine'))
        import numpy as np
        from qresearch.equity_account import AccountConfig,simulate_account

        t=list(range(36))
        dates=[date(2028,1,1)+timedelta(days=i) for i in t]
        prices=np.array([3.48+.012*((i%5)-2)+.004*i for i in t])[:,None]
        targets=np.array([[[.75 if i%2==0 else .15]] for i in t])
        qty_by_fee={}
        def replay(arm_key,fee):
            cfg=AccountConfig(initial_cash=2000,commission_bps=.4*fee,slippage_bps=.6*fee)
            run=simulate_account(prices,dates,targets,['fixture'],['fictional'],cfg)
            fills=[x for x in run['trades'] if x['accepted']]
            qty_by_fee[fee]=[x['quantity'] for x in fills]
            equity={r['date']:r['equity'] for r in run['equity']}
            lookup={x.isoformat():p for x,p in zip(dates,prices[:,0])}
            turnover=252*sum(abs(x['quantity'])*lookup[x['date']]/equity[x['signal_date']] for x in fills)/(len(dates)-1)
            return dict(contract_id='fictional-2000-base-frozen-targets',dates=dates[1:],
                        executed_fee_bps=fee,annual_turnover=turnover,
                        net_cagr=run['metrics']['annualized_return'],net_sharpe=run['metrics']['sharpe'])
        result=analyze_fee_grid('synthetic',[0,5,20,50],replay)
        self.assertEqual(list(qty_by_fee),[0,5,20,50])
        self.assertNotEqual(qty_by_fee[0],qty_by_fee[50])
        self.assertNotEqual(result['fee_rows'][0]['annual_turnover'],result['fee_rows'][-1]['annual_turnover'])
        self.assertEqual([r['executed_fee_bps'] for r in result['fee_rows']],[0,5,20,50])


if __name__ == '__main__':
    unittest.main()
