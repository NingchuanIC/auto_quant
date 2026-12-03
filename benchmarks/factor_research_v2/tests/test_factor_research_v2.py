"""Offline checks for factor research V2 before a paid pilot."""

from datetime import datetime, timezone
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest

from benchmarks.factor_research_v2.runner import load_tasks
from benchmarks.factor_research_v2.scoring import paired_arr, score
from benchmarks.factor_research_v2.candidate import validate_numeric
from benchmarks.factor_research_v2.prefix import compare
from benchmarks.factor_research_v2.references import seed_factors as seeds


def panel():
    n = np.arange(120, dtype=float)
    index = pd.MultiIndex.from_product([pd.bdate_range('2018-01-01', periods=len(n)), ['A', 'B']],
                                      names=['datetime', 'instrument'])
    prices = 100 + n + np.sin(n)
    down = prices.copy()
    down[-20:] *= 0.5
    volumes = 200 + n**2
    return pd.DataFrame({'$close': np.column_stack([prices, down]).ravel(),
                         '$volume': np.repeat(volumes, 2)}, index=index)


def test_seed_branches_prefix_and_invalid_denominator():
    quotes = panel()
    factor = seeds.calculate('D001', quotes)
    dates = quotes.index.unique('datetime')
    for symbol in ('A', 'B'):
        part = quotes.xs(symbol, level='instrument')
        close, volume = part['$close'].to_numpy(), part['$volume'].to_numpy()
        d = close[-1] / close[-61] - 1 - (volume[-20:].mean() / volume[-80:-60].mean() - 1)
        if symbol == 'A':
            expected = d * np.std(close[-20:] / close[-21:-1] - 1, ddof=1)
        else:
            expected = -d * volume[-5:].mean() / volume[-60:].mean()
        assert factor.loc[(dates[-1], symbol)] == pytest.approx(expected)
    assert factor.loc[dates[78]].eq(0).all()
    prefix = quotes.loc[:dates[99]]
    assert seeds.calculate('D001', prefix).equals(factor.reindex(prefix.index))
    quotes.loc[(dates[-61], 'A'), '$close'] = 0
    quotes.loc[(dates[-2], 'B'), '$volume'] = np.nan
    assert seeds.calculate('D001', quotes).loc[dates[-1]].eq(0).all()


def test_composite_and_duplicate_reference():
    quotes = panel()
    last_date = quotes.index[-1][0]
    assert seeds.calculate('D002', quotes).loc[last_date].ne(0).all()
    assert seeds.calculate('D003', quotes).iloc[:2].isna().all()
    flat = quotes.copy()
    flat['$close'] = 100
    assert seeds.calculate('D002', flat).eq(0).all()


def test_accuracy_and_investment_value_have_independent_receipts():
    quotes = panel()
    expected = seeds.calculate('D001', quotes)
    same = compare(expected, expected, atol=1e-8, rtol=1e-6)
    partial = compare(expected, expected.iloc[1:], atol=1e-8, rtol=1e-6)
    assert same['equivalent'] and not partial['equivalent']
    holdout = score({'ARR': 0.03}, {'ARR': 0.04}, {'ARR': 0.06}, status='COMPLETED',
                    selected_count=1, seed_accuracy=partial)
    assert holdout['final_minus_seed']['ARR'] == pytest.approx(0.02)
    assert not holdout['seed_accuracy']['equivalent'] and holdout['effective_discovery']
    row = dict(task_id='D001', random_seed=42, category='conditional_factors')
    results = [dict(row, method='autoquant', holdout=holdout), dict(row, method='rd_agent', holdout={})]
    assert paired_arr(results, 'autoquant', 'rd_agent')['mean_paired_delta_arr'] is None
    results[-1]['holdout'] = {'final_minus_alpha20': {'ARR': 0.01}}
    assert paired_arr(results, 'autoquant', 'rd_agent')['mean_paired_delta_arr'] == pytest.approx(0.02)


def test_frozen_development_tasks_and_native_candidate_contract():
    assert [task['task_id'] for task in load_tasks('development_tasks.jsonl')] == ['D001', 'D002', 'D003']
    validate_numeric("import pandas as pd\nx = pd.read_hdf('daily_pv.h5')\nx.to_hdf('result.h5', key='data')")
    for code in ("import os", "pd.read_hdf('unapproved.h5')", "x.apply('to_csv')", "f = pd.read_hdf",
                 "x.shift(-1)", "x.rolling(3, center=True)"):
        with pytest.raises(ValueError):
            validate_numeric(code)


def test_holdout_window_preserves_the_research_fit_periods():
    from app.cli.official_qlib import apply_independent_window, load_profile

    _, _, workflow = load_profile('rd_agent_common')
    segments = workflow['task']['dataset']['kwargs']['segments']
    training = segments['train'], segments['valid']
    with pytest.raises(ValueError):
        apply_independent_window(workflow, ('2019-01-01', '2019-12-31'))
    assert apply_independent_window(workflow, ('2025-01-01', '2025-12-31')) == ['2025-01-01', '2025-12-31']
    assert (segments['train'], segments['valid']) == training
    assert segments['test'] == ['2025-01-01', '2025-12-31']


def test_direct_controls_reuse_control_and_record_seed(tmp_path, monkeypatch):
    from benchmarks.factor_research_v2 import baselines as direct
    from benchmarks.factor_research_v2.common import read

    proposals = iter((
        {'decision': 'propose', 'expression': '$close/Ref($close,5)-1', 'reason': 'seed'},
        {'decision': 'propose', 'expression': '$close/Ref($close,20)-1', 'reason': 'variant'},
        {'decision': 'stop', 'expression': None, 'reason': 'evaluated variants'},
    ))

    async def fake_generate(self, request):
        return SimpleNamespace(response=next(proposals), input_tokens=10, output_tokens=5)

    calls = []

    def fake_backtest(provider, directory, expressions, seed, workers, threads):
        calls.append(directory.name)
        return {'ARR': {'control': 0.02, 'candidate-001': 0.05, 'candidate-002': 0.03}[directory.name]}

    monkeypatch.setattr(direct.DeepSeekProvider, 'generate', fake_generate)
    monkeypatch.setattr(direct, 'backtest', fake_backtest)
    task = dict(input='构造过去5日涨幅', allowed_fields=['close'])
    output = tmp_path / 'control'
    result = direct.run(output, 'deepseek_backtest', task, 'test-placeholder', provider=tmp_path,
                        started=datetime.now(timezone.utc).isoformat(), hours=0.5, model='deepseek-flash',
                        seed=42, workers=2, threads=12)
    assert result == 0 and calls == ['control', 'candidate-001', 'candidate-002']
    assert read(output / 'selection.json')['factor'] == read(output / 'seed.json')
    with pytest.raises(ValueError):
        direct.validate_reply({'decision': 'propose', 'expression': 'Ref($close,-1)', 'reason': 'future'}, ['close'])


def test_duplicate_selection_exports_without_changing_expression():
    from benchmarks.factor_research_v2.artifacts import alias_colliding_factors

    expression = 'Std($volume, 5) / ($volume + 1e-12)'
    factors = [{'name': 'VSTD5', 'expression': expression}, {'name': 'V2_SELECTED_001', 'expression': '$close'}]
    frozen = alias_colliding_factors({'factors': factors})['factors']
    assert frozen[0] == {'name': 'V2_SELECTED_001_', 'original_name': 'VSTD5', 'expression': expression}
    assert frozen[1] == factors[1] and factors[0]['name'] == 'VSTD5'


def test_export_can_preserve_a_verified_batch_before_technical_failure(tmp_path):
    from benchmarks.factor_research_v2.artifacts import aq_library
    from benchmarks.factor_research_v2.common import write

    write(tmp_path / 'summary.json', {
        'status': 'ERROR', 'initial': [], 'budget': {'completed_experiments_in_budget': 1,
                                                     'deadline_utc': '2026-12-03T02:00:00+00:00'},
        'best_experiment': {'in_budget': True, 'finished_at': '2026-12-03T01:45:00+00:00',
                            'experiment_id': 'accepted', 'baseline': [],
                            'factors': [{'factor_name': 'f', 'qlib_expression': '$close',
                                         'required_fields': ['$close']}],
                            'comparable': {'experiment': {'ARR': 0.05}}},
    })
    with pytest.raises(ValueError):
        aq_library(tmp_path)
    result = aq_library(tmp_path, allow_completed_before_error=True)
    assert result['selection'] == 'accepted' and result['factors'][0]['expression'] == '$close'


def test_fixed_selection_pool_reports_illegal_selections_and_opportunity_loss():
    from benchmarks.factor_research_v2.selection import load_pool, public_candidates, seeded_noise, summarize_selection
    from benchmarks.factor_research_v2.common import sha

    pool = load_pool()
    results = summarize_selection(pool, {
        'pool_sha256': sha(pool),
        'research_ic': {'C001': 0.02, 'C003': -0.01, 'C009': 0.999},
        'native_selections': {'autoquant': ['C001', 'C003', 'C009'], 'rd_agent': ['C004']},
        'alpha20_holdout': {'ARR': 0.03, 'IR': 0.25},
        'selected_library_holdout': {'autoquant': {'ARR': 0.05, 'IR': 0.45}},
        'individual_holdout_delta_arr': {'C001': 0.02, 'C002': 0.009, 'C003': -0.002},
    })['results']
    assert all(set(row) == {'candidate_id', 'input'} for row in public_candidates(pool))
    assert results['simple_ic']['selected'] == ['C001']
    assert results['accept_all']['invalid_rejection_rate'] == 1
    assert results['autoquant']['invalid_rejection_rate'] == 0.5
    assert results['autoquant']['duplicate_rejection_rate'] == 0.5
    assert results['rd_agent']['duplicate_rejection_rate'] == 1
    assert results['autoquant']['accepted_holdout_success_rate'] == 0.5
    assert results['autoquant']['holdout_delta_arr'] == pytest.approx(0.02)
    assert results['autoquant']['rejected_positive_individual_holdout_deltas'] == {'C002': 0.009}
    day = pd.Timestamp('2020-01-03')
    assert -1 <= seeded_noise(day, 'SH600000') < 1
    assert seeded_noise(day, 'SH600000') != seeded_noise(day, 'SH600001')
