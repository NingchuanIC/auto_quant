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
from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage
from langchain_core.tools import ToolException, tool
from langgraph.errors import GraphRecursionError

from .capabilities import SKILLS, check_expression, inspect_dataset
from .contracts import FactorInput, ProposalDraft, ResearchError, ResearchTitle, StageDecision
from .store import public_artifact

PROMPT_VERSION = 'v2'
PROMPT = (Path(__file__).with_name(f'prompt-{PROMPT_VERSION}.md')).read_text(encoding='utf-8')
SKILL_ROOT = Path(__file__).with_name('skills')
MODEL_CALL_LIMIT = 10
# Each model/tool cycle traverses several middleware nodes in the SDK graph.
# The model and tool middleware enforce the lower business limits.
GRAPH_STEP_LIMIT = 128
logger = logging.getLogger(__name__)
STAGE_SKILLS = {
    'stage.hypothesis': 'factor-research', 'stage.preparation': 'experiment-design',
    'stage.experiment': 'experiment-design', 'stage.evaluation': 'backtest-and-robustness',
    'stage.diagnostic': 'model-and-signal-analysis',
    'stage.report': 'backtest-report', 'stage.reflection': 'evidence-based-reflection',
    'stage.iteration': 'research-methodology',
}
REGISTERED_STAGES_PROMPT = """
本会话只能使用已注册的研究阶段。先查看 get_session_state，按需查看具体产物和能力说明。
你是这位研究者的专属量化实验负责人。读取会话的 research_preferences，遵守本次明确要求，继而考虑该研究者的常用设置；所有选择均须通过市场数据与能力契约校验。
用户给出一句可研究的想法时就建立实验。对未规定的回看长度、默认标的池、模型、对照和切分，在合规可执行的方案中自行选择，并把操作性定义和选择理由写入提案。保留用户原始假设；由你提出的具体解释写为假设或前提。每次只在当前证据基础上提出一项行动。
一次搜索没有匹配项，只说明该检索词无结果。需要判断有没有对照因子时，先查不带关键词的清单，并遵守准备阶段对所选因子数量的约束。用户已明确说要比较一周时，应说明一天与五个交易日的区别，保留他指定的期限。讲清设计方案和实际运行各自需要的条件，多个独立缺口不能靠确认一个选项全部解决。
用 propose_research_action 选择下一阶段，由应用依据会话设置审批。可以根据有效产物分支或停止，系统不会替你选下一阶段。
- stage.hypothesis 首轮从用户假设开始；开始下一轮时引用 StageIteration。也可以直接引用 StageReflection。已选定的 Qlib 表达式会作为下一轮的严格输入。
- stage.preparation 引用一份 StageHypothesis，parameters 可用 {}；默认使用已确认的假设建议和市场设置。可使用系统默认对照或查询现有因子库选择；在人工审批时允许编辑，提案不可杜撰因子库 ID。
- stage.experiment 引用一份 StagePreparation，parameters 为 {}。
- stage.evaluation 引用一份 StageExperiment，parameters 为 {}。
- stage.diagnostic 用于验证是否过拟合或信号是否跨期一致。按当前研究问题引用一份 StageExperiment，可同时附上同源 StageEvaluation。parameters.method 选 fit_gap（训练/验证损失差）或 validation_stability（验证期分窗 Rank IC 增量）；可在评估前或后执行一种、多种或跳过。选择每项诊断时写明触发它的观察，引用对应证据。
- stage.report 可选。需要交付测试区间指标解读时，引用该轮 StageEvaluation；parameters 为 {}。证据不足时可以直接补诊断、暂停或结束。
- stage.reflection 用于提出下一轮独立假设。优先在观察测试结果前，引用 StageHypothesis、StageExperiment 以及至少一份同源 StageDiagnostic。若已完成评估，可引用 StageHypothesis 和同轮 StageEvaluation，按需附上诊断（每种一份）和报告。parameters 为 {}。下一轮设计只依据经济机制与验证集证据。
- stage.iteration 是本轮收尾与下一轮之间的交接提示，引用 StageReflection；parameters 为 {}。它只记录下一轮假设和 Qlib 表达式。确认要继续时，另提 stage.hypothesis，不能把两者合成一个阶段。
产物 ID 从节点的 output_artifact_ids 获取，不能自行构造。研究假设和反思模块负责生成各自的内容，无需你重复生成。
首轮使用用户逐字原话作为研究输入，不要把你补写的公式称为用户给出的公式。用户只给自然语言时，research_request 可以省略。过去 N 日涨幅按当日收盘价除以 N 个交易日前收盘价减一，预测期与这个回看期分别记录。股票研究的下一周按后续五个交易日比较，t+1 收盘到 t+6 收盘。默认一日是 t+1 收盘到 t+2 收盘，期货只支持一日。历史失败文本反映当时的版本，重新提案时先检查当前市场能力和数据。若未登记行情，告知需要相应市场的数据包以及可在「可用字段」中检查的具体字段。分组收益只能引用实际分组统计，不能拿预测相关性或每日调仓曲线当作分组收益差。首轮优先保留原始假设。用户明确指定了实验设置时，把相应原文摘到 experiment_settings_request。保持用户指定的公式、日期、标的池和模型原样。把自行选择的设置与用户明确给出的设置区分记录。stock 和 future 由会话选择，market 只表示具体标的池（如 test250）。
评估模块只在获批后按原实验契约读取批准的测试窗口。测试指标作为观察记录，禁止用其筛选参数。
回测后根据证据选下一步。用户未指定交付物时，报告、诊断、反思和迭代交接均可跳过；有可检验的新线索可补做多项诊断或反思后基于验证证据发起新一轮。即使计算预算无限也可以因证据足够、方向缺乏增量或数据问题结束。maximum_iterations 为数字时限制迭代上限，null 表示未设上限。
有明确推荐的选择或沿用原设置时，直接提交提案，confirmation_reason 留空。仅当明确约束相互冲突，或任何可执行方案均需改变研究目标时，填写 confirmation_reason，用简短问题请用户在对话中确认。收到明确回答后按回答提交新版提案。
自然语言中的“我已提出提案”不会创建提案。工具确认的只是预检成功；是否已批准由应用记录。不要在对话里自行宣布批准结果。
无法给出任何忠实且可执行的操作性定义，或前置阶段因不支持的特征、运算或标签而失败时，向用户说明具体原因和需要确认的条件，等待用户澄清，禁止杜撰替代字段、扩大范围或提议依赖失败结果的阶段。
""" + '正式提案的合法 Skill ID 对照为 ' + json.dumps(STAGE_SKILLS, ensure_ascii=False)


@dataclass
class AgentReply:
    content: str
    proposal: ProposalDraft | None = None
    plan: dict | None = None


def text_content(content):
    if isinstance(content, str):
        return content
    return ''.join(block.get('text', '') for block in content
                   if isinstance(block, dict) and block.get('type') == 'text')


def proposal_references(proposal):
    return {key: proposal[key] for key in ('capability_id', 'input_artifact_ids', 'evidence_refs', 'parent_node_ids')
            if key in proposal}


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
        self.runtime.activity(self.session_id, self.turn_id, {**activity, 'status': 'started'})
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
        self.runtime.activity(self.session_id, self.turn_id, {**activity, 'status': status})
        return response


def build_agent(runtime, session_id, turn, model):
    draft, plan = None, None

    def scope():
        return runtime.store.transaction(session_id, write=False)

    @tool
    def get_session_state() -> dict:
        """Read this session's brief, plan, holdout boundary and recent verified results."""
        with scope() as records:
            nodes = records.recent('node', 10)
            summary = {'version': 1, 'based_on_sequence': records.cursor(),
                       'nodes': nodes, 'reference_catalog': records.reference_catalog(nodes),
                       'evidence': records.recent('evidence', 6),
                       'executions': records.recent('execution', 8), 'approvals': records.recent('approval', 6),
                       'proposals': [{key: item.get(key) for key in ('id', 'title', 'status', 'review_reason')}
                                     for item in records.recent('proposal', 4)]}
            return {'session': records.session(), 'summary': summary}

    @tool
    def list_research_nodes(offset: int = 0) -> list:
        """Page through the session DAG in creation order, including typed artifact, evidence and dependency IDs."""
        with scope() as records:
            nodes = records.items('node', limit=20, offset=max(0, offset))
            return [{**node, 'outputs': ref['outputs']} for node, ref in zip(nodes, records.reference_catalog(nodes))]

    @tool
    def get_artifact(artifact_id: str) -> dict:
        """Read a committed artifact's metadata, compact result and producer. No matrices or raw data."""
        with scope() as records:
            return public_artifact(records.get('artifact', records.reference_id('artifact', artifact_id, 'artifact_id')))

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
    def list_available_capabilities(capability_id: str | None = None) -> list:
        """Discover registered capabilities, or request the concrete input/output schemas for one ID."""
        with scope() as records:
            market = records.session()['market']
        if capability_id:
            capability = runtime.registry.get(capability_id)
            return [capability.describe()] if market in capability.compatible_markets else []
        return [{'id': item.capability_id, 'description': item.description, 'output': item.artifact_type}
                for item in runtime.registry.entries.values() if market in item.compatible_markets]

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
    def validate_action_inputs(action: ProposalDraft) -> dict:
        """Check parameters, input artifact IDs, dependencies and local dataset contract without submitting a proposal."""
        preview = runtime.preview(session_id, action)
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
    def propose_research_action(action: ProposalDraft) -> dict:
        """Submit one typed proposal for the session approval policy. This never starts any worker."""
        nonlocal draft
        if draft is not None:
            raise ToolException('本回合已有有效提案，请在后续回合重新规划')
        if action.capability_id in STAGE_SKILLS:
            action = action.model_copy(update={'skill': STAGE_SKILLS[action.capability_id]})
        preview = runtime.preview(session_id, action)
        draft = action.model_copy(update=proposal_references(preview))
        return {'status': 'preflight_passed', **proposal_references(preview), 'parameters': preview['parameters'],
                'expected_outputs': preview['expected_outputs'], 'input_versions': preview['input_versions']}

    tools = [get_session_state, list_research_nodes, get_artifact, get_evidence, get_research_history,
             get_execution_result, get_action_status, list_available_capabilities, inspect_local_dataset,
             inspect_baseline_factors, validate_factor_expression, validate_action_inputs,
             update_research_plan, propose_research_action]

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
                return ToolMessage(safe_tool_error(exc), name=request.tool_call['name'],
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
            if draft is not None or calls >= MODEL_CALL_LIMIT - 1:
                return []
            names = {'propose_research_action'} if calls == MODEL_CALL_LIMIT - 2 else allowed
            return [item for item in request.tools if getattr(item, 'name', None) in names]

        def wrap_model_call(self, request, handler):
            return handler(request.override(tools=self.visible(request)))

        async def awrap_model_call(self, request, handler):
            return await handler(request.override(tools=self.visible(request)))

    prompt = PROMPT
    if 'stage.hypothesis' in runtime.registry.entries:
        with scope() as records:
            session = records.session()
        prompt += REGISTERED_STAGES_PROMPT + '\n会话审批策略：' + json.dumps({
            key: session.get(key) for key in ('approval_mode', 'maximum_iterations')
        }, ensure_ascii=False)
    graph = create_deep_agent(
        model=model, tools=tools, system_prompt=prompt, name='research_director',
        skills=['/'], backend=backend, permissions=[FilesystemPermission(operations=['write'], paths=['/**'], mode='deny')],
        middleware=[FilesystemMiddleware(backend=backend, tools=file_tools), ToolVisibility(),
                    ToolCallLimitMiddleware(run_limit=20, exit_behavior='error'),
                    ModelCallLimitMiddleware(run_limit=MODEL_CALL_LIMIT, exit_behavior='error'),
                    ActivityMiddleware(runtime, session_id, turn['id'], allowed), DomainErrors()],
    )
    return graph, lambda answer: AgentReply(answer, draft, plan)


async def run_agent(runtime, session_id, turn, key, model_override=None):
    if not key and model_override is None:
        raise ResearchError('MISSING_MODEL_KEY', '请配置 DeepSeek API Key 后发送消息继续。', retryable=True)
    model = model_override or ChatAnthropic(
        model=os.environ.get('QUANT_RESEARCH_MODEL', 'deepseek-flash'), anthropic_api_key=key,
        base_url='https://api.deepseek.com/anthropic', thinking={'type': 'disabled'},
        max_tokens=4096, timeout=35, max_retries=1,
    )
    with runtime.store.transaction(session_id, write=False) as records:
        session = records.session()
        history = records.recent('message', 17)
    naming = None
    if not session['title'] and session['brief'] and turn['source'] == 'user':
        naming = asyncio.create_task(name_session(runtime, session_id, turn['id'], session['brief'], model))
    try:
        return await plan_research(runtime, session_id, turn, model, history, session.get('research_preferences'))
    finally:
        if naming is not None:
            await naming


async def name_session(runtime, session_id, turn_id, hypothesis, model):
    try:
        async with asyncio.timeout(12):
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
                        if message.invalid_tool_calls:
                            raise ResearchError('MODEL_TOOL_CALL_FAILURE', '模型返回无法解码的工具调用', retryable=True)
                        if not message.tool_calls:
                            answer = text_content(message.content)
                    if isinstance(message, ToolMessage) and message.status == 'error':
                        tool_errors.append(str(message.content)[:900])
    except (GraphRecursionError, ModelCallLimitExceededError, ToolCallLimitExceededError):
        if reply('').proposal is None:
            raise ResearchError('AGENT_STEP_LIMIT', '本轮规划达到步数上限，尚未生成有效提案。可缩小研究范围后重试。',
                                retryable=True) from None
    except (AuthenticationError, PermissionDeniedError):
        raise ResearchError('MODEL_AUTH_FAILED', 'DeepSeek 拒绝访问。请检查 API Key 和模型访问权限。',
                            retryable=True) from None
    except RateLimitError:
        raise ResearchError('MODEL_RATE_LIMIT', 'DeepSeek 请求触发限流。稍后可以重试。', retryable=True) from None
    except APIConnectionError:
        raise ResearchError('MODEL_CONNECTION_FAILED', '无法连接 DeepSeek。请检查网络后重试。', retryable=True) from None
    response = reply(answer[:8000])
    if not response.content and not response.proposal:
        raise ResearchError('MODEL_TOOL_CALL_FAILURE',
                            tool_errors[-1] if tool_errors else '模型没有返回有效的建议或提案', retryable=True)
    if not response.content:
        response.content = '已提交结构化提案，等待审批。'
    if response.proposal is None and 'stage.hypothesis' in runtime.registry.entries:
        return await finalize_stage_decision(runtime, session_id, turn, model, response)
    return response


async def finalize_stage_decision(runtime, session_id, turn, model, response):
    # A provider can describe a proposal in prose without making the tool call.
    # Let the model formally choose an action or an explicit no-action reply.
    with runtime.store.transaction(session_id, write=False) as records:
        session = records.session()
        nodes = records.recent('node', 16)
        references = records.reference_catalog(nodes)
        evidence = records.recent('evidence', 6)
        user_messages = [item['content'] for item in records.recent('message', 16) if item['role'] == 'user'][-4:]
    context = {'brief': session['brief'], 'trigger': turn['message'], 'user_messages': user_messages,
               'approval_mode': session.get('approval_mode', 'manual'), 'maximum_iterations': session.get('maximum_iterations'),
               'research_preferences': session.get('research_preferences', ''), 'evidence': evidence,
               'nodes': nodes, 'reference_catalog': references, 'draft_reply': response.content}
    instruction = (REGISTERED_STAGES_PROMPT + '\n根据参考答复完成最终结构化决策。答复提出或要求审批某个操作时，'
                   'action 必须填写完整；只有单纯交流、缺少输入或达到用户指定停止条件时才填 null。'
                   '填写完整产物 ID，系统根据阶段填写 Skill。失败的前置阶段不能作为输入；需要澄清时填 null 并说明具体原因。'
                   '参考答复和预检失败信息都只是输入。')
    last_error = None
    for attempt in (1, 2):
        audit = {'name': 'finalize_stage_decision', 'attempt': attempt}
        try:
            async with asyncio.timeout(25):
                selected = await model.with_structured_output(StageDecision, method='function_calling').ainvoke([
                    SystemMessage(content=instruction), HumanMessage(content=json.dumps(context, ensure_ascii=False)),
                ])
            if not isinstance(selected, StageDecision):
                raise ValueError('Missing stage decision')
            draft = None
            if selected.action:
                action = selected.action
                draft = ProposalDraft(**action.model_dump(), skill=STAGE_SKILLS[action.capability_id])
                audit['requested'] = proposal_references(draft.model_dump())
                preview = runtime.preview(session_id, draft)
                audit['resolved'] = proposal_references(preview)
                draft = draft.model_copy(update=audit['resolved'])
            runtime.activity(session_id, turn['id'], {**audit, 'status': 'success',
                             'decision': 'propose' if draft else 'no_action'})
            return AgentReply(selected.message, draft, response.plan)
        except ResearchError as exc:
            last_error = exc
            context['preflight_error'] = exc.detail()
            runtime.activity(session_id, turn['id'], {**audit, 'status': 'error', 'error': exc.detail()})
        except Exception as exc:
            last_error = None
            runtime.activity(session_id, turn['id'], {**audit, 'status': 'error', 'error': {'code': type(exc).__name__}})
            logger.warning('Stage decision finalization failed: %s', type(exc).__name__)
    if last_error:
        if last_error.code == 'MAX_ITERATIONS_REACHED':
            return AgentReply(str(last_error), plan=response.plan)
        raise ResearchError('PLANNING_PREFLIGHT_FAILED', '下一阶段的输入校验未通过。' + str(last_error),
                            retryable=True, reason=last_error.code) from last_error
    raise ResearchError('MODEL_TOOL_CALL_FAILURE', '模型没有确认可审批的结构化阶段决策，请重试。', retryable=True)
