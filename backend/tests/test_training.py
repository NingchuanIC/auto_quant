import asyncio
import pytest
from app.integrations.qlib.expressions import compile_expression, validate_expression, UnsafeExpression
from app.integrations.qlib.experiment import QlibExperimentBackend, ExperimentError, ExperimentCancelled
from app.contracts.base import ExecutionContext
from app.contracts.research import ExperimentInput, PreparationOutput
from app.modules.hypothesis import HypothesisInput, MockHypothesis
from app.core.events import InMemoryEventBus

def test_expression_allowlist():
    assert validate_expression('$close / Ref($close, 10) - 1')
    for expression in ['Ref($close, -1)', '__import__(1)', '$close.__class__', 'Ref($close, 0)', 'Mean($close, 100000)', '$unknown + 1']:
        with pytest.raises(UnsafeExpression): validate_expression(expression)

@pytest.mark.asyncio
async def test_custom_python_is_not_executed():
    ctx = ExecutionContext(run_id='r', iteration_id='1', correlation_id='c')
    h = await MockHypothesis().execute(HypothesisInput(research_request='x', iteration_id='1'), ctx)
    factor = h.factor_specifications[0].model_copy(update={'implementation_type':'CUSTOM_PYTHON','qlib_expression':None})
    prep = PreparationOutput(factor_names=[], required_data=[], notes=[], status='READY')
    with pytest.raises(ExperimentError, match='Qlib'):
        await QlibExperimentBackend(InMemoryEventBus()).execute(ExperimentInput(preparation=prep, factor_specifications=[factor], run_id='r', iteration_id='1'), ctx)

@pytest.mark.asyncio
async def test_stop_only_targets_active_process():
    class Process:
        returncode = None
        killed = False
        def kill(self): self.killed = True
    bus = InMemoryEventBus()
    backend = QlibExperimentBackend(bus)
    with pytest.raises(RuntimeError): backend.stop('missing')
    process = Process()
    backend.processes['r'] = process
    backend.stop('r')
    assert process.killed and 'r' in backend.cancelled
    assert bus.replay('r')[-1].event_type == 'TRAINING_STOP_REQUESTED'

@pytest.mark.parametrize('model_name', ['LinearModel', 'MLP'])
def test_tabular_model_trains_on_same_feature_columns(model_name, tmp_path, monkeypatch):
    import numpy as np
    import pandas as pd
    from app.contracts.research import PreparationSettings
    from app.integrations.qlib.models import create_tabular_model
    import qlib.contrib.model.pytorch_nn as nn_module
    from types import SimpleNamespace
    monkeypatch.setattr(nn_module, 'R', SimpleNamespace(log_metrics=lambda **kwargs: None))
    rng = np.random.RandomState(42)
    index = pd.MultiIndex.from_product([pd.date_range('2020-01-01', periods=4), [f'SH{600000+i}' for i in range(60)]], names=['datetime', 'instrument'])
    x = rng.randn(len(index), 3)
    y = x[:, 0] * 0.1 + x[:, 1] * 0.2
    cols = pd.MultiIndex.from_tuples([('feature','f0'),('feature','f1'),('feature','f2'),('label','LABEL0')])
    frame = pd.DataFrame(np.column_stack([x, y]), index=index, columns=cols)
    class Dataset:
        segments = {'train': None, 'valid': None, 'test': None}
        def prepare(self, segment, col_set=None, data_key=None):
            df = frame.iloc[:120] if segment == 'train' else frame.iloc[120:180] if segment == 'valid' else frame.iloc[180:]
            return df['feature'] if col_set == 'feature' else df
    settings = PreparationSettings(model=model_name, mlp_max_steps=2, mlp_eval_steps=1, mlp_batch_size=8)
    model = create_tabular_model(settings, 3)
    if model_name == 'MLP': model.fit(Dataset(), save_path=str(tmp_path/'checkpoint.pt'), evals_result={}, verbose=False)
    else: model.fit(Dataset())
    pred = model.predict(Dataset())
    assert len(pred) == 60 and np.isfinite(np.asarray(pred)).all()


def test_control_selector_preserves_shared_rows_and_labels():
    import pandas as pd
    from app.integrations.qlib.processors import ControlFeatureSelector
    index = pd.MultiIndex.from_tuples([('2020-01-01','SH600000'), ('2020-01-02','SH600001')], names=['datetime','instrument'])
    columns = pd.MultiIndex.from_tuples([('feature','base'),('feature','NEW_1'),('label','LABEL0')])
    raw = pd.DataFrame([[1.0, None, 0.1], [2.0, 3.0, 0.2]], index=index, columns=columns)
    control = ControlFeatureSelector(1)(raw)
    assert control.index.equals(raw.index)
    assert list(control.columns) == [('feature','base'),('label','LABEL0')]
    assert control[('label','LABEL0')].equals(raw[('label','LABEL0')])


@pytest.mark.parametrize('expression', [
    'If(Gt($close, Mean($close, 10)), $volume, 0)',
    'If(($close > Mean($close, 10)) & ($volume > 0), $close, 0)',
    'Corr($close, $volume, 20)', 'Cov($close, $volume, 20)',
    'Quantile($close, 20, 0.5)', 'EMA($close, 0.2)',
    'Power($close, 2)', '$close ** 2', 'Sign($close)', 'Not(Gt($close, 0))',
    'Rolling($close, 20, "mean")', 'ChangeInstrument("SH600000", $close)',
    'Mask($close, "SH600000")',
    *[f'{name}($close, 10)' for name in ('Var','Skew','Kurt','IdxMax','IdxMin','Med','Mad','Count','Delta','Slope','Rsquare','Resi','WMA','EMA')],
])
def test_extended_qlib_operators_are_accepted(expression):
    assert validate_expression(expression) == expression

@pytest.mark.parametrize('expression', [
    'If(Gt($close, 1), Ref($close, -1), 0)', 'Corr($close, $volume, -1)',
    'Delta($close, -1)', 'Quantile($close, 10, 1.1)', 'EMA($close, -0.1)',
    'TResample($close, "1W", "last")', 'TResample($close, "1D", "last")', 'Rolling($close, 5, "__class__")',
    'ChangeInstrument("../secret", $close)', 'If(Gt($close, 1), __import__("os"), 0)',
    'If($close > 0, 1)', '($close > 1 > 0)', '$close + 2 ** (2 ** 10000)',
])
def test_extended_qlib_operators_reject_unsafe_inputs(expression):
    with pytest.raises(UnsafeExpression):
        validate_expression(expression)


def test_compile_lowers_unary_signs_on_qlib_sequences():
    original = 'If($close > 0, -($close - Ref($close, 1)), +Mean($close, 5))'
    assert compile_expression(original) == 'If($close > 0, Mul(-1, $close - Ref($close, 1)), Mean($close, 5))'
    assert compile_expression('Mul(-1,$close)') == 'Mul(-1,$close)'
    with pytest.raises(UnsafeExpression, match=r'\$unknown_field'):
        compile_expression('-$unknown_field')
