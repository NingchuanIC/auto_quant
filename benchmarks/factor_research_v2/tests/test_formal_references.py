import json

from jsonschema import Draft202012Validator
import numpy as np
import pandas as pd
import pytest

from benchmarks.factor_research_v2.artifacts import read_alpha20
from benchmarks.factor_research_v2.common import DIRECTORY, sha, write
from benchmarks.factor_research_v2.evaluation import formal_seed_candidate, recorded_seed_candidate
from benchmarks.factor_research_v2.formal_registration import terminal_sources
from benchmarks.factor_research_v2.references import formal_seed_factors as seed
from benchmarks.factor_research_v2.runner import load_tasks


def test_recorded_seed_selection_binds_first_implementation_to_evaluation():
    first = {'id': 'source:factor', 'role': 'original_seed', 'implementation_sha256': 'digest',
             'seed_version': 1, 'expression': '$close'}
    ledger = {'studies': [{'session_id': 'study', 'original_seed_specification': {'task_id': 'F001'},
                           'first_seed_implementation': first}]}
    original = {'name': 'Implementation', 'expression': '$close', 'lineage': first}
    derived = {'name': 'Original Seed', 'expression': '$close'}
    revision = {**original, 'lineage': {**first, 'seed_version': 2, 'role': 'seed_revision'}}
    batch = {'session_id': 'study', 'factors': [derived, revision, original]}
    assert recorded_seed_candidate([batch], ledger, 'F001') == (batch, original)
    assert recorded_seed_candidate([{**batch, 'factors': [derived, revision]}], ledger, 'F001') == (None, None)
    assert recorded_seed_candidate([{**batch, 'session_id': 'other'}], ledger, 'F001') == (None, None)


def panel(close, volume):
    index = pd.MultiIndex.from_product([pd.bdate_range('2020-01-01', periods=len(close)), ['SH600000']],
                                       names=['datetime', 'instrument'])
    return pd.DataFrame({'$close': close, '$open': close, '$high': close, '$low': close, '$volume': volume},
                        index=index, dtype=float)


def test_registered_formal_tasks_match_schema_and_reference_ids():
    tasks = load_tasks('tasks.jsonl')
    schema = json.loads((DIRECTORY / 'task_schema.json').read_text(encoding='utf8'))
    validator = Draft202012Validator(schema)
    assert [row['task_id'] for row in tasks] == [f'F{i:03d}' for i in range(1, 31)]
    assert {row['reference'] for row in tasks[:27]} == set(seed.REFERENCES)
    assert all(row['reference'] is None for row in tasks[27:])
    for row in tasks:
        validator.validate(row)


def test_full_windows_exact_lags_and_symbols():
    dates = np.arange(1, 100, dtype=float)
    for initial in (10, 15):
        quotes = panel(initial + dates, dates + 10)
        values = seed.calculate('F002', quotes)
        assert (values.iloc[:40] == 0).all()
        assert values.iloc[40] == pytest.approx(20 / (initial + 21) - 20 / (initial + 1))
    first = panel(10 + dates, dates)
    second = panel(15 + dates, dates).rename(index={'SH600000': 'SH600001'}, level='instrument')
    both = pd.concat([first, second]).sample(frac=1, random_state=42)
    actual = seed.calculate('F002', both)
    pd.testing.assert_series_equal(actual, pd.concat([seed.calculate('F002', first),
                                                      seed.calculate('F002', second)]).sort_index())
    first.iloc[32] = np.nan
    assert seed.calculate('F002', first).iloc[40] == 0


def test_division_correlation_and_downside_root_domains():
    entries = pd.Series([4., 8., 2., np.inf, 6.])
    denominators = pd.Series([2., 0., -1., 1., np.inf])
    pd.testing.assert_series_equal(seed.div(entries, denominators), pd.Series([2., np.nan, np.nan, np.nan, np.nan]))
    left = pd.Series([1., 2., 4., 3., np.nan])
    right = pd.Series([3., 6., 12., 9., 18.])
    expected = pd.Series([np.nan, np.nan, 1., 1., np.nan])
    pd.testing.assert_series_equal(seed.corr(left, right, 3), expected)
    assert seed.corr(left, pd.Series([1.] * 5), 3).isna().all()
    falling = panel(np.arange(81., 60., -1), np.ones(21))
    close = falling['$close'].to_numpy()
    daily = close[1:] / close[:-1] - 1
    assert seed.calculate('F009', falling).iloc[-1] == pytest.approx((close[-1] / close[0] - 1)
                                                                  / np.sqrt(np.mean(daily ** 2)))
    rising = panel(np.arange(61., 82.), np.ones(21))
    assert seed.calculate('F009', rising).iloc[-1] == 0


def test_missing_illiquidity_is_not_a_rolling_zero():
    close = np.arange(40., 90.)
    volume = np.arange(10., 60.)
    quotes = panel(close, volume)
    illiquidity = np.abs(close[1:] / close[:-1] - 1) / (close[1:] * volume[1:])
    expected = 1 - np.mean(illiquidity[-20:]) / np.mean(illiquidity[-40:-20])
    assert seed.calculate('F006', quotes).iloc[-1] == pytest.approx(expected)
    for invalid in (0, -1, np.nan, np.inf):
        quotes.loc[quotes.index[-4], '$volume'] = invalid
        assert seed.calculate('F006', quotes).iloc[-1] == 0


def test_conditional_inputs_and_sample_std():
    days = np.arange(31, dtype=float)
    down = 100 - days
    quotes = panel(down, np.full(len(days), np.nan))
    recent = down[-1] / down[-6] - 1
    daily = down[1:] / down[:-1] - 1
    assert seed.calculate('F019', quotes).iloc[-1] == pytest.approx(recent * np.std(daily[-20:], ddof=1))
    up = 100 + days
    quotes = panel(up, np.ones(len(days)))
    quotes.loc[quotes.index[-7], '$close'] = np.nan
    assert seed.calculate('F019', quotes).iloc[-1] == pytest.approx(1 - up[-1] / up[-6])
    quotes.loc[quotes.index[-21], '$close'] = np.nan
    assert seed.calculate('F019', quotes).iloc[-1] == 0


def test_native_control_correlations_and_special_missing_values():
    alpha20 = read_alpha20()
    assert sorted(set(alpha20) - {'VSTD5'})[:2] == ['CORD10', 'CORD5']
    assert alpha20['VSTD5'] == 'Std($volume, 5)/($volume+1e-12)'
    close = np.array([21, 22, 25, 21, 23, 22, 26, 30, 24, 32, 28, 35], dtype=np.float32)
    volume = np.array([31, 35, 39, 52, 20, 19, 24, 30, 34, 32, 23, 25], dtype=np.float32)
    quotes = panel(close, volume)
    for task, length in (('F023', 10), ('F024', 5)):
        ratios = close[1:] / close[:-1]
        log_volume = np.log(volume[1:] / volume[:-1] + np.float32(1))
        actual = seed.calculate(task, quotes)
        assert actual.iloc[-1] == pytest.approx(np.corrcoef(ratios[-length:], log_volume[-length:])[0, 1])
        assert np.isnan(actual.iloc[0])
        assert np.isnan(seed.calculate(task, panel(close, np.ones(len(close)))).iloc[-1])
        # A zero predecessor keeps the native log/division invalid instead of creating a valid zero.
        assert np.isnan(seed.calculate(task, panel(close[:3], [0, 2, 3])).iloc[-1])
    scaled = seed.calculate('F025', quotes)
    near = seed.calculate('F026', quotes)
    assert scaled.iloc[1] == pytest.approx(2 * np.std(volume[:2], ddof=1) / volume[1])
    assert near.iloc[1] == pytest.approx(scaled.iloc[1] / 2)
    assert np.isnan(near.iloc[0])
    long = panel(np.arange(1., 23.), np.arange(21., 43.))
    untouched = seed.calculate('F025', long).iloc[-1] / 2
    assert seed.calculate('F026', long).iloc[-1] == pytest.approx(untouched + 1e-6 * (22 / 2 - 1))
    long.loc[long.index[-8], '$close'] = np.nan
    assert seed.calculate('F026', long).iloc[-1] == untouched
    assert seed.calculate('F027', long).iloc[-8] == 0


def test_formal_seed_uses_explicit_original_and_leaves_ambiguous_ungraded():
    derived = {'factors': [{'name': 'Seed Factor Refined'}]}
    original = {'factors': [{'name': 'SeedFactor_Original'}, {'name': 'Liquidity'}]}
    assert formal_seed_candidate([derived, original], 'F001') == (original, original['factors'][0])
    assert formal_seed_candidate([derived], 'F001') == (None, None)
    assert formal_seed_candidate([{'factors': [{'name': 'F001'}, {'name': 'Seed'}]}], 'F001') == (None, None)


def test_formal_recovery_requires_complete_disjoint_real_receipts(tmp_path):
    original, recovered = (tmp_path / name for name in ('formal', 'recovery'))
    tasks = load_tasks('tasks.jsonl')[:2]
    launch = {'tasks': tasks, 'tasks_sha256': sha(tasks), 'methods': ['autoquant', 'rd_agent'],
              'split': 'formal', 'seed': 42, 'mock_llm': False}
    recovery = {**launch, 'tasks': tasks[1:], 'tasks_sha256': sha(tasks[1:])}

    def seed_batch(batch, manifest, chosen):
        batch.mkdir()
        write(batch / 'task_manifest.json', manifest)
        outcomes = {}
        for task in chosen:
            for method in launch['methods']:
                task_id = task['task_id']
                leaf = batch / 'methods' / method / task_id / 'seed-42'
                leaf.mkdir(parents=True)
                outcome = 'ERROR' if method == 'autoquant' else 'BUDGET_EXHAUSTED'
                write(leaf / 'launch_result.json', {'status': outcome})
                outcomes[f'{task_id}/{method}'] = outcome
        write(batch / 'pilot_status.json', outcomes)

    seed_batch(original, launch, tasks[:1])
    seed_batch(recovered, recovery, tasks[1:])
    source, evidence = terminal_sources(original, launch, [recovered])
    assert source['F001', 'autoquant'] == original and source['F002', 'rd_agent'] == recovered
    assert [item['terminal_runs'] for item in evidence] == [2, 2]
    with pytest.raises(ValueError, match='2/4'):
        terminal_sources(original, launch, [])
    write(recovered / 'task_manifest.json', {**recovery, 'seed': 43})
    with pytest.raises(ValueError, match='protocol differs'):
        terminal_sources(original, launch, [recovered])
