import pytest
from app.contracts.base import ExecutionContext
from app.contracts.research import EvaluationInput, EvaluationOutput, ExperimentOutput, ReflectionInput
from app.integrations.qlib.evaluation import QlibEvaluationBackend, EvaluationError
from app.modules.reflection.llm import LLMReflection
from app.llm.gateway import LLMGateway, LLMResponse
from app.core.events import InMemoryEventBus

@pytest.mark.asyncio
async def test_evaluation_rejects_mock_experiment():
    from app.modules.experiment import MockExperiment
    from app.contracts.research import ExperimentInput, PreparationOutput
    ctx=ExecutionContext(run_id='r',iteration_id='iteration-1',correlation_id='c')
    exp=await MockExperiment().execute(ExperimentInput(preparation=PreparationOutput(factor_names=[],required_data=[],notes=[],status='READY'),factor_specifications=[],run_id='r',iteration_id='iteration-1'),ctx)
    with pytest.raises(EvaluationError): await QlibEvaluationBackend(InMemoryEventBus()).execute(EvaluationInput(experiment=exp),ctx)

@pytest.mark.asyncio
async def test_reflection_sends_structured_evidence_and_preserves_output():
    class Provider:
        def __init__(self): self.calls = []
        async def generate(self,request):
            self.calls.append(request)
            assert '0.12' in request.user_prompt
            if len(self.calls) == 1:
                assert 'factor_prompt' not in request.user_prompt
                assert '对照组不是上一轮' in request.system_prompt
                return LLMResponse(request_id=request.request_id,model='test',response={'hypothesis_assessment':'实验组收益为0.12，结论有局限'})
            assert '$volume' not in request.system_prompt + request.user_prompt
            assert 'csi300' not in request.user_prompt
            assert '实验组收益为0.12' in request.user_prompt
            assert '不是当前参数与旧参数的对比' in request.system_prompt
            return LLMResponse(request_id=request.request_id,model='test',response={'original_factor_id':'momentum10','factor_prompt':{'factor_name':'12日动量','description':'计算12日收盘价动量','qlib_expression':'$close / Ref($close, 12) - 1','required_fields':['$close']},'rationale':'根据结果小幅调整窗口'})
    eval=EvaluationOutput(signal_analysis_results={},portfolio_analysis_results={},benchmark_comparison={},evaluation_artifacts=[],metadata={},warnings=[],evaluation_status='COMPLETED',groups=[{'group':'experiment','metrics':{'cumulative_return':0.12}}])
    ctx=ExecutionContext(run_id='r',iteration_id='iteration-1',correlation_id='c')
    from app.integrations.qlib.contracts import FactorSpecification
    factor=FactorSpecification(factor_id='momentum10',factor_name='Momentum',description='动量',hypothesis='趋势',qlib_expression='$close / Ref($close, 10) - 1',required_fields=['$close'],lookback_window=10,implementation_type='QLIB_EXPRESSION')
    provider=Provider()
    out=await LLMReflection(LLMGateway(provider,InMemoryEventBus())).execute(ReflectionInput(evaluation=eval,factors=[factor],experiment_settings={"market":"csi300"}),ctx)
    assert len(provider.calls)==2
    assert '实验组收益' in out.hypothesis_assessment
    assert '12日收盘价动量' in out.proposed_next_hypothesis
    assert out.proposed_next_experiment_settings == ''
    assert out.next_factor_specifications[0].qlib_expression == '$close / Ref($close, 12) - 1'
    assert out.next_factor_specifications[0].factor_name == '12日动量'


def test_local_change_rejects_large_or_structural_changes():
    from app.modules.reflection.llm import is_small_change
    original = '$close / Ref($close, 10) - 1'
    assert is_small_change(original, '$close / Ref($close, 12) - 1')
    assert not is_small_change(original, '$close / Ref($close, 10) - 1')
    assert not is_small_change(original, '  $close/Ref($close,10)-1  ')
    assert not is_small_change(original, '$close / Ref($close, 100) - 1')
    assert not is_small_change(original, '$close / Ref($close, 12) + 1')
    assert not is_small_change(original, '$close / Ref($volume, 10) - 1')


@pytest.mark.asyncio
async def test_reflection_retries_unchanged_factor_then_accepts_one_edit():
    from app.integrations.qlib.contracts import FactorSpecification
    factor=FactorSpecification(factor_id='f',factor_name='Momentum',description='动量',hypothesis='趋势',qlib_expression='$close / Ref($close, 10) - 1',required_fields=['$close'],lookback_window=10,implementation_type='QLIB_EXPRESSION')
    class Provider:
        def __init__(self): self.calls=0
        async def generate(self, request):
            self.calls+=1
            if self.calls==1:
                response={'hypothesis_assessment':'结果尚不确定'}
            else:
                assert '必须' in request.system_prompt and '不能保持原表达式不变' in request.system_prompt
                expr=factor.qlib_expression if self.calls==2 else '$close / Ref($close, 12) - 1'
                response={'original_factor_id':'f','factor_prompt':{'factor_name':'12日动量','description':'动量','qlib_expression':expr,'required_fields':['$close']},'rationale':'小幅调整窗口，效果待验证'}
            return LLMResponse(request_id=request.request_id,model='test',response=response)
    evaluation=EvaluationOutput(signal_analysis_results={},portfolio_analysis_results={},benchmark_comparison={},evaluation_artifacts=[],metadata={},warnings=[],evaluation_status='COMPLETED',groups=[])
    provider=Provider()
    out=await LLMReflection(LLMGateway(provider,InMemoryEventBus())).execute(ReflectionInput(evaluation=evaluation,factors=[factor]),ExecutionContext(run_id='r',iteration_id='i',correlation_id='c'))
    assert provider.calls==3
    assert out.next_factor_specifications[0].qlib_expression == '$close / Ref($close, 12) - 1'


@pytest.mark.asyncio
async def test_iteration_name_is_updated_and_stale_period_is_retried():
    from app.integrations.qlib.contracts import FactorSpecification
    from app.modules.hypothesis.contracts import HypothesisInput
    from app.modules.hypothesis.llm import LLMHypothesis
    factor = FactorSpecification(factor_id='f', factor_name='10日动量', description='动量', hypothesis='趋势',
        qlib_expression='$close / Ref($close, 10) - 1', required_fields=['$close'], lookback_window=10, implementation_type='QLIB_EXPRESSION')
    class Provider:
        def __init__(self): self.calls = 0
        async def generate(self, request):
            self.calls += 1
            if self.calls == 1:
                response = {'hypothesis_assessment': '证据有限'}
            else:
                response = {'original_factor_id':'f', 'factor_prompt': {
                    'factor_name': '10日动量' if self.calls == 2 else '12日动量',
                    'description': '12日动量', 'qlib_expression': '$close / Ref($close, 12) - 1',
                    'required_fields': ['$close']}, 'rationale':'调整窗口，效果待验证'}
            return LLMResponse(request_id=request.request_id, model='test', response=response)
    evaluation = EvaluationOutput(signal_analysis_results={}, portfolio_analysis_results={}, benchmark_comparison={}, evaluation_artifacts=[], metadata={}, warnings=[], evaluation_status='COMPLETED', groups=[])
    ctx = ExecutionContext(run_id='r', iteration_id='iteration-1', correlation_id='c')
    provider = Provider()
    gateway = LLMGateway(provider, InMemoryEventBus())
    reflection = await LLMReflection(gateway).execute(ReflectionInput(evaluation=evaluation, factors=[factor]), ctx)
    assert provider.calls == 3
    updated = reflection.next_factor_specifications[0]
    assert updated.factor_name == '12日动量' and updated.factor_id == factor.factor_id
    assert '新因子名称：12日动量' in reflection.proposed_next_hypothesis
    second = await LLMHypothesis(gateway).execute(HypothesisInput(research_request='下一轮', iteration_id='iteration-2', context={'factor_constraints': [updated.model_dump()]}), ctx)
    assert second.factor_specifications[0].factor_name == '12日动量'
    assert second.factor_specifications[0].qlib_expression == '$close / Ref($close, 12) - 1'
    assert provider.calls == 3


@pytest.mark.asyncio
async def test_reflection_fails_after_repeated_unchanged_factors():
    from app.integrations.qlib.contracts import FactorSpecification
    from app.llm.providers.deepseek import DeepSeekError
    factor=FactorSpecification(factor_id='f',factor_name='Momentum',description='动量',hypothesis='趋势',qlib_expression='$close / Ref($close, 10) - 1',required_fields=['$close'],lookback_window=10,implementation_type='QLIB_EXPRESSION')
    class Provider:
        def __init__(self): self.calls=0
        async def generate(self, request):
            self.calls+=1
            response={'hypothesis_assessment':'证据有限'} if self.calls==1 else {'original_factor_id':'f','factor_prompt':{'factor_name':'12日动量','description':'原因子','qlib_expression':factor.qlib_expression,'required_fields':['$close']},'rationale':'保持原方案'}
            return LLMResponse(request_id=request.request_id,model='test',response=response)
    evaluation=EvaluationOutput(signal_analysis_results={},portfolio_analysis_results={},benchmark_comparison={},evaluation_artifacts=[],metadata={},warnings=[],evaluation_status='COMPLETED',groups=[])
    provider=Provider()
    with pytest.raises(DeepSeekError, match='恰好修改一处'):
        await LLMReflection(LLMGateway(provider,InMemoryEventBus())).execute(ReflectionInput(evaluation=evaluation,factors=[factor]),ExecutionContext(run_id='r',iteration_id='i',correlation_id='c'))
    assert provider.calls==4


def test_unsupported_cross_round_comparison_is_detected():
    from app.modules.reflection.llm import CROSS_ROUND_COMPARISON
    assert CROSS_ROUND_COMPARISON.search('滞后15日较滞后10日在累计收益上更好')
    assert not CROSS_ROUND_COMPARISON.search('本轮实验组收益高于基础对照组，建议窗口由10日调整为15日')

@pytest.mark.parametrize(('expression', 'fields'), [('$unknown', ['$unknown']), ('$close', ['$volume']), ('Ref($close, -1)', ['$close'])])
def test_reflection_rejects_unregistered_or_unsafe_fields(expression, fields):
    from pydantic import ValidationError
    from app.modules.reflection.llm import FactorPrompt
    with pytest.raises(ValidationError):
        FactorPrompt(factor_name='test', description='test', qlib_expression=expression, required_fields=fields)


def test_reflection_validates_future_fields_with_market_context():
    from pydantic import ValidationError
    from app.modules.reflection.llm import FactorPrompt
    payload = {'factor_name': '持仓量', 'description': '持仓量', 'qlib_expression': '$oi / Ref($oi, 12)', 'required_fields': ['$oi']}
    assert FactorPrompt.model_validate(payload, context={'asset_type': 'future'}).required_fields == ['$oi']
    with pytest.raises(ValidationError):
        FactorPrompt.model_validate(payload, context={'asset_type': 'stock'})


@pytest.mark.asyncio
@pytest.mark.parametrize('registered', [False, True])
async def test_registered_next_hypothesis_uses_validation_evidence_and_excludes_holdout_values(registered):
    from app.modules.reflection.contracts import RegisteredReflectionInput
    from app.integrations.qlib.contracts import FactorSpecification
    factor = FactorSpecification(factor_id='momentum', factor_name='十日动量', description='动量', hypothesis='趋势持续',
                                 qlib_expression='$close / Ref($close, 10) - 1', required_fields=['$close'],
                                 lookback_window=10, implementation_type='QLIB_EXPRESSION')
    inputs = []

    class Provider:
        async def generate(self, request):
            inputs.append(request.user_prompt)
            assert 'validated-fit-gap' in request.user_prompt
            if len(inputs) == 1:
                assert '0.234567' in request.user_prompt
                result = {'hypothesis_assessment': '测试期观察 0.234567，验证诊断有待进一步检验。'}
                if registered:
                    result.update(disposition='propose_followup', evidence_summary='验证观察已提交',
                                  limitations=[], rationale='值得复核')
            else:
                assert '0.234567' not in request.user_prompt
                result = {'original_factor_id': 'momentum', 'factor_prompt': {
                    'factor_name': '五日均价偏离', 'description': '与历史均价的偏离',
                    'qlib_expression': '$close / Mean($close, 5) - 1', 'required_fields': ['$close'], 'lookback_window': 5,
                }, 'rationale': '验证集诊断触发独立的平滑变体实验。'}
            return LLMResponse(request_id=request.request_id, model='test', response=result)

    evaluation = EvaluationOutput(signal_analysis_results={}, portfolio_analysis_results={}, benchmark_comparison={},
                                  evaluation_artifacts=[], metadata={}, warnings=[], evaluation_status='COMPLETED',
                                  groups=[{'group': 'experiment', 'metrics': {'rank_ic': 0.234567}}])
    input_type = RegisteredReflectionInput if registered else ReflectionInput
    result = await LLMReflection(LLMGateway(Provider(), InMemoryEventBus()), isolate_holdout=True).execute(
        input_type(evaluation=evaluation, factors=[factor], experiment_history=[{'artifact_id': 'validated-fit-gap'}]),
        ExecutionContext(run_id='research', iteration_id='iteration-1', correlation_id='test'))
    proposed, = result.next_factor_specifications
    assert proposed.qlib_expression == '$close / Mean($close, 5) - 1'
    assert proposed.lookback_window == 5
    assert result.decision == ('PROPOSE_FOLLOWUP' if registered else 'REVIEW')


@pytest.mark.asyncio
@pytest.mark.parametrize('mode', [None, 'assessment_only'])
async def test_registered_reflection_can_assess_without_generating_any_proposal(mode):
    from app.modules.reflection.contracts import RegisteredReflectionInput
    from app.research_v2.capabilities import Action
    from app.research_v2.contracts import EmptyInput, ResearchError
    from app.research_v2.registered_stages import HypothesisOptions, hypothesis_preflight, iteration_preflight

    calls = []
    class Provider:
        async def generate(self, request):
            calls.append(request)
            result = {'hypothesis_assessment': '方向不确定', 'evidence_summary': '验证期观察', 'limitations': ['样本有限'],
                      'rationale': '当前只有一个观测窗口'}
            if mode is None:
                result['disposition'] = 'assessment_only'
            return LLMResponse(request_id=request.request_id, model='test', response=result)

    inp = RegisteredReflectionInput(factors=[], experiment_history=[{'metric': 'rank_ic'}],
                                    review_request='当前证据如何', mode=mode)
    output = await LLMReflection(LLMGateway(Provider(), InMemoryEventBus()), isolate_holdout=True).execute(
        inp, ExecutionContext(run_id='r', iteration_id='i', correlation_id='c'))
    assert len(calls) == 1 and output.decision == 'ASSESSMENT_ONLY' and output.rationale == '当前只有一个观测窗口'
    assert output.next_factor_specifications == [] and not output.proposed_next_hypothesis
    action = Action({}, [{'type': 'StageReflection', 'content': output.model_dump()}], [], None)
    for preflight, options in ((iteration_preflight, EmptyInput()), (hypothesis_preflight, HypothesisOptions())):
        with pytest.raises(ResearchError) as error:
            preflight(action, options)
        assert error.value.code == ('MISSING_NEXT_HYPOTHESIS' if preflight == iteration_preflight else 'INCOMPATIBLE_ARTIFACT')


@pytest.mark.asyncio
async def test_isolated_reflection_normalizes_fields_lookback_and_factor_name_id():
    from app.modules.reflection.contracts import RegisteredReflectionInput
    from app.integrations.qlib.contracts import FactorSpecification

    factor = FactorSpecification(
        factor_id='volume_ratio_20', factor_name='VolumeRatio20', description='量比', hypothesis='放量延续',
        qlib_expression='$volume / (Mean($volume, 20) + 1e-12)', required_fields=['$volume'],
        lookback_window=20, implementation_type='QLIB_EXPRESSION',
    )
    calls = []

    class Provider:
        async def generate(self, request):
            calls.append(request)
            if len(calls) == 1:
                return LLMResponse(request_id=request.request_id, model='test', response={
                    'hypothesis_assessment': '本轮增量方向尚不明确',
                    'evidence_summary': '已核查本轮回测',
                    'limitations': '样本窗口较短',
                    'rationale': '需要检验更短平滑窗口',
                    'disposition': 'propose_followup',
                })
            assert 'JSON' in request.system_prompt
            return LLMResponse(request_id=request.request_id, model='test', response={
                'original_factor_id': 'VolumeRatio20',
                'factor_prompt': {
                    'factor_name': 'VolumeRatio10',
                    'description': '10日成交量放大倍数',
                    'qlib_expression': '$volume / (Mean($volume, 10) + 1e-12)',
                    'required_fields': ['volume'],
                },
                'rationale': '在固定其余条件下缩短均量窗口至10日',
            })

    inp = RegisteredReflectionInput(factors=[factor], experiment_history=[{'report_id': 'diag-1'}], review_request='评议并推进')
    output = await LLMReflection(LLMGateway(Provider(), InMemoryEventBus()), isolate_holdout=True).execute(
        inp, ExecutionContext(run_id='r', iteration_id='i', correlation_id='c'))
    assert len(calls) == 2
    assert output.limitations == ['样本窗口较短']
    proposed, = output.next_factor_specifications
    assert proposed.factor_id == 'volume_ratio_20'
    assert proposed.required_fields == ['$volume']
    assert proposed.lookback_window == 10


@pytest.mark.asyncio
@pytest.mark.parametrize('bad_expression, bad_fields, message', [
    ('Rank($volume)', ['$volume'], '函数 Rank 需要 2 个参数'),
    ('Resi($volume,$volume,20)', ['$volume'], '时间趋势残差须写 Resi'),
    ('Rank($close, 20)', ['$close'], '超出本研究分支的字段 $close，该分支仅允许 $volume'),
])
async def test_reflection_repairs_candidate_using_specific_validation_error(bad_expression, bad_fields, message):
    from app.integrations.qlib.contracts import FactorSpecification
    from app.modules.reflection.contracts import RegisteredReflectionInput

    calls = []

    class Provider:
        async def generate(self, request):
            calls.append(request.system_prompt)
            if len(calls) == 1:
                value = {'hypothesis_assessment': '信号变化有限', 'evidence_summary': '配对数据已验证',
                         'limitations': [], 'rationale': '需要核验其他因果变换'}
            else:
                if len(calls) == 3:
                    assert message in request.system_prompt
                    assert '切换为由已有字段构造的因果变换' in request.system_prompt
                value = {'original_factor_id': 'volume_signal', 'factor_prompt': {
                    'factor_name': '量能滚动分位', 'description': '选择历史窗口中的信号排序',
                    'qlib_expression': bad_expression if len(calls) == 2 else 'Rank($volume, 20)',
                    'required_fields': bad_fields if len(calls) == 2 else ['$volume'],
                }, 'rationale': '测试单标的滚动窗口内的排名'}
            return LLMResponse(request_id=request.request_id, model='test', response=value)

    factor = FactorSpecification(factor_id='volume_signal', factor_name='量能', description='量能均值',
                                 hypothesis='预测短期收益', qlib_expression='Mean($volume, 20)',
                                 required_fields=['$volume'], lookback_window=20, implementation_type='QLIB_EXPRESSION')
    result = await LLMReflection(LLMGateway(Provider(), InMemoryEventBus()), isolate_holdout=True).execute(
        RegisteredReflectionInput(factors=[factor], mode='propose_followup', experiment_history=[{'report_id': 'verified'}]),
        ExecutionContext(run_id='research', iteration_id='iteration-1', correlation_id='test'),
    )
    assert result.next_factor_specifications[0].qlib_expression == 'Rank($volume, 20)'


@pytest.mark.asyncio
async def test_auto_mode_reflection_preflight_and_prior_expression_dedup():
    from app.integrations.qlib.contracts import FactorSpecification
    from app.modules.hypothesis.contracts import DataRequirement, FormulaDescription, HypothesisOutput
    from app.modules.reflection.contracts import RegisteredReflectionInput
    from app.research_v2.capabilities import Action
    from app.research_v2.stages.reflection.stage import ReflectionOptions, reflection_preflight

    factor_r2 = FactorSpecification(
        factor_id='vol_cv', factor_name='VolCV15', description='15日成交量变异系数负值', hypothesis='低量能波动',
        qlib_expression='Mul(-1, Std($volume, 15) / (Mean($volume, 15) + 1e-12))',
        required_fields=['$volume'], lookback_window=15, implementation_type='QLIB_EXPRESSION',
    )
    hyp = HypothesisOutput(
        hypothesis_id='iteration-2', hypothesis_description='低量能波动',
        factor_specifications=[factor_r2], required_variables=['$volume'],
        data_requirements=[DataRequirement(name='$volume', description='成交量', frequency='日', source='本地')],
        formulas=[FormulaDescription(factor_id='vol_cv', expression='Qlib: ' + factor_r2.qlib_expression,
                                     variables={'$volume': '成交量'}, explanation='公式')],
        expected_effect='正向', assumptions=[], rationale='测试', source='DEEPSEEK',
    )
    hyp_artifact = {
        'id': 'hyp-2', 'type': 'StageHypothesis', 'node_stage': 'hypothesis',
        'content': hyp.model_dump(mode='json'),
        'metadata': {'iteration': 2, 'stage_lineage': {}, 'stage_input': {'context': {}}},
    }
    diag_artifact = {
        'id': 'diag-2', 'type': 'StageReport', 'node_stage': 'marginal_contribution',
        'content': {
            'method_id': 'marginal_contribution', 'split': 'validation', 'sample_purpose': 'iteration',
            'status': 'complete', 'summary': '验证期增益为正', 'method': '配对比较',
            'comparison': {'rank_ic_delta': 0.012},
        },
        'metadata': {'iteration': 2, 'stage_lineage': {'hypothesis': 'hyp-2'}},
    }
    act = Action({'approval_mode': 'auto', 'maximum_iterations': 3, 'market': 'stock'},
                 [hyp_artifact, diag_artifact], [], None, research_question='反思第2轮')
    reflection_preflight(act, ReflectionOptions())
    assert act.metadata['stage_input']['mode'] == 'propose_followup'
    assert act.metadata['stage_input']['experiment_history'][0]['comparison'] == {'rank_ic_delta': 0.012}

    calls = []
    r1_expr = 'Mul(-1, Std($volume, 20) / (Mean($volume, 20) + 1e-12))'
    r3_expr = 'Mul(-1, Std($volume, 10) / (Mean($volume, 10) + 1e-12))'

    class Provider:
        async def generate(self, request):
            calls.append(request)
            if len(calls) == 1:
                return LLMResponse(request_id=request.request_id, model='test', response={
                    'hypothesis_assessment': '第2轮表现稳定', 'evidence_summary': '摘要',
                    'limitations': [], 'rationale': '继续缩短窗口观察',
                })
            # First proposal tries to revert to Round 1 expression; second proposal gives a distinct Round 3 expression.
            expr = r1_expr if len(calls) == 2 else r3_expr
            name = 'VolCV20' if len(calls) == 2 else 'VolCV10'
            return LLMResponse(request_id=request.request_id, model='test', response={
                'original_factor_id': 'vol_cv',
                'factor_prompt': {
                    'factor_name': name, 'description': '成交量变异系数负值',
                    'qlib_expression': expr, 'required_fields': ['$volume'], 'lookback_window': 10,
                },
                'rationale': '探索10日窗口',
            })

    inp = RegisteredReflectionInput(
        factors=[factor_r2], experiment_history=act.metadata['stage_input']['experiment_history'],
        review_request='推进第3轮', mode='propose_followup', prior_expressions=[r1_expr, factor_r2.qlib_expression],
    )
    out = await LLMReflection(LLMGateway(Provider(), InMemoryEventBus()), isolate_holdout=True).execute(
        inp, ExecutionContext(run_id='r', iteration_id='iteration-2', correlation_id='c'))
    assert len(calls) == 3
    assert out.next_factor_specifications[0].qlib_expression == r3_expr

