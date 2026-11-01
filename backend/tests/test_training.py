import asyncio
import pytest
from app.integrations.qlib.expressions import validate_expression, UnsafeExpression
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
