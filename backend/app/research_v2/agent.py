"""One Deep Agent per logical session, with restartable bounded decision turns."""
import asyncio
import json
import logging
import os
from dataclasses import dataclass
from pathlib import Path

from anthropic import APIConnectionError, AuthenticationError, PermissionDeniedError, RateLimitError
from deepagents import FilesystemPermission, create_deep_agent
from deepagents.backends.filesystem import FilesystemBackend
from deepagents.middleware.filesystem import FilesystemMiddleware
from langchain.agents.middleware import AgentMiddleware, ModelCallLimitMiddleware, ToolCallLimitMiddleware
from langchain.agents.middleware.model_call_limit import ModelCallLimitExceededError
from langchain.agents.middleware.tool_call_limit import ToolCallLimitExceededError
from langchain_anthropic import ChatAnthropic
from langchain_anthropic.chat_models import AnthropicConnectionError
from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage
from langchain_core.callbacks import AsyncCallbackHandler
from langchain_core.tools import ToolException, tool
from langgraph.errors import GraphRecursionError
import openai

from app.llm.chat_model import build_chat_model

from .capabilities import SKILLS, check_expression, inspect_dataset
from .contracts import (
    FactorInput, ProposalDraft, Reference, ResearchConclusion, ResearchError, ResearchTitle, StageDecision, StageProposalDraft,
)
from .mode import ResearchMode
from .recovery import DIAGNOSTIC_PREFLIGHT_ERRORS, OPTIONAL_DIAGNOSTICS
from .stages import registered_stage_registry
from .store import public_artifact

PROMPT_VERSION = 'v2'
PROMPT = (Path(__file__).with_name(f'prompt-{PROMPT_VERSION}.md')).read_text(encoding='utf-8')
SKILL_ROOT = Path(__file__).with_name('skills')
MODEL_CALL_LIMIT = 12
# Each model/tool cycle traverses several middleware nodes in the SDK graph.
# The model and tool middleware enforce the lower business limits.
GRAPH_STEP_LIMIT = 128
logger = logging.getLogger(__name__)
STAGE_SKILLS = {stage.capability_id: stage.stage['skill'] for stage in registered_stage_registry().entries.values()}
REGISTERED_STAGES_PROMPT = """
本会话研究因子作为模型特征的增量价值。以相同样本和配置训练对照组与实验组，通过模型回测比较表现。首轮假设来自研究问题，后续假设只接收迭代交接。聚合报告只接收模型回测或报告。只能使用已注册的研究阶段。先查看 get_session_state，按需查看具体产物和能力说明。
你是这位研究者的专属量化实验负责人。读取会话的 research_preferences，遵守本次明确要求，继而考虑该研究者的常用设置；所有选择均须通过市场数据与能力契约校验。
用户给出一句可研究的想法时就建立实验。对未规定的回看长度、默认标的池、模型、对照和切分，在合规可执行的方案中自行选择，并把操作性定义和选择理由写入提案。保留用户原始假设；由你提出的具体解释写为假设或前提。每次只在当前证据基础上提出一项行动。
一次搜索没有匹配项，只说明该检索词无结果。需要判断有没有对照因子时，先查不带关键词的清单，并遵守准备阶段对所选因子数量的约束。若用户指定了基础对照因子、标的池（如 csi300）或模型与超参数（如 LinearModel、ridge、linear_alpha），先用 inspect_baseline_factors 核对因子 ID，再在 stage.preparation 的 parameters.settings 中结构化传入 baseline_factor_ids、market、model、linear_estimator、linear_alpha（stage.hypothesis 的 experiment_settings_request 可留空或仅保留收益期限说明，且准备阶段的 label_horizon_days 须与假设一致）。用户已明确说要比较一周时，应说明一天与五个交易日的区别，保留他指定的期限。讲清设计方案和实际运行各自需要的条件，多个独立缺口不能靠确认一个选项全部解决。
用 propose_research_action 选择下一阶段，由应用依据会话设置审批。可以根据有效产物分支或停止，系统不会替你选下一阶段。
每项能力的参数、可用产物和依赖由工具目录提供。产物、节点和证据 ID 取自本会话的记录。
首轮使用用户逐字原话作为研究输入。用户明确指定的设置与研究者自行选择的设置分别记录。
首轮可省略 research_request 使用冻结原文，技术解读填写 proposed_interpretation，候选公式不得替换原始目标。
评估模块只在获批后按原实验契约读取批准的测试窗口。测试指标作为观察记录，禁止用其筛选参数。
在每轮完成 stage.experiment 与 stage.evaluation 后、进入 stage.reflection 前，针对该轮 StageExperiment 在验证期（split="validation"）依次执行 2 项互补的独立诊断分析：先运行 stage.marginal_contribution 检验验证期配对信号增量，再运行 stage.orthogonalization（检验相对基础对照因子的正交残差增量）或 stage.neutralization（检验行业市值/波动中性化后的净增量；parent_node_ids 指向本轮刚完成的评估或前序诊断节点），随后将本轮唯一的 StageHypothesis、StageEvaluation 及本轮所有验证期诊断 StageReport 一并传入 stage.reflection，以基于多维验证期诊断证据指导下一轮因子改进并严格保持测试集隔离。
诊断预检或执行失败时，按回执修正参数和引用，或者使用已获批窗口内可执行的其他诊断。覆盖不足或无法修复时，如实记录缺口，仍可将已完成的同轮实验和评估用于反思或收尾。失败的诊断不提供实证指标。
只有模型回测显示实验组异常优异且需要复核时，才提议 stage.walk_forward。检查已注册的门槛，引用该 StageEvaluation 及它直接引用的 StageExperiment。常规表现时跳过。该阶段重训三个开发期滚动窗口，测试结果只能触发对已冻结方案的评议。三窗均有效且至少两窗命中时，系统自动提交含来源回测和独立检测的聚合报告并结束研究。若检测未触发停止规则或覆盖不足，将独立检测的 StageReport 连同同轮同假设的 StageEvaluation 纳入 stage.report。继续研究时仅用开发期证据选参。
maximum_iterations 为数字时表示目标迭代轮数上限，null 表示未设上限。当 approval_mode 为 "auto" 且 maximum_iterations 为整数（如 3）时：若当前已完成轮次 iteration < maximum_iterations（且未发生数据阻断或 walk_forward 自动停机），禁止提前把 stage.reflection 设为 assessment_only 或提前调用 conclude_research；必须在 stage.reflection 中传入 parameters={"mode": "propose_followup"} 生成下一轮可执行因子方案，接着推进 stage.iteration 与下一轮 stage.hypothesis，完整跑满全部 maximum_iterations 轮迭代；仅在最后一轮（iteration == maximum_iterations）完成评估与验证诊断后，才在 stage.reflection 中使用 parameters={"mode": "assessment_only"}，随后调用 conclude_research 汇总全部轮次的已验证 evidence_ids 收尾。当 maximum_iterations 为 null 或处于手动模式时，可因证据足够、方向缺乏增量或数据问题结束。
有明确推荐的选择或沿用原设置时，直接提交提案，confirmation_reason 留空。仅当明确约束相互冲突，或任何可执行方案均需改变研究目标时，填写 confirmation_reason，用简短问题请用户在对话中确认。收到明确回答后按回答提交新版提案。
自然语言中的“我已提出提案”不会创建提案。工具确认的只是预检成功；是否已批准由应用记录。不要在对话里自行宣布批准结果。
无法给出任何忠实且可执行的操作性定义，或前置阶段因不支持的特征、运算或标签而失败时，向用户说明具体原因和需要确认的条件，等待用户澄清，禁止杜撰替代字段、扩大范围或提议依赖失败结果的阶段。
""" + '正式提案的合法 Skill ID 对照为 ' + json.dumps(STAGE_SKILLS, ensure_ascii=False)

BUDGET_DIRECTOR_GUIDANCE = """
每轮配对评价后，根据当前研究问题自主选择最有信息量的验证期诊断。边际贡献、相关性、中性化、正交化、消融、稳健性、
敏感性、显著性和风险分析可按实际证据组合，无固定顺序。滚动复核需要足够的运行时间及其实际前置产物。
将同轮已验证评估及适用的诊断交给 stage.reflection，通过 stage.iteration 交接下一轮。
stage.iteration 直接引用 StageReflection，parameters={}；后续 stage.hypothesis 直接引用 StageIteration，parameters={} 即可。
填写方法要求的 input_artifact_ids。应用会连接输入产物的来源节点；只有方法契约明确要求时才提交额外 parent_node_ids。
stage.preparation 使用 parameters={} 读取冻结训练设置和当前最佳验证库。只有明确比较替换或消融时才提交对照因子 ID 的受控变更。
候选失败、重复、被接受或得到完整解释后按剩余预算继续。只有运行时宣布可以收尾时才提交结论，引用已核验证据。
"""


def registered_stages_prompt(runtime):
    if getattr(runtime, 'research_mode', ResearchMode.ADAPTIVE) != ResearchMode.BUDGET_DRIVEN:
        return REGISTERED_STAGES_PROMPT
    adaptive_rules = ('用 propose_research_action', '在每轮完成', '只有模型回测', 'maximum_iterations 为')
    shared = [line for line in REGISTERED_STAGES_PROMPT.splitlines() if not line.startswith(adaptive_rules)]
    return '\n'.join(shared) + '\n用 propose_research_action 提交下一阶段及真实产物引用。\n' + BUDGET_DIRECTOR_GUIDANCE


class DirectorAction(StageProposalDraft):
    skill: Reference | None = None

    def to_proposal(self):
        skill = STAGE_SKILLS.get(self.capability_id, self.skill)
        if not skill:
            raise ToolException('非注册阶段须指定实际 Skill ID。')
        return ProposalDraft(**self.model_dump(exclude={'skill'}), skill=skill)


@dataclass
class AgentReply:
    content: str
    proposal: ProposalDraft | None = None
    plan: dict | None = None
    conclusion: ResearchConclusion | None = None
    conclusion_audit: dict | None = None


def text_content(content):
    if isinstance(content, str):
        return content
    return ''.join(block.get('text', '') for block in content
                   if isinstance(block, dict) and block.get('type') == 'text')


def proposal_references(proposal):
    return {key: proposal[key] for key in ('capability_id', 'input_artifact_ids', 'evidence_refs', 'parent_node_ids')
            if key in proposal}


def preflight_receipt(registry, error, action):
    detail = error.detail()
    capability = registry.entries.get(action.get('capability_id')) if isinstance(action, dict) else None
    if capability and error.code in ('INVALID_PARAMETERS', 'INCOMPATIBLE_ARTIFACT'):
        detail['capability_id'] = capability.capability_id
        detail['contract'] = capability.description
        detail['parameter_schema'] = capability.input_schema.model_json_schema()
    return detail


class ActivityMiddleware(AgentMiddleware):
    def __init__(self, runtime, session_id, turn_id, allowed):
        self.runtime, self.session_id, self.turn_id = runtime, session_id, turn_id
        self.allowed = allowed

    async def awrap_tool_call(self, request, handler):
        name = request.tool_call['name']
        if name not in self.allowed:
            return ToolMessage('此工具在研究会话中无权限', tool_call_id=request.tool_call['id'], name=name, status='error')
        args = request.tool_call.get('args', {})
        activity = {'name': name}
        if name in ('propose_research_action', 'validate_action_inputs') and isinstance(args.get('action'), dict):
            activity['requested'] = proposal_references(args['action'])
        path = args.get('file_path', '')
        if name == 'read_file' and isinstance(path, str):
            skill = path.strip('/').split('/')[0]
            if skill in SKILLS:
                activity['skill'] = skill
        headless = os.environ.get('AUTOQUANT_HEADLESS') == '1'
        request_activity = {**activity, 'status': 'started'}
        if headless:
            from app.cli.artifacts import redact
            request_activity['_trace'] = redact({'tool_call_id': request.tool_call['id'], 'arguments': args})
        self.runtime.activity(self.session_id, self.turn_id, request_activity)
        try:
            response = await handler(request)
        except Exception:
            self.runtime.activity(self.session_id, self.turn_id, {**activity, 'status': 'error'})
            raise
        status = getattr(response, 'status', 'success')
        if name in ('propose_research_action', 'validate_action_inputs') and isinstance(response, ToolMessage):
            try:
                result = json.loads(text_content(response.content))
            except (TypeError, ValueError):
                result = {}
            if isinstance(result, dict):
                if status == 'error':
                    activity['error'] = result.get('error')
                else:
                    activity['resolved'] = proposal_references(result)
        if headless and isinstance(response, ToolMessage):
            activity['_trace'] = redact({'tool_call_id': request.tool_call['id'], 'output': text_content(response.content)})
        self.runtime.activity(self.session_id, self.turn_id, {**activity, 'status': status})
        return response


def build_agent(runtime, session_id, turn, model):
    draft, plan, conclusion = None, None, None

    def scope():
        return runtime.store.transaction(session_id, write=False)

    @tool
    def get_session_state() -> dict:
        """Read this session's brief, plan, holdout boundary and recent verified results."""
        with scope() as records:
            nodes = records.recent('node', 36)
            summary = {'version': 1, 'based_on_sequence': records.cursor(),
                       'nodes': nodes, 'reference_catalog': records.reference_catalog(nodes),
                       'evidence': records.recent('evidence', 30),
                       'executions': records.recent('execution', 16), 'approvals': records.recent('approval', 12),
                       'proposals': [{key: item.get(key) for key in ('id', 'title', 'status', 'review_reason')}
                                     for item in records.recent('proposal', 8)]}
            session = records.session()
            # Planning uses the evidence tools. Dashboard history includes test-window results.
            session.pop('iteration_summaries', None)
            if hasattr(runtime, 'budget_context'):
                summary['budget_research'] = runtime.budget_context(session_id)
            # Detailed contracts and evidence remain available by ID through their tools.
            if os.environ.get('AUTOQUANT_HEADLESS') == '1':
                summary['evidence'] = [{key: row[key] for key in ('id', 'artifact_id', 'quality') if key in row}
                                       for row in summary['evidence']]
                return {'session': session, 'summary': summary, 'capabilities': [
                    row['id'] for row in runtime.registry.catalog(session['market'])]}
            return {'session': session, 'summary': summary, 'capabilities': runtime.registry.catalog(session['market'])}

    @tool
    def list_research_nodes(offset: int = 0) -> list:
        """Page through the session DAG in creation order, including typed artifact, evidence and dependency IDs."""
        with scope() as records:
            nodes = records.items('node', limit=20, offset=max(0, offset))
            return [{**node, 'outputs': ref['outputs']} for node, ref in zip(nodes, records.reference_catalog(nodes))]

    @tool
    def get_artifact(artifact_id: str, include_stage_input: bool = False) -> dict:
        """Read a committed artifact's metadata, compact result and producer. No matrices or raw data."""
        with scope() as records:
            artifact = public_artifact(records.get('artifact', records.reference_id('artifact', artifact_id, 'artifact_id')))
            if os.environ.get('AUTOQUANT_HEADLESS') == '1' and not include_stage_input:
                artifact['metadata'] = {k: v for k, v in artifact.get('metadata', {}).items() if k != 'stage_input'}
            return artifact

    @tool
    def get_evidence(evidence_id: str) -> dict:
        """Read one recorded observation, its quality and producing artifact."""
        with scope() as records:
            return records.get('evidence', records.reference_id('evidence', evidence_id, 'evidence_id'))

    @tool
    def get_research_history(after: int = 0) -> list:
        """Read the session event log from a sequence number, in batches of twenty."""
        with scope() as records:
            return records.events(max(0, after), limit=20)

    @tool
    def get_execution_result(execution_id: str) -> dict:
        """Read the status, structured error and outputs of a particular execution."""
        with scope() as records:
            execution = records.get('execution', records.reference_id('execution', execution_id, 'execution_id'))
            return {'execution': execution, 'node': records.get('node', execution['node_id'])}

    @tool
    def get_action_status(proposal_id: str) -> dict:
        """Read the authoritative proposal, its approval state and resulting execution ID."""
        with scope() as records:
            return records.get('proposal', records.reference_id('proposal', proposal_id, 'proposal_id'))

    @tool
    def list_available_capabilities(capability_id: str | None = None, full_schema: bool = False) -> list:
        """Discover capabilities and proposal inputs. Request full_schema for complete module and output contracts."""
        with scope() as records:
            market = records.session()['market']
        if capability_id:
            capability = runtime.registry.get(capability_id)
            if market not in capability.compatible_markets:
                return []
            if os.environ.get('AUTOQUANT_HEADLESS') == '1' and not full_schema:
                return [{'id': capability_id, 'description': capability.description,
                         'parameters': capability.input_schema.model_json_schema(), 'output': capability.artifact_type}]
            return [capability.describe()]
        catalog = runtime.registry.catalog(market)
        if os.environ.get('AUTOQUANT_HEADLESS') == '1' and not full_schema:
            return [{k: row[k] for k in ('id', 'description', 'output')} for row in catalog]
        return catalog

    @tool
    def inspect_local_dataset() -> dict:
        """Discover the current market's local daily fields, pools, dates, default settings and label."""
        with scope() as records:
            return inspect_dataset(records.session()['market'])

    @tool
    def inspect_baseline_factors(query: str = '') -> list:
        """Find factor library IDs and expressions for controlled baseline selection."""
        with scope() as records:
            market = records.session()['market']
        return [item for item in runtime.library.list(market)
                if query.casefold() in item['name'].casefold()][:30]

    @tool
    def validate_factor_expression(factor: FactorInput) -> dict:
        """Check factor syntax, field allowlist and lookahead restrictions without running Qlib."""
        with scope() as records:
            return {'fields': check_expression(factor, records.session()['market']), 'syntax_valid': True}

    @tool
    def validate_action_inputs(action: DirectorAction, include_stage_input: bool = False) -> dict:
        """Check parameters, input artifact IDs, dependencies and local dataset contract without submitting a proposal."""
        preview = runtime.preview(session_id, action.to_proposal())
        if os.environ.get('AUTOQUANT_HEADLESS') == '1' and not include_stage_input:
            preview = {**preview, 'preflight': {k: v for k, v in preview['preflight'].items() if k != 'stage_input'}}
        return {**proposal_references(preview), **{key: preview[key] for key in
                ('parameters', 'input_versions', 'expected_outputs', 'preflight')}}

    @tool
    def update_research_plan(summary: str, next_question: str, open_questions: list[str]) -> str:
        """Record a short rolling plan. This cannot create research nodes or start execution."""
        nonlocal plan
        if not summary.strip() or len(summary) > 1200 or len(next_question) > 500 or len(open_questions) > 10:
            raise ToolException('请提供简洁的研究计划')
        plan = {'summary': summary, 'next_question': next_question, 'open_questions': [q[:500] for q in open_questions],
                'turn_id': turn['id'], 'prompt_version': PROMPT_VERSION}
        return '已暂存计划'

    @tool
    def propose_research_action(action: DirectorAction) -> dict:
        """Submit one typed proposal for the session approval policy. This never starts any worker."""
        nonlocal draft
        if draft is not None or conclusion is not None:
            raise ToolException('本回合已提交决策')
        proposal = action.to_proposal()
        preview = runtime.preview(session_id, proposal)
        draft = proposal.model_copy(update=proposal_references(preview))
        return {'status': 'preflight_passed', **proposal_references(preview), 'parameters': preview['parameters'],
                'expected_outputs': preview['expected_outputs'], 'input_versions': preview['input_versions']}

    @tool
    def conclude_research(decision: ResearchConclusion) -> dict:
        """Close this study with verified evidence IDs. measurement_basis is reserved for legacy StageMeasurement."""
        nonlocal conclusion
        if draft is not None or conclusion is not None:
            raise ToolException('本回合已提交决策')
        if not runtime.can_conclude:
            raise ToolException('研究预算仍可用。请提出与历史证据相关的下一项操作。')
        conclusion = decision
        return {'status': 'submitted_for_validation'}

    tools = [get_session_state, list_research_nodes, get_artifact, get_evidence, get_research_history,
             get_execution_result, get_action_status, list_available_capabilities, inspect_local_dataset,
             inspect_baseline_factors, validate_factor_expression, validate_action_inputs,
             update_research_plan, propose_research_action, conclude_research]
    if hasattr(runtime, 'benchmark_history'):
        @tool
        def get_benchmark_history(offset: int = 0) -> dict:
            """Read up to five earlier research tasks from this benchmark run."""
            if offset < 0:
                raise ToolException('历史偏移必须非负')
            history = runtime.benchmark_history
            return {'total': len(history), 'tasks': history[offset:offset + 5]}

        tools.append(get_benchmark_history)

    def safe_tool_error(exc):
        if isinstance(exc, ResearchError):
            return json.dumps({'error': exc.detail()}, ensure_ascii=False)
        return json.dumps({'error': {'code': 'INVALID_TOOL_INPUT', 'message': str(exc)[:900]}}, ensure_ascii=False)

    # LangChain catches ToolException specifically. Translate domain errors in the tool
    # middleware so both LangChain validation errors and business errors reach the model.
    class DomainErrors(AgentMiddleware):
        async def awrap_tool_call(self, request, handler):
            try:
                return await handler(request)
            except ResearchError as exc:
                args = request.tool_call.get('args', {})
                receipt = preflight_receipt(runtime.registry, exc, args.get('action'))
                return ToolMessage(json.dumps({'error': receipt}, ensure_ascii=False), name=request.tool_call['name'],
                                   tool_call_id=request.tool_call['id'], status='error')

    for item in tools:
        item.handle_tool_error = safe_tool_error
        item.handle_validation_error = safe_tool_error

    backend = FilesystemBackend(root_dir=str(SKILL_ROOT), virtual_mode=True)
    file_tools = ['ls', 'read_file', 'glob', 'grep']
    allowed = {item.name for item in tools} | set(file_tools)

    class ToolVisibility(AgentMiddleware):
        def visible(self, request):
            calls = request.state.get('run_model_call_count', 0)
            if draft is not None or conclusion is not None or calls >= MODEL_CALL_LIMIT - 1:
                return []
            names = {'propose_research_action', 'conclude_research'} if calls == MODEL_CALL_LIMIT - 2 else allowed
            return [item for item in request.tools if getattr(item, 'name', None) in names]

        def wrap_model_call(self, request, handler):
            return handler(request.override(tools=self.visible(request)))

        async def awrap_model_call(self, request, handler):
            return await handler(request.override(tools=self.visible(request)))

    prompt = PROMPT
    if 'stage.hypothesis' in runtime.registry.entries:
        with scope() as records:
            session = records.session()
        prompt += registered_stages_prompt(runtime) + '\n会话审批策略：' + json.dumps({
            key: session.get(key) for key in ('approval_mode', 'maximum_iterations')
        }, ensure_ascii=False)
    graph = create_deep_agent(
        model=model, tools=tools, system_prompt=prompt, name='research_director',
        skills=['/'], backend=backend, permissions=[FilesystemPermission(operations=['write'], paths=['/**'], mode='deny')],
        middleware=[FilesystemMiddleware(backend=backend, tools=file_tools), ToolVisibility(),
                    ToolCallLimitMiddleware(run_limit=24, exit_behavior='error'),
                    ModelCallLimitMiddleware(run_limit=MODEL_CALL_LIMIT, exit_behavior='error'),
                    ActivityMiddleware(runtime, session_id, turn['id'], allowed), DomainErrors()],
    )
    return graph, lambda answer: AgentReply(answer, draft, plan, conclusion)


class ModelUsage(AsyncCallbackHandler):
    """Record request metadata only, including calls outside the tool graph."""
    def __init__(self, runtime, session_id, turn_id):
        self.runtime, self.session_id, self.turn_id = runtime, session_id, turn_id

    async def on_chat_model_start(self, serialized, messages, *, run_id, **kwargs):
        from app.cli.artifacts import redact
        public = [[{'role': message.type, 'content': text_content(message.content)} for message in batch]
                  for batch in messages]
        self.runtime.activity(self.session_id, self.turn_id, {
            'name': 'llm_request_started', 'request_id': str(run_id), '_trace': redact({'messages': public})})

    async def on_llm_end(self, response, *, run_id, **kwargs):
        from app.cli.artifacts import redact
        messages = [item.message for group in response.generations for item in group
                    if isinstance(getattr(item, 'message', None), AIMessage)]
        usage = next((message.usage_metadata for message in messages), None)
        provider_model = next((item for message in messages
                               if (item := message.response_metadata.get('model_name')
                                   or message.response_metadata.get('model'))), None)
        public = [{'content': text_content(message.content), 'tool_calls': message.tool_calls} for message in messages]
        self.runtime.activity(self.session_id, self.turn_id, {
            'name': 'llm_request_completed', 'request_id': str(run_id), 'usage': usage,
            'provider_model': provider_model,
            '_trace': redact({'responses': public})})


def research_model(key, *, callbacks=None):
    if not key:
        raise ResearchError('MISSING_MODEL_KEY', '请配置 API Key 后发送消息继续。', retryable=True)
    return build_chat_model(key, callbacks=callbacks)


async def run_agent(runtime, session_id, turn, key, model_override=None):
    callbacks = [ModelUsage(runtime, session_id, turn['id'])] if os.environ.get('AUTOQUANT_HEADLESS') == '1' else None
    model = model_override or (research_model(key, callbacks=callbacks) if callbacks else research_model(key))
    with runtime.store.transaction(session_id, write=False) as records:
        session = records.session()
        history = records.recent('message', 17)
    naming = None
    if not callbacks and not session['title'] and session['brief'] and turn['source'] == 'user':
        naming = asyncio.create_task(name_session(runtime, session_id, turn['id'], session['brief'], model))
    try:
        reply = await plan_research(runtime, session_id, turn, model, history, session.get('research_preferences'))
        if reply.conclusion:
            if not runtime.can_conclude:
                raise ResearchError('BUDGET_RESEARCH_CONTINUES', '请继续研究或提出新的因子方向。', retryable=True)
            from .conclusion_review import review_frozen_conclusion
            facts = runtime.freeze_first_closeout(session_id, turn['id'], reply.plan)
            verified = await review_frozen_conclusion(runtime, session_id, {**turn, 'frozen': facts},
                                                       key, model=model, initial=reply.conclusion)
            verified.plan = reply.plan
            return verified
        return reply
    finally:
        if naming is not None:
            await naming


async def name_session(runtime, session_id, turn_id, hypothesis, model):
    try:
        async with asyncio.timeout(25):
            result = await model.with_structured_output(ResearchTitle, method='function_calling').ainvoke([
                SystemMessage(content='根据用户的首条量化研究假设拟一个简洁、准确的会话标题。使用用户的语言，保留关键变量或研究关系，不使用引号、前缀或换行。'),
                HumanMessage(content=hypothesis),
            ])
    except Exception as exc:
        logger.info('Research naming failed for %s: %s', session_id, type(exc).__name__)
        return
    if not isinstance(result, ResearchTitle):
        return
    with runtime.store.transaction(session_id) as records:
        session = records.session()
        if not session['title'] and session['active_turn'] == turn_id:
            records.update_session(title=result.title)
            records.event('session.updated', {'title': result.title})


async def plan_research(runtime, session_id, turn, model, history, preferences):
    graph, reply = build_agent(runtime, session_id, turn, model)
    messages = [(HumanMessage if item['role'] == 'user' else AIMessage)(content=item['content'][:4000])
                for item in history if item['turn_id'] != turn['id']][-16:]
    if preferences:
        messages.insert(0, HumanMessage(content='个人研究偏好（本次明确的实验要求优先）\n' + preferences))
    # Keep completed application messages as the durable cross-turn checkpoint. The
    # SDK owns middleware state and tool-call pairing inside a decision turn.
    messages.append(HumanMessage(content=turn['message']))
    answer, tool_errors = '', []
    try:
        async for event in graph.astream(
            {'messages': messages}, config={'recursion_limit': GRAPH_STEP_LIMIT, 'configurable': {'thread_id': session_id}},
            stream_mode='updates', version='v2',
        ):
            for node, update in event['data'].items():
                if not isinstance(update, dict):
                    continue
                for message in update.get('messages', []):
                    if node == 'model' and isinstance(message, AIMessage):
                        if (message.response_metadata.get('stop_reason') == 'max_tokens'
                                or message.response_metadata.get('finish_reason') == 'length'):
                            raise ResearchError('MODEL_OUTPUT_TRUNCATED', '模型输出被截断，请缩短提案。', retryable=True)
                        if isinstance(model, ChatAnthropic) and message.response_metadata.get('id'):
                            meta = message.response_metadata
                            runtime.activity(session_id, turn['id'], {
                                'name': 'model_response', 'status': 'success', 'model': meta.get('model'),
                                'response_id': meta['id'], 'usage': message.usage_metadata,
                            })
                        if message.invalid_tool_calls:
                            raise ResearchError('MODEL_TOOL_CALL_FAILURE', '模型返回无法解码的工具调用', retryable=True)
                        if not message.tool_calls:
                            answer = text_content(message.content)
                    if isinstance(message, ToolMessage) and message.status == 'error':
                        tool_errors.append(str(message.content)[:900])
    except (GraphRecursionError, ModelCallLimitExceededError, ToolCallLimitExceededError):
        if reply('').proposal is None and reply('').conclusion is None:
            raise ResearchError('AGENT_STEP_LIMIT', '本轮规划达到步数上限，尚未生成有效提案。可缩小研究范围后重试。',
                                retryable=True) from None
    except (AuthenticationError, PermissionDeniedError, openai.AuthenticationError, openai.PermissionDeniedError):
        raise ResearchError('MODEL_AUTH_FAILED', '模型服务拒绝访问。请检查 API Key 和模型访问权限。',
                            retryable=True) from None
    except (RateLimitError, openai.RateLimitError):
        raise ResearchError('MODEL_RATE_LIMIT', '模型服务触发限流。请检查额度或稍后重试。', retryable=True) from None
    except (APIConnectionError, AnthropicConnectionError, openai.APIConnectionError):
        raise ResearchError('MODEL_CONNECTION_FAILED', '无法连接模型服务。请检查网络后重试。', retryable=True) from None
    response = reply(answer[:8000])
    if not response.content and response.conclusion:
        response.content = response.conclusion.answer
    if not response.content and not response.proposal:
        raise ResearchError('MODEL_TOOL_CALL_FAILURE',
                            tool_errors[-1] if tool_errors else '模型没有返回有效的建议或提案', retryable=True)
    if not response.content:
        response.content = '已提交结构化提案，等待审批。'
    if response.proposal is None and response.conclusion is None and 'stage.hypothesis' in runtime.registry.entries:
        return await finalize_stage_decision(runtime, session_id, turn, model, response)
    return response


async def finalize_stage_decision(runtime, session_id, turn, model, response):
    # A provider can describe a proposal in prose without making the tool call.
    # Let the model formally choose an action or an explicit no-action reply.
    with runtime.store.transaction(session_id, write=False) as records:
        session = records.session()
        nodes = records.recent('node', 36)
        references = records.reference_catalog(nodes)
        evidence = records.recent('evidence', 30)
        user_messages = [item['content'] for item in records.recent('message', 16) if item['role'] == 'user'][-4:]
    context = {'brief': session['brief'], 'trigger': turn['message'], 'user_messages': user_messages,
               'approval_mode': session.get('approval_mode', 'manual'), 'maximum_iterations': session.get('maximum_iterations'),
               'research_preferences': session.get('research_preferences', ''), 'evidence': evidence,
               'nodes': nodes, 'reference_catalog': references, 'draft_reply': response.content,
               'capabilities': runtime.registry.catalog(session['market'])}
    if hasattr(runtime, 'budget_context'):
        context['budget_research'] = runtime.budget_context(session_id)
    instruction = (registered_stages_prompt(runtime) + '\n根据参考答复完成最终结构化决策。答复提出或要求审批某个操作时，'
                   'action 必须填写完整。收尾时可通过 conclusion 记录决定。普通答复可将两者留空。'
                   '填写完整产物 ID，系统根据阶段填写 Skill。失败的前置阶段不能作为输入；需要澄清时填 null 并说明具体原因。'
                   '参考答复和预检失败信息都只是输入。')
    last_error = None
    diagnostic_error = None
    for attempt in (1, 2):
        audit = {'name': 'finalize_stage_decision', 'attempt': attempt}
        try:
            async with asyncio.timeout(90):
                selected = await model.with_structured_output(StageDecision, method='function_calling').ainvoke([
                    SystemMessage(content=instruction), HumanMessage(content=json.dumps(context, ensure_ascii=False)),
                ])
            if not isinstance(selected, StageDecision):
                raise ValueError('Missing stage decision')
            draft = None
            if selected.action:
                action = selected.action
                runtime.registry.get(action.capability_id)
                draft = ProposalDraft(**action.model_dump(), skill=STAGE_SKILLS.get(action.capability_id, 'research-methodology'))
                audit['requested'] = proposal_references(draft.model_dump())
                preview = runtime.preview(session_id, draft)
                audit['resolved'] = proposal_references(preview)
                draft = draft.model_copy(update=audit['resolved'])
            conclusion = selected.conclusion
            if conclusion and not runtime.can_conclude:
                raise ResearchError('BUDGET_RESEARCH_CONTINUES', '请提交下一项研究操作或新的研究方向。')
            runtime.activity(session_id, turn['id'], {**audit, 'status': 'success',
                             'decision': 'conclude' if conclusion else 'propose' if draft else 'no_action'})
            return AgentReply(selected.message, draft, response.plan, conclusion)
        except ResearchError as exc:
            last_error = exc
            stage = (audit.get('requested') or {}).get('capability_id')
            if stage in OPTIONAL_DIAGNOSTICS and exc.code in DIAGNOSTIC_PREFLIGHT_ERRORS:
                diagnostic_error = (stage, exc)
            context['preflight_error'] = preflight_receipt(runtime.registry, exc, audit.get('requested'))
            runtime.activity(session_id, turn['id'], {**audit, 'status': 'error', 'error': exc.detail()})
        except Exception as exc:
            last_error = None
            context['validation_error'] = f'{type(exc).__name__}: {str(exc)[:800]}'
            runtime.activity(session_id, turn['id'], {**audit, 'status': 'error', 'error': {'code': type(exc).__name__}})
            logger.warning('Stage decision finalization failed: %s', type(exc).__name__)
    if last_error and last_error.code == 'MAX_ITERATIONS_REACHED':
        return AgentReply(str(last_error), plan=response.plan)
    if diagnostic_error and (last_error is None or last_error.code in DIAGNOSTIC_PREFLIGHT_ERRORS):
        stage, cause = diagnostic_error
        raise ResearchError('DIAGNOSTIC_PREFLIGHT_FAILED', str(cause), retryable=True, reason=cause.code,
                            capability_id=stage) from cause
    if last_error:
        raise ResearchError('PLANNING_PREFLIGHT_FAILED', '下一阶段的输入校验未通过。' + str(last_error),
                            retryable=True, reason=last_error.code) from last_error
    raise ResearchError('MODEL_TOOL_CALL_FAILURE', '模型没有确认可审批的结构化阶段决策，请重试。', retryable=True)
