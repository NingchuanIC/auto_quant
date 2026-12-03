"""Parity checks against Qlib's 0.9.7 native task_train and Recorders."""

import copy
import json
import pickle
import shutil
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest

from app.cli.__main__ import main
from app.cli.metrics import QLIB_KEYS
from app.cli.official_qlib import (
    FEATURE_SETS, PROFILES, apply_matrix, compare_contract, load_profile, matrix_for, run_split,
)
from app.integrations.qlib.official_data import inspect_dataset

BACKEND = Path(__file__).resolve().parents[1]
RTOL, ATOL = 1e-10, 1e-12


@pytest.fixture(scope='module')
def market_fixture(tmp_path_factory):
    root = tmp_path_factory.mktemp('official-market')
    days = pd.bdate_range('2019-07-01', periods=255)
    dates = days.strftime('%Y-%m-%d').tolist()
    for directory in ('calendars', 'instruments', 'features'):
        (root / directory).mkdir()
    (root / 'calendars/day.txt').write_text('\n'.join(dates) + '\n', encoding='utf-8')
    stocks = [f'SH600{i:03d}' for i in range(16)]
    membership = [f'{code}\t{dates[0]}\t{dates[-1]}\n' for code in stocks]
    membership[-1] = f'{stocks[-1]}\t{dates[24]}\t{dates[-1]}\n'
    (root / 'instruments/all.txt').write_text(''.join(membership), encoding='utf-8')
    membership[-2] = f'{stocks[-2]}\t{dates[0]}\t{dates[207]}\n'
    (root / 'instruments/csi300.txt').write_text(''.join(membership), encoding='utf-8')
    rng = np.random.default_rng(829)
    t = np.arange(len(days))
    for i, code in enumerate([*stocks, 'SH000300']):
        change = .014 * np.sin(t * (.06 + i * .008) + i) + rng.normal(0, .002, len(t))
        close = (10 + i * .7) * np.cumprod(1 + change)
        open_ = close * (1 + .003 * np.cos(t * .19 + i))
        arrays = {
            'close': close, 'open': open_, 'high': np.maximum(close, open_) * 1.005,
            'low': np.minimum(close, open_) * .995, 'vwap': (close + open_) / 2,
            'change': change, 'volume': 2e6 + 1e6 * np.sin(t * .13 + i), 'factor': np.ones(len(t)),
        }
        if code == stocks[0]:
            arrays['vwap'][189] = np.nan
        if code == stocks[1]:
            for array in arrays.values():
                array[226] = np.nan
        if code == stocks[2]:
            arrays['change'][222] = .1
        for field, array in arrays.items():
            path = root / 'features' / code.lower() / f'{field}.day.bin'
            path.parent.mkdir(exist_ok=True)
            np.r_[0, array].astype('<f4').tofile(path)
    return root, days, stocks


def fixture_workflow(name, dates):
    profile, _, workflow = load_profile(name)
    workflow['qlib_init']['kernels'] = 1
    task = workflow['task']
    segments = {
        'train': [dates[61], dates[159]], 'valid': [dates[160], dates[201]], 'test': [dates[202], dates[249]],
    }
    windows = {'start_time': segments['train'][0], 'end_time': segments['test'][1],
               'fit_start_time': segments['train'][0], 'fit_end_time': segments['train'][1]}
    workflow['data_handler_config'].update(windows)
    task['dataset']['kwargs']['handler']['kwargs'].update(windows)
    task['dataset']['kwargs']['segments'] = segments
    for config in (workflow['port_analysis_config'], task['record'][2]['kwargs']['config']):
        config['strategy']['kwargs'].update(topk=5, n_drop=2)
        config['backtest'].update(start_time=segments['test'][0], end_time=segments['test'][1])
    task['model']['kwargs'].update(seed=913, num_threads=1, num_boost_round=30, early_stopping_rounds=6)
    return profile, workflow


def copy_field_first(root, target_root):
    shutil.copytree(root / 'calendars', target_root / 'qlib_cn/calendars')
    shutil.copytree(root / 'instruments', target_root / 'qlib_cn/instruments')
    for path in (root / 'features').glob('*/*.day.bin'):
        target = target_root / 'features' / path.name.removesuffix('.bin') / f'{path.parent.name}.bin'
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(path, target)


def plan_for(name, market_fixture, output, *, capture=True):
    root, days, _ = market_fixture
    profile, workflow = fixture_workflow(name, days.strftime('%Y-%m-%d').tolist())
    dataset = inspect_dataset(root, workflow)
    assert dataset['ready'], dataset['errors']
    workflow['qlib_init']['provider_uri'] = str(root)
    output.mkdir()
    return {
        'profile': name, 'protocol_version': profile['protocol_version'],
        'qlib_version': profile['qlib_version'], 'workflow': workflow,
        'tracking': str(output / 'mlruns'), 'dataset': dataset, 'fixture': capture,
    }


def artifact(plan, run, filename):
    directory = Path(plan['tracking']) / run['experiment_id'] / run['recorder_id'] / 'artifacts'
    with (directory / filename).open('rb') as stream:
        return pickle.load(stream)


def numeric_frame(stage, left, right):
    assert left.index.equals(right.index), f'{stage} sample index'
    if isinstance(left, pd.Series):
        assert left.name == right.name and left.dtype == right.dtype, f'{stage} schema'
    else:
        assert left.columns.equals(right.columns), f'{stage} ordered columns'
        assert left.dtypes.equals(right.dtypes), f'{stage} dtypes'
    np.testing.assert_array_equal(left.isna(), right.isna(), err_msg=f'{stage} missingness')
    np.testing.assert_allclose(left, right, rtol=RTOL, atol=ATOL, err_msg=stage)


def assert_parity(native, split, native_load, split_load):
    a, b = native['dataset_receipt'], split['dataset_receipt']
    assert a['fields'] == b['fields'], 'Qlib loader expressions and feature order'
    for key in ('handler', 'infer_processors', 'learn_processors', 'process_type'):
        assert a[key] == b[key], f'DataHandler {key}'
    aa, bb = native_load('fixture_panels.pkl'), split_load('fixture_panels.pkl')
    for segment in ('train', 'valid', 'test'):
        for mode in ('raw', 'infer', 'learn'):
            key = f'{segment}/{mode}'
            for group in ('feature', 'label'):
                numeric_frame(f'{key}/{group}', aa[key][group], bb[key][group])
    assert native['model'] == split['model'], 'LightGBM actual params and best iteration'
    for path in ('pred.pkl', 'label.pkl', 'sig_analysis/ic.pkl', 'sig_analysis/ric.pkl'):
        numeric_frame(path, native_load(path), split_load(path))
    pos = 'portfolio_analysis/positions_normal_1day.pkl'
    positions_a, positions_b = native_load(pos), split_load(pos)
    assert list(positions_a) == list(positions_b), 'Portfolio position dates'
    for day in positions_a:
        left, right = positions_a[day].position, positions_b[day].position
        assert set(left) == set(right), f'Portfolio holdings {day}'
        for key in sorted(left):
            label = f'Portfolio position {day}/{key}'
            if isinstance(left[key], dict):
                assert left[key].keys() == right[key].keys(), label
                np.testing.assert_allclose(list(left[key].values()), [right[key][k] for k in left[key]],
                                           rtol=RTOL, atol=ATOL, err_msg=label)
            else:
                np.testing.assert_allclose(left[key], right[key], rtol=RTOL, atol=ATOL, err_msg=label)
    for path in ('portfolio_analysis/report_normal_1day.pkl', 'portfolio_analysis/port_analysis_1day.pkl'):
        numeric_frame(path, native_load(path), split_load(path))
    assert set(native['metrics']['values']) == set(split['metrics']['values']) == set(QLIB_KEYS)
    for key in QLIB_KEYS:
        np.testing.assert_allclose(native['metrics']['values'][key], split['metrics']['values'][key],
                                   rtol=RTOL, atol=ATOL, err_msg=key)


@pytest.mark.asyncio
@pytest.mark.parametrize('name,feature_count,processor,rate', [
    (PROFILES[0], 158, 'CSZScoreNorm', .2), (PROFILES[1], 360, 'CSRankNorm', .0421),
])
async def test_native_vs_autoquant(name, feature_count, processor, rate, market_fixture, tmp_path, monkeypatch):
    monkeypatch.delenv('DEEPSEEK_API_KEY', raising=False)
    native_plan = plan_for(name, market_fixture, tmp_path / 'native')
    plan_path = tmp_path / 'native/plan.json'
    plan_path.write_text(json.dumps(native_plan), encoding='utf-8')
    command = '''
import json
import sys
from pathlib import Path
from app.integrations.qlib.official_workflow import train
plan = json.loads(Path(sys.argv[1]).read_text(encoding='utf-8'))
Path(sys.argv[2]).write_text(json.dumps(train(plan), allow_nan=False), encoding='utf-8')
'''
    result_path = tmp_path / 'native/result.json'
    process = subprocess.run([sys.executable, '-X', 'utf8', '-c', command, str(plan_path), str(result_path)],
                             cwd=BACKEND, capture_output=True, encoding='utf-8', errors='replace', timeout=150)
    assert process.returncode == 0, process.stderr + process.stdout[-2500:]
    native = json.loads(result_path.read_text(encoding='utf-8'))
    split_plan = plan_for(name, market_fixture, tmp_path / 'split')
    split = await run_split(split_plan, tmp_path / 'split')

    def native_load(filename):
        return artifact(native_plan, native, filename)
    def split_load(filename):
        return artifact(split_plan, split, filename)

    assert_parity(native, split, native_load, split_load)
    receipt = split['dataset_receipt']
    assert len(receipt['fields']['feature']['columns']) == feature_count
    assert receipt['learn_processors'] == ['DropnaLabel', processor]
    assert receipt['infer_processors'] == [] and receipt['process_type'] == 'append'
    assert split['model']['qlib_params']['learning_rate'] == rate
    raw = split_load('fixture_panels.pkl')['test/raw']
    learned = split_load('fixture_panels.pkl')['test/learn']
    assert raw['feature'].isna().any().any() and raw['label'].isna().any().any()
    assert len(learned) < len(raw) and not learned['label'].isna().any().any()
    daily_ic = split_load('sig_analysis/ic.pkl')
    assert daily_ic.notna().sum() > 10
    report = split_load('portfolio_analysis/report_normal_1day.pkl')
    assert (report['cost'] > 0).sum() > 1
    from qlib.contrib.evaluate import risk_analysis

    excess = report['return'] - report['bench'] - report['cost']
    metrics = split['metrics']['values']
    assert metrics['ARR'] == pytest.approx(excess.mean() * 238, rel=RTOL, abs=ATOL)
    risk = risk_analysis(excess, freq='day', mode='sum')['risk']
    for key, name in zip(('ARR', 'IR', 'MDD'), ('annualized_return', 'information_ratio', 'max_drawdown')):
        assert metrics[key] == pytest.approx(risk[name], rel=RTOL, abs=ATOL)
    assert 'CR' not in metrics


def test_first_mismatch_reports_stage():
    left = pd.DataFrame({'factor_a': [1., np.nan]})
    right = pd.DataFrame({'factor_a': [1., 0.]})
    with pytest.raises(AssertionError, match='train/raw/feature missingness'):
        numeric_frame('train/raw/feature', left, right)


def test_pinned_cli_guards_and_dataset_readiness(market_fixture, tmp_path, capsys):
    profile, upstream, official = load_profile(PROFILES[0])
    assert profile['reference_commit'] == 'da920b7f954f48ab1bb64117c976710de198373e'
    assert b'&data_handler_config' in upstream
    kwargs = official['task']['model']['kwargs']
    assert kwargs['num_threads'] == 20 and 'seed' not in kwargs
    assert 'early_stopping_rounds' not in kwargs and 'num_boost_round' not in kwargs
    assert main(['evaluate', '--profile', PROFILES[0]]) == 1
    assert 'require --native-qlib or --official-pipeline' in capsys.readouterr().err
    assert main(['check-qlib-data', '--dataset-root', str(tmp_path)]) == 2
    assert not json.loads(capsys.readouterr().out)['ready']
    root, days, _ = market_fixture
    _, workflow = fixture_workflow(PROFILES[0], days.strftime('%Y-%m-%d').tolist())
    good = inspect_dataset(root, workflow)
    assert good['ready'] and good['market_instruments'] == 16 and good['exchange_instruments'] == 16
    assert good['fields']['vwap']['missing'] > 0 and not good['source_verified']
    flat = tmp_path / 'local'
    copy_field_first(root, flat)
    field_first = inspect_dataset(flat, workflow, source='user')
    assert field_first['ready'] and field_first['layout'] == 'field-first'
    assert field_first['sha256'] == good['sha256']
    path = flat / 'features/factor.day/sh600001.bin'
    factor = np.fromfile(path, dtype='<f4')
    factor[211] = 0
    factor.tofile(path)
    (flat / 'features/vwap.day/sh600000.bin').unlink()
    bad = inspect_dataset(flat, workflow)
    assert not bad['ready'] and bad['missing_files'][0].endswith('sh600000.bin')
    assert any('nonpositive adjustment factors' in error for error in bad['errors'])
    short = copy.deepcopy(workflow)
    short['data_handler_config'].update(start_time=str(days[10].date()), end_time=str(days[-1].date()))
    errors = inspect_dataset(root, short)['errors']
    assert any('preceding sessions' in error for error in errors)
    assert any('after the handler end' in error for error in errors)


def test_native_cli_with_field_first_and_upstream_recorder(market_fixture, tmp_path, monkeypatch):
    import yaml
    from app.cli import official_qlib

    monkeypatch.delenv('DEEPSEEK_API_KEY', raising=False)
    root, days, _ = market_fixture
    flat = tmp_path / 'local'
    copy_field_first(root, flat)
    original_loader = load_profile

    def fixture_profile(name):
        profile, source, _ = original_loader(name)
        _, workflow = fixture_workflow(name, days.strftime('%Y-%m-%d').tolist())
        return profile, source, workflow

    monkeypatch.setattr(official_qlib, 'load_profile', fixture_profile)
    out = tmp_path / 'native'
    assert main(['evaluate', '--profile', PROFILES[0], '--native-qlib', '--dataset-root', str(flat),
                 '--output-dir', str(out), '--seed', '271']) == 0
    saved = json.loads((out / 'result.json').read_text(encoding='utf-8'))
    assert saved['status'] == 'COMPLETED' and saved['mode'] == 'native'
    assert saved['dataset_receipt'] is None and set(saved['metrics']['values']) == set(QLIB_KEYS)
    assert saved['seed_override'] == saved['model']['qlib_params']['seed'] == 271
    assert (out / 'workflow.upstream.yaml').read_bytes() == original_loader(PROFILES[0])[1]
    effective = yaml.safe_load((out / 'workflow.effective.yaml').read_bytes())
    assert effective['qlib_init']['feature_provider']['kwargs']['backend']['class'] == 'FieldFirstFeatureStorage'
    assert effective['qlib_init']['exp_manager']['kwargs']['uri'] == (out / 'mlruns').as_uri()
    assert [record['class'] for record in effective['task']['record']] == ['SignalRecord', 'SigAnaRecord', 'PortAnaRecord']


@pytest.mark.asyncio
async def test_unified_factor_sources_and_control_receipts(market_fixture, tmp_path):
    from qlib.utils import init_instance_by_config
    from app.integrations.qlib.official_workflow import initialize

    _, days, stocks = market_fixture
    plan = plan_for(PROFILES[0], market_fixture, tmp_path / 'control', capture=False)
    control = await run_split(plan, tmp_path / 'control')
    initialize(plan)
    df = pd.DataFrame(
        {'generated_signal': np.sin(np.arange(len(days[70:]) * len(stocks[:-1])) * .37)},
        index=pd.MultiIndex.from_product([days[70:], stocks[:-1]], names=['datetime', 'instrument']),
    )
    matrix, meta = tmp_path / 'features.csv', tmp_path / 'factors.json'
    df.to_csv(matrix)
    digest = plan['dataset']['sha256']
    meta.write_text(json.dumps({'source': 'fixture', 'dataset_sha256': digest,
                                'factors': {'generated_signal': {}}}), encoding='utf-8')
    for name in FEATURE_SETS:
        workflow = copy.deepcopy(plan['workflow'])
        file_source = name in ('rd_agent_generated', 'autoquant_generated', 'alpha158_plus_autoquant',
                               'alpha20_plus_generated')
        args = SimpleNamespace(profile='rd_agent_common' if name == 'alpha20_plus_generated' else PROFILES[0],
                               factor_set=name, features=matrix if file_source else None,
                               factor_metadata=meta if file_source else None)
        selection, config = matrix_for(args, workflow, digest)
        assert selection == name
        if config:
            apply_matrix(workflow, config)
        if name == 'alpha158_plus_autoquant':
            output = tmp_path / 'combined'
            output.mkdir()
            combined = await run_split({**plan, 'workflow': workflow, 'tracking': str(output / 'mlruns')}, output)
            extended = lambda run: {**run, 'protocol_version': plan['protocol_version'], 'workflow_sha256': 'fixture',
                                    'dataset_sha256': digest, 'dependencies': {}, 'seed_override': 913}
            compare_contract(extended(control), extended(combined))
            receipt = combined['dataset_receipt']
            assert receipt['matrix_alignment']['missing_matrix_rows'] > 0
            assert 0 < receipt['matrix_alignment']['segments']['train']['factors']['generated_signal'] < 1
            assert receipt['fields']['feature']['columns'][-1] == 'generated_signal'
            changed = copy.deepcopy(extended(combined))
            changed['dataset_receipt']['samples']['valid']['learn']['label_sha256'] = 'different'
            with pytest.raises(ValueError, match='valid/learn/label_sha256'):
                compare_contract(extended(control), changed)
            continue
        dataset = init_instance_by_config(workflow['task']['dataset'])
        panel = dataset.prepare('test', col_set=['feature', 'label'], data_key='raw')
        assert panel['label'].notna().any().any()
        width = {'alpha158': 158, 'alpha360': 360, 'rd_agent_alpha20': 20, 'alpha20_plus_generated': 21}.get(name, 1)
        assert panel['feature'].shape[1] == width
