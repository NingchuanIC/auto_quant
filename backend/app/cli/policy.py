"""Keep the Director inside the research authority frozen at launch."""

from dataclasses import replace
import re

from app.modules.preparation.contracts import PreparationSettings
from app.research_v2.contracts import ResearchError
from app.research_v2.mode import ResearchMode
from app.services.factor_library import FIELD, FactorLibrary
from app.core.config import ARTIFACT_ROOT

from .metrics import read_rd_metrics


class RunLibrary(FactorLibrary):
    def __init__(self, path, initial):
        super().__init__(path)
        self.initial = initial
        self.incumbent_ids = None
        with self.connect():
            pass

    def list(self, asset_type):
        factors = self.initial + [f for f in super().list(asset_type) if f['category'] == 'research']
        if self.incumbent_ids is None:
            return factors
        by_id = {factor['id']: factor for factor in factors}
        return [by_id[identifier] for identifier in self.incumbent_ids]

    def promote(self, batch, asset_type):
        ids = []
        for factor in batch['factors']:
            expression = factor['qlib_expression']
            saved = self.add(asset_type=asset_type, category='research', name=factor['factor_name'],
                     expression=expression, required_fields=sorted({m.lower() for m in FIELD.findall(expression)}),
                     description=factor['description'], source=batch['experiment_id'],
                     research_key=f'{batch["experiment_id"]}:{factor["factor_id"]}', specification=factor)
            ids.append(saved)
        return [factor['id'] for factor in batch['baseline']] + ids


class HeadlessApprovalPolicy:
    def __init__(self, frozen, library):
        self.frozen, self.library = frozen, library
        self.settings = PreparationSettings.model_validate(frozen['settings'])
        self.fields = frozenset(frozen['allowed_fields'])
        self.allowed = frozenset(frozen['allowed_stages'])
        self.budget_driven = frozen.get('research_mode') == ResearchMode.BUDGET_DRIVEN

    def baseline(self):
        if self.frozen['factor_policy'] == 'cumulative':
            return self.library.list(self.settings.asset_type)
        return self.library.initial

    def check_expression(self, factor):
        expression = factor.get('qlib_expression') or ''
        fields = {token[1:].lower() for token in FIELD.findall(expression)}
        if not fields <= self.fields:
            raise ResearchError('HEADLESS_SCOPE', '候选因子引用了未授权字段。')
        if (self.frozen.get('autonomous') or self.frozen.get('guided_task')) and re.search(
            r'\b(?:ChangeInstrument|Mask)\s*\(', expression
        ):
            raise ResearchError('HEADLESS_SCOPE', '候选表达式不能直接读取实验标的范围以外的行情。')

    def preparation_parameters(self, action, params):
        if action.frozen:
            baseline = action.frozen['stage_input']['settings']['baseline_factors']
        else:
            baseline = self.baseline()
        IDs = [factor['id'] for factor in baseline]
        supplied = params.settings.model_dump(mode='json', exclude_unset=True) if params.settings else {}
        selected = supplied.get('baseline_factor_ids')
        if self.budget_driven and selected is not None and action.frozen is None:
            initial = {factor['id'] for factor in self.library.initial}
            if not initial <= set(selected) <= set(IDs):
                raise ResearchError('HEADLESS_SCOPE', '可消融研究新增因子，须保留完整初始对照库。')
            IDs = selected
        wanted = {**self.frozen['settings'], 'baseline_factor_ids': IDs}
        if any(wanted.get(key) != value for key, value in supplied.items() if key != 'baseline_factors'):
            raise ResearchError('HEADLESS_SCOPE', '身份、标的池、模型、窗口和基线已经冻结。')
        if supplied.get('baseline_factors') is not None:
            raise ResearchError('HEADLESS_SCOPE', '不能改写已冻结的因子定义。')
        for a in action.artifacts:
            factors = a['content'].get('factor_specifications', ())
            limit = self.frozen.get('candidate_limit')
            if limit and len(factors) > limit:
                raise ResearchError('HEADLESS_SCOPE', f'每个候选批次最多 {limit} 项。')
            for factor in factors:
                self.check_expression(factor)
        return params.model_copy(update={'settings': PreparationSettings.model_validate(wanted)})

    def install(self, registry):
        # Keep the existing Stage preflight, output validator, dependencies and worker.
        preparation = registry.entries.get('stage.preparation')
        if preparation:
            registry.entries['stage.preparation'] = replace(preparation, prepare_parameters=self.preparation_parameters)
        hypothesis = registry.entries.get('stage.hypothesis')
        if hypothesis:
            registry.entries['stage.hypothesis'] = replace(hypothesis, prepare_parameters=self.hypothesis_parameters)
        reflection = registry.entries.get('stage.reflection')
        if self.budget_driven and reflection:
            registry.entries['stage.reflection'] = replace(
                reflection, prepare_parameters=lambda action, params: params.model_copy(update={'mode': 'propose_followup'}),
            )
        evaluation = registry.entries.get('stage.evaluation')
        if self.frozen['profile'] and evaluation:
            executor = evaluation.executor

            async def with_feedback(action, params):
                from importlib.metadata import version
                result = await executor(action, params)
                segments = action.metadata['stage_input']['experiment']['training_metadata']['segments']
                benchmark = {group['group']: read_rd_metrics(
                    ARTIFACT_ROOT, group, qlib_version=version('pyqlib'),
                    evaluation_window=group.get('evaluation_window'), signal_window=segments['test'],
                ) for group in result.content.groups}
                result.content.metadata['benchmark_metrics'] = benchmark
                result.evidence = {**(result.evidence or {}), 'benchmark_metrics': benchmark}
                return result

            registry.entries['stage.evaluation'] = replace(evaluation, executor=with_feedback)

    @staticmethod
    def hypothesis_parameters(action, params):
        if not action.artifacts:
            brief = action.session['brief']
            interpretation = params.proposed_interpretation or params.research_request
            return params.model_copy(update={'research_request': brief,
                                             'proposed_interpretation': interpretation if interpretation != brief else None})
        return params

    def rejection(self, proposal):
        if proposal['capability_id'] not in self.allowed:
            return '该阶段不在本次授权范围内。'
        if proposal['capability_id'] == 'stage.walk_forward' and 'stage.report' not in self.allowed:
            return '滚动复核的自动收尾需要授权聚合报告。'
        scope = proposal['preflight']
        if not self.budget_driven and scope.get('iteration', 1) > self.frozen['max_iterations']:
            return '已到最大研究轮数，请基于已有证据收尾。'
        if proposal.get('confirmation_reason'):
            return ('无法取得新增授权。' + self.preferences())[:1900]
        source = scope.get('stage_input', {})
        if not isinstance(source, dict):
            return None
        settings = source.get('settings') or (source.get('preparation') or {}).get('settings')
        if settings:
            for key, value in self.frozen['settings'].items():
                if key not in ('baseline_factors', 'baseline_factor_ids') and settings.get(key) != value:
                    return f'阶段设置 {key} 与冻结协议不一致。'
        return None

    def preferences(self):
        settings = self.settings
        feedback = ('使用评估中 benchmark_metrics 的原生字段作为研究反馈。' if self.frozen['profile'] else '')
        direction = (
            '预算驱动。首轮随后准备、实验、评估。根据结果选专业诊断，再反思产生可执行的新方向。'
            '用 stage.iteration 交接反思，再引用 StageIteration 提交下一轮假设。'
            '接受、拒绝、重复、无结论或可选诊断失败后继续。基于当前验证最佳库和失败证据改变方向。'
            '用 list_available_capabilities 查询参数契约，使用已提交的产物 ID，避免重复同一配置。'
            if self.budget_driven else
            f'最长{self.frozen["max_iterations"]}轮。读完证据后给出结构化结论。'
        )
        return (f'无人值守授权，请勿请求新增权限。市场={settings.market}，模型={settings.model}，'
                f'训练={settings.train_start}至{settings.train_end}，验证={settings.valid_start}至{settings.valid_end}，'
                f'可见反馈={settings.test_start}至{settings.test_end}，标签={settings.label_horizon_days}日。'
                '预备阶段留空设置以使用冻结配置。只研究原始目标范围内的因子。' + direction
                + (f'每个候选批次最多 {self.frozen["candidate_limit"]} 项。'
                   if self.frozen.get('candidate_limit') else '')
                + feedback + self.frozen.get('research_preferences', ''))
