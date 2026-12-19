"""Bounded research actions and immutable provenance within Q's existing store."""
from importlib.metadata import version
from pathlib import Path
import json
import platform
from functools import wraps
from threadpoolctl import threadpool_limits

from evidence.storage import digest
from .options import PricingConfig, pricing
from .replication import EuropeanTerms, replication
from .dynamic_replication import DynamicReplicationConfig, dynamic_replication
from .option_simulation import SimulationConfig, simulate
from .option_benchmark import BenchmarkConfig, benchmark
from .history import ImportConfig,ScenarioConfig,LabHistoryConfig,DownloadConfig,download_history,import_history,scenario,from_lab,load_history
from .risk_simulation import RiskConfig,simulate_risk
from .modeling import FrontierConfig,ForecastConfig,frontier,forecast
from .basket import BasketConfig,basket
from .regimes import RegimeConfig,regimes
from .entropy_regime import EntropyRegimeConfig, entropy_regime
from .allocation_study import AllocationConfig, allocation_study
from .coverage import CoverageConfig, coverage_study
from .tail_forecasts import TailForecastConfig, tail_forecast_study
from .tail_dependence import TailConfig, tail_study
from .term_structure import CurveConfig, curve_study
from .option_methods import MethodsConfig, option_methods
from .mc_benchmark import MCBenchmarkConfig, benchmark as mc_benchmark
from .option_book import BookConfig, HedgeConfig, option_book, hedge_study
from .processes import ProcessConfig, process_study
from .macro import MacroConfig, macro_vintages
from .macro_example import MacroExampleConfig, macro_release_example
from .market_panel import MarketPanelConfig, normalize_panel
from .portfolio_design import DesignConfig, portfolio_design
from .causal_signals import KalmanConfig, MacroAllocationConfig, kalman_compare, macro_allocation
from .factor_study import FactorConfig, factor_study
from .published_profitability import ProfitabilityConfig, profitability_study
from .econometrics import VolatilityConfig, volatility_study
from .dated_allocation import DatedAllocationConfig, dated_allocation
from .survivorship import SurvivorshipConfig, survivorship_lab
from .integrity import assess
from .membership import MembershipAuditConfig, membership_audit

ROOT = Path(__file__).parent


def deterministic(compute):
    @wraps(compute)
    def wrapped(*args,**kwargs):
        # The server and standalone replay must use the same BLAS/OpenMP reduction
        # order. A seed alone does not make multithreaded HMM fitting bit-exact.
        with threadpool_limits(limits=1):
            return compute(*args,**kwargs)
    return wrapped


HISTORY_ACTIONS = {'tail-forecast-comparison','dated-allocation','kalman-forecast','macro-allocation','tail-dependence','portfolio-design','multi-asset-risk','efficient-frontier','arima-forecast','basket-walk-forward',
                   'hmm-multi-strategy','allocation-study','var-coverage','factor-study','published-profitability','volatility-forecast'}

ACTIONS = {'allocation-study': (AllocationConfig, allocation_study), 'var-coverage': (CoverageConfig, coverage_study),
           'entropy-stoplight': (EntropyRegimeConfig, entropy_regime),
           'tail-forecast-comparison': (TailForecastConfig, tail_forecast_study),
           'dated-allocation': (DatedAllocationConfig, dated_allocation),
           'published-profitability': (ProfitabilityConfig, profitability_study),
           'survivorship-lab': (SurvivorshipConfig, survivorship_lab),
           'membership-audit': (MembershipAuditConfig, membership_audit),
           'kalman-forecast': (KalmanConfig, kalman_compare), 'macro-allocation': (MacroAllocationConfig, macro_allocation),
           'tail-dependence': (TailConfig, tail_study),
           'history-normalize': (MarketPanelConfig, normalize_panel), 'portfolio-design': (DesignConfig, portfolio_design),
           'option-book': (BookConfig, option_book), 'gamma-hedge': (HedgeConfig, hedge_study),
           'factor-study': (FactorConfig, factor_study), 'volatility-forecast': (VolatilityConfig, volatility_study),
           'macro-vintages': (MacroConfig, macro_vintages), 'stochastic-processes': (ProcessConfig, process_study),
           'macro-release-example': (MacroExampleConfig, macro_release_example),
           'bond-curve': (CurveConfig, curve_study), 'option-methods': (MethodsConfig, option_methods),
           'mc-pricing-benchmark': (MCBenchmarkConfig, mc_benchmark),
           'replication-lab': (EuropeanTerms, replication),
           'dynamic-replication-lab': (DynamicReplicationConfig, dynamic_replication),
           'options-pricing': (PricingConfig, pricing), 'options-simulation': (SimulationConfig, simulate),
           'options-benchmark': (BenchmarkConfig, benchmark),
           'history-import': (ImportConfig,import_history), 'history-scenario': (ScenarioConfig,scenario),
           'history-download': (DownloadConfig,download_history),
           'history-from-lab': (LabHistoryConfig,from_lab), 'multi-asset-risk':(RiskConfig,simulate_risk),
           'efficient-frontier':(FrontierConfig,frontier),'arima-forecast':(ForecastConfig,forecast),
           'basket-walk-forward':(BasketConfig,basket),'hmm-multi-strategy':(RegimeConfig,regimes)}
ACTIONS = {name:(schema,deterministic(compute)) for name,(schema,compute) in ACTIONS.items()}
SOURCE_FILES = {str(p.relative_to(ROOT)).replace('\\', '/'): p.read_text(encoding='utf-8')
                for p in sorted(ROOT.rglob('*')) if p.suffix in {'.py','.cpp','.hpp'}}
PROVENANCE = dict(python=platform.python_version(),numeric_threads=1,
                  dependencies={p: version(p) for p in ['numpy','pandas','pydantic','scipy','statsmodels','hmmlearn','scikit-learn','optuna','threadpoolctl','cvxpy','clarabel']},
                  source_hashes={name: digest(code.encode()) for name, code in SOURCE_FILES.items()},
                  source_repository=json.loads((ROOT/'source-manifest.json').read_text(encoding='utf-8')))


def catalog():
    return {name: dict(schema=schema.model_json_schema(), defaults=schema().model_dump())
            for name, (schema, _) in ACTIONS.items()}


def check_history_use(action, history):
    source = history.get('source', {})
    accounts = {'allocation-study','basket-walk-forward','hmm-multi-strategy','factor-study','published-profitability','macro-allocation'}
    forecasts = {'tail-forecast-comparison','arima-forecast','var-coverage','volatility-forecast','tail-dependence','kalman-forecast'}
    if action in accounts | forecasts and source.get('fixed_membership_eligible') is False:
        raise ValueError('This fixed-universe model cannot consume missing or changing membership')
    if action in accounts | forecasts and source.get('decision_time_eligible') is False:
        raise ValueError('Unavailable at decision time: ' + ', '.join(source['decision_time_limits']))
    if action in accounts and source.get('share_execution_eligible') is False:
        raise ValueError('Ineligible for whole-share execution: ' + ', '.join(source['share_execution_limits']))


def run(db, action, config, cancel, progress):
    # Capture source once when the service imports its calculation modules.
    # Editing disk files during a job cannot relabel already-loaded code.
    inputs={}
    if action in HISTORY_ACTIONS:
        history,frame=load_history(db,config.history_id)
        check_history_use(action,history)
        inputs['history']=history
        allocation=None
        if getattr(config,'source_result_id',''):
            saved=db.get(config.source_result_id,'quant_result')
            if not isinstance(saved.get('allocation'),dict):
                raise ValueError('Selected result does not contain a frozen portfolio allocation')
            allocation=saved['allocation'];inputs['allocation_source']=saved
        kwargs={'allocation':allocation} if action=='multi-asset-risk' else {}
        if action == 'macro-allocation':
            captured = db.get(config.macro_result_id, 'quant_result')
            if captured.get('action') != 'macro-vintages' or 'source' not in captured:
                raise ValueError('Choose a saved macro vintage result')
            inputs['macro_source'] = captured
            kwargs['archive'] = captured['source']
        result=ACTIONS[action][1](config,history,frame,cancel,progress,**kwargs)
    else:
        kwargs = {'folder': db.root/'cpp-build'} if action == 'options-benchmark' else {'db':db} if action=='history-from-lab' else {}
        if action == 'macro-vintages' and config.snapshot_id:
            captured = db.get(config.snapshot_id, 'quant_result')
            if captured.get('action') != action or 'source' not in captured:
                raise ValueError('Choose a saved macro vintage result')
            kwargs['frozen_source'] = captured['source']
        result = ACTIONS[action][1](config, cancel, progress, **kwargs)
    if cancel():
        raise InterruptedError()
    if action in HISTORY_ACTIONS or action.startswith('history-'):
        result['data_integrity'] = assess(inputs['history'] if action in HISTORY_ACTIONS else result)
    return db.put('quant_dataset' if action.startswith('history-') else 'quant_result', dict(**result, action=action, configuration=config.model_dump(),inputs=inputs,
                                     code=PROVENANCE, source_files=SOURCE_FILES))
