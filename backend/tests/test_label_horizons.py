import asyncio
import json
from types import SimpleNamespace

import pandas as pd
import pytest
from pydantic import ValidationError

from app.contracts.base import ExecutionContext
from app.integrations.qlib.evaluation import EvaluationError, QlibEvaluationBackend
from app.integrations.qlib.labels import label_description, label_expression, label_fingerprint, last_signal_day
from app.integrations.qlib.preparation import label_matches_horizon
from app.modules.preparation.contracts import PreparationSettings
from app.modules.preparation.settings import merge_experiment_settings
from app.research_v2.capabilities import inspect_dataset
from app.research_v2.contracts import TrainInput


def test_horizons_are_explicit_and_old_frozen_settings_keep_their_original_shape():
    settings = PreparationSettings()
    previous = settings.model_dump(mode='json')
    assert settings.label_horizon_days == 1 and 'label_horizon_days' not in previous
    assert TrainInput.model_validate({'settings': previous}).model_dump(mode='json') == {'settings': previous}
    for h in (1, 5):
        assert merge_experiment_settings(previous, {'label_horizon_days': h})['label_horizon_days'] == h
        assert label_matches_horizon(f'future_return_{h}d', label_description(h), h)
        assert label_matches_horizon('未来收益标签', label_expression(h), h)
        assert not label_matches_horizon(f'future_return_{h}d', label_description(h), 6 - h)
    assert label_matches_horizon('未来收益标签', '接下来一周的收益', 5)
    assert not label_matches_horizon('未来收益标签', '五日收益，还要同时检查20日收益', 5)
    assert not label_matches_horizon('未来收益标签', 't+1收盘至t+5收盘', 5)
    assert not label_matches_horizon('未来收益标签', '未来5日开盘到开盘的收益', 5)
    for invalid in (0, 3, 10, True, '5'):
        with pytest.raises(ValidationError):
            PreparationSettings(label_horizon_days=invalid)
    future = PreparationSettings(asset_type='future', market='main_dev')
    with pytest.raises(ValidationError, match='期货'):
        merge_experiment_settings(future.model_dump(mode='json'), {'label_horizon_days': 5})
    assert [o['label_horizon_days'] for o in inspect_dataset('stock')['label_options']] == [1, 5]
    assert [o['label_horizon_days'] for o in inspect_dataset('future')['label_options']] == [1]


def test_saved_five_day_return_alias_respects_horizon_and_price_timing():
    description = '未来 5 日收益标签，由未来收盘价派生，仅用于评价，不进入当前特征；按 t+1 收盘至 t+6 收盘计算。'
    assert label_matches_horizon('future_5d_return', description, 5)
    assert not label_matches_horizon('future_5d_return', '', 1)
    assert not label_matches_horizon('future_5d_return', description.replace('t+6', 't+5'), 5)
    assert not label_matches_horizon('past_5d_return', description, 5)


@pytest.mark.parametrize('horizon', [1, 5])
def test_native_qlib_label_on_known_prices_and_boundaries_of_all_three_splits(monkeypatch, horizon):
    from qlib.config import C
    from qlib.data.base import Feature
    from qlib.data.data import LocalExpressionProvider
    from qlib.data.ops import register_all_ops

    dates = pd.bdate_range('2024-01-05', periods=42)
    # Supply only prices. Qlib's own expression parser, Ref, arithmetic and slicing run unchanged.
    closes = pd.Series([float(100 + i * i) for i in range(len(dates))])
    monkeypatch.setattr(Feature, '_load_internal',
                        lambda _, instrument, start, end, freq: closes.loc[start:end])
    register_all_ops(C)
    expression = LocalExpressionProvider().get_expression_instance(label_expression(horizon))
    assert expression.get_extended_window_size() == (0, horizon + 1)
    labels = expression.load(f'SYNTH-H{horizon}', 0, len(dates) - 1, 'day')
    for start, end in ((0, 13), (14, 27), (28, 41)):
        stop = last_signal_day(dates[start:end + 1], horizon)
        i = dates.get_loc(stop)
        assert i + horizon + 1 == end
        for t in range(start, i + 1):
            assert labels[t] == pytest.approx(closes[t + 1 + horizon] / closes[t + 1] - 1)
        if i + 1 < len(labels):
            assert i + 1 + horizon + 1 > end
    with pytest.raises(ValueError):
        last_signal_day(dates[:horizon + 1], horizon)
    assert label_fingerprint(labels, 1) != label_fingerprint(labels, 5)
    assert label_fingerprint(labels, horizon) == label_fingerprint(labels.iloc[::-1], horizon)


@pytest.mark.parametrize('horizon', [1, 5])
def test_evaluation_reuses_trained_horizon_and_exports_matching_provenance(monkeypatch, horizon):
    from app.integrations.qlib import evaluation

    groups = [{'group': key, 'experiment_id': '1', 'recorder_id': key, 'artifacts': [], 'metrics': {}}
              for key in ('control', 'experiment')]
    settings = {'test_start': '2024-03-01', 'test_end': '2024-04-01', 'market': 'test250'}
    metadata = {'settings': settings}
    if horizon == 5:
        settings['label_horizon_days'] = 5
        metadata.update(label_expression=label_expression(5), sample_fingerprint='target5')
    experiment = SimpleNamespace(execution_status='COMPLETED', group_results=groups, training_metadata=metadata)
    inp = SimpleNamespace(experiment=experiment, evaluation_criteria={})
    ctx = ExecutionContext(run_id='r', iteration_id='i', correlation_id='c')

    class Process:
        returncode = 0

        def __init__(self):
            self.stdin = self
            self.stdout = self
            self.result = json.dumps({'kind': 'result', 'groups': groups, 'benchmark': 'b', 'config': {}}).encode()

        def write(self, raw):
            assert json.loads(raw)['settings'].get('label_horizon_days', 1) == horizon

        def close(self): pass

        async def drain(self): pass

        async def wait(self): return 0

        async def readline(self):
            data, self.result = self.result, b''
            return data

    async def spawn(*args, **kwargs): return Process()

    async def protect(_): pass

    monkeypatch.setattr(evaluation.asyncio, 'create_subprocess_exec', spawn)
    monkeypatch.setattr(evaluation, 'protect', protect)
    evaluator = QlibEvaluationBackend(None)
    result = asyncio.run(evaluator.execute(inp, ctx))
    assert result.metadata['label_horizon_days'] == horizon
    assert result.metadata['label_expression'] == label_expression(horizon)
    if horizon == 5:
        assert result.metadata['sample_fingerprint'] == 'target5'
        assert any('逐日换仓' in warning for warning in result.warnings)
        metadata['label_expression'] = label_expression(1)
        with pytest.raises(EvaluationError, match='标签'):
            asyncio.run(evaluator.execute(inp, ctx))
