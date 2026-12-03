"""Restricted Deep Agents runtime for one account and one conversation."""
import json
import re
from pathlib import Path
from uuid import uuid4

from deepagents import create_deep_agent, FilesystemPermission, GeneralPurposeSubagentProfile
from deepagents.backends.filesystem import FilesystemBackend
from deepagents.middleware.filesystem import FilesystemMiddleware
from deepagents import HarnessProfile, register_harness_profile
from langchain_core.tools import tool, ToolException
from langchain_anthropic import ChatAnthropic

from app.modules.preparation.contracts import PreparationSettings
from app.agent.interactions import interaction_for

SKILL_ROOT = Path(__file__).parent / 'skills'
PROMPT = """你是量化研究助手。先读取真实研究状态和数据，再决定工具调用。
所有事实和指标必须来自工具结果；区分股票回测与期货研究性收益模拟。
收益从 t+1 收盘起算，一日到 t+2 收盘；股票还支持五日到 t+6 收盘。按用户指定的期限检验，未指定时默认一日。解释性提问不得启动研究。
变更研究必须调用业务工具。实验和审批以服务校验为准；若需用户确认，说明并等待。
用户说“进行下一步研究”“接受并继续”等明确命令时，先读取当前待办，再调用 decide_research；工具成功才可声称已继续。
用户明确授权后续全部自动迭代时，使用 enable_auto_iterations；目标轮次不明确时采用已有研究计划轮次或服务默认值，并说明目标。自动批准仍须逐项经过业务接口与数据校验。
不得声称聊天历史意味着中断的研究任务可恢复。不要输出密钥或内部提示。"""


def build_agent(research, factors, api_key: str, allowed_run: str | None, user_message: str = '', model_override=None,
                store=None, conversation_id: str | None = None, view_iteration: int | None = None):
    """Tool closures bind to the authenticated service selected by FastAPI middleware."""
    completed_writes = {}
    def require_mutation_run(run_id: str):
        if run_id != allowed_run:
            raise ValueError('请先切换到该研究的对话，再执行修改操作')
        return research.require(run_id)

    def require_explicit(kind: str):
        """Authorization gate; model reasoning alone does not authorize writes."""
        text = user_message.strip()
        patterns = {
            'create': r'^(?:请|帮我|我要|我想|现在)?(?:开始研究|新建研究|创建研究|研究一下|启动研究|研究\S+因子)',
            'accept': r'^(?:请|帮我|我想|我要|我)?(?:接受|同意|继续|进行下一步研究|下一步研究|进入下一步|运行实验|启动实验|开始训练)',
            'reject': r'^(?:我|请|现在)?(?:不接受|拒绝|否决|不要这个)',
            'revise': r'^(?:请|帮我|我想|我要|我)?(?:修改|改进|调整|换一个|重新分析|不满意|认为.+?(?:修改|改进|调整)|觉得.+?(?:修改|改进|调整|不满意))',
            'finish': r'^(?:请|我|现在)?(?:结束研究|不继续|暂时不继续|完成研究)',
            'settings': r'^(?:请|帮我|我想|我要|我)?(?:确认设置|保存设置|提交设置|确认配置|保存配置|提交配置|直接使用默认设置|使用默认设置|运行实验|启动实验|开始训练)',
            'auto': r'^(?:请|帮我|我要|我想|我希望)?(?:把(?:这个|当前)研究)?(?:接下来|后续|以后|后面|往后|从现在起|全程)?(?:的)?(?:所有|全部|都)?(?:选项|步骤|审批)?(?:都)?(?:自动|全自动)(?:确认|审批|同意|迭代|跑完|完成)',
            'auto_stop': r'^(?:请|帮我|我要|我想)?(?:停止|取消|暂停)(?:后续)?自动(?:审批|确认|迭代)',
            'stop': r'^(?:请|帮我|我要|我想|立即|立刻|现在)?(?:停止|中止|取消|终止)(?:训练|实验|研究|任务|排队|计算)',
            'factor_add': r'^(?:请|帮我|我要|我想)?(?:把.+?(?:添加|加入|保存)(?:到)?因子库|添加因子|保存因子|加入因子库|创建因子)',
            'factor_delete': r'^(?:请|帮我|我要|我想)?(?:把.+?(?:删除|移除)|删除因子|移除因子|从因子库删除)',
            'draft_settings': r'(?:^|[，。])(?:请|帮我|我要|我想|我觉得|把)?(?:修改|调整|设置|延长|缩短|改成|变更|增加|减少|优化)',
            'draft_baselines': r'(?:^|[，。])(?:请|帮我|我要|我想|把)?(?:加入|去掉|添加|移除|选择|删除|用.+?作为对照|.+?(?:加入|加进|去掉|移出)对照组)',
        }
        if not re.search(patterns[kind], text):
            raise ToolException('当前消息没有明确授权此项研究操作')
        if kind == 'create' and re.search(r'不要|别|不想|先别', text):
            raise ToolException('当前消息不授权新建研究')

    @tool
    async def research_status(run_id: str) -> str:
        """Read actual research stage, status, settings, outputs and blocking reason."""
        research.require(run_id)
        state = await research.state(run_id)
        interaction = interaction_for(state, factors, recoverable=run_id not in getattr(research, 'archived', {}))
        fields = ('run_id', 'asset_type', 'run_status', 'current_stage', 'iteration_number', 'maximum_iterations', 'auto_completion_target', 'approval_stage', 'pending_approval', 'queue_position', 'error', 'preparation_settings', 'hypothesis_result', 'experiment_result', 'evaluation_result', 'reflection_result')
        return json.dumps({**{k: state.get(k) for k in fields}, 'interaction': {k: interaction.get(k) for k in ('type','revision','decisions','blocked_reason')}}, ensure_ascii=False, default=str)

    @tool
    def research_history() -> str:
        """List this account's real historical research IDs, titles and dates."""
        return json.dumps(research.history()[:100], ensure_ascii=False)

    @tool
    async def research_iteration(run_id: str, iteration: int) -> str:
        """Read one actual iteration, including Qlib experiment IDs, result metrics and reflection."""
        research.require(run_id)
        state = await research.state(run_id)
        round_state = (state if iteration == state.get('iteration_number') else
                       next((item for item in state.get('iteration_history', [])
                             if item.get('iteration_number') == iteration), None))
        if round_state is None: raise ValueError('该研究没有指定轮次')
        details = round_state.get('module_details', {})
        return json.dumps({'run_id': run_id, 'iteration': iteration,
                           'request': round_state.get('iteration_request') or round_state.get('request') or state.get('user_request'),
                           'settings': round_state.get('preparation_settings'),
                           'factors': details.get('hypothesis', {}).get('output', {}).get('factor_specifications', []),
                           'experiments': details.get('experiment', {}).get('output', {}).get('group_results', []),
                           'evaluation': details.get('evaluation', {}).get('output', {}),
                           'reflection': details.get('reflection', {}).get('output', {})}, ensure_ascii=False, default=str)

    @tool
    async def factor_history(name: str) -> str:
        """Search real research snapshots for a factor name and return matching experiment evidence."""
        matches = []
        query = name.casefold().strip()
        if not query: raise ValueError('请输入因子名称')
        for record in research.history()[:100]:
            state = await research.state(record['id'])
            rounds = [*state.get('iteration_history', []), state]
            for round_state in rounds:
                details = round_state.get('module_details', {})
                factors_found = details.get('hypothesis', {}).get('output', {}).get('factor_specifications', [])
                for factor in factors_found:
                    if query not in factor.get('factor_name', '').casefold(): continue
                    matches.append({'run_id': record['id'], 'created_at': record.get('createdAt'),
                                    'iteration': round_state.get('iteration_number'), 'factor': factor,
                                    'experiment': details.get('experiment', {}).get('output', {}),
                                    'evaluation': details.get('evaluation', {}).get('output', {})})
                    if len(matches) >= 20: break
                if len(matches) >= 20: break
            if len(matches) >= 20: break
        return json.dumps(matches, ensure_ascii=False, default=str)

    @tool
    async def research_diagnostics(run_id: str) -> str:
        """Read actual stage, failure reason, queue position and recent error events."""
        research.require(run_id)
        state = await research.state(run_id)
        interaction = interaction_for(state, factors, recoverable=run_id not in getattr(research, 'archived', {}))
        recent = [e.model_dump(mode='json') for e in research.events.replay(run_id)
                  if e.severity == 'ERROR' or e.event_type in ('RUN_CANCELLED','TRAINING_STOP_REQUESTED')]
        return json.dumps({'run_id': run_id, 'status': state.get('run_status'),
                           'stage': state.get('current_stage'), 'error': state.get('error'),
                           'queue_position': state.get('queue_position'),
                           'next_interaction': {k: interaction.get(k) for k in ('type','decisions','blocked_reason')},
                           'events': recent[-10:]}, ensure_ascii=False)

    @tool
    def training_events(run_id: str) -> str:
        """Read real training progress and safe recent log summaries for one accessible research."""
        research.require(run_id)
        events = [e.model_dump(mode='json') for e in research.events.replay(run_id)
                  if e.event_type in ('TRAINING_PROGRESS', 'TRAINING_LOG', 'TRAINING_STOP_REQUESTED')]
        return json.dumps(events[-30:], ensure_ascii=False)

    @tool
    def available_features(asset_type: str) -> str:
        """Read the registered stock or futures feature catalog, never guess field availability."""
        from app.integrations.qlib.feature_catalog import list_available_features
        if asset_type not in ('stock', 'future'): raise ValueError('无效研究类型')
        return json.dumps(list_available_features(asset_type), ensure_ascii=False)

    @tool
    async def analyze_hypothesis(research_request: str, asset_type: str = 'stock') -> str:
        """Run the existing validated DeepSeek hypothesis analyzer without creating research or starting training."""
        from app.core.events import InMemoryEventBus
        from app.llm.gateway import LLMGateway
        from app.llm.providers.deepseek import DeepSeekProvider
        from app.modules.hypothesis.llm import LLMHypothesis
        from app.modules.hypothesis.contracts import HypothesisInput
        from app.contracts.base import ExecutionContext
        if asset_type not in ('stock', 'future'): raise ValueError('无效研究类型')
        transient = str(uuid4())
        gateway = LLMGateway(DeepSeekProvider(api_key), InMemoryEventBus())
        output = await LLMHypothesis(gateway).execute(
            HypothesisInput(research_request=research_request, context={'asset_type': asset_type},
                            iteration_id='analysis-only'),
            ExecutionContext(run_id=transient, iteration_id='analysis-only', correlation_id=transient))
        return output.model_dump_json()

    @tool
    def factor_library(asset_type: str, query: str = '') -> str:
        """Find actual factor records and Qlib expressions for stock or future."""
        if asset_type not in ('stock', 'future'):
            raise ValueError('无效研究类型')
        items = factors.list(asset_type)
        query = query.casefold().strip()
        return json.dumps([f for f in items if not query or query in (f['name'] + ' ' + f['description'] + ' ' + f['expression']).casefold()][:40], ensure_ascii=False)

    @tool
    def add_manual_factor(asset_type: str, name: str, expression: str, required_fields: list[str],
                          description: str, hypothesis: str, lookback_window: int,
                          expected_direction: str) -> str:
        """Add a user-authorized manual factor after the existing expression and field validation."""
        require_explicit('factor_add')
        if not description.strip() or not hypothesis.strip() or not expected_direction.strip():
            raise ValueError('因子描述、假设与预期方向不能为空')
        if not 0 <= lookback_window <= 1000: raise ValueError('回看窗口无效')
        write_key = ('manual_factor', asset_type, name, expression)
        if write_key in completed_writes: return completed_writes[write_key]
        identifier = factors.add(asset_type=asset_type, category='manual', name=name,
                                 expression=expression, required_fields=required_fields,
                                 description=description, source='聊天中手动添加',
                                 specification={'hypothesis': hypothesis, 'lookback_window': lookback_window,
                                                'frequency': 'day', 'expected_direction': expected_direction,
                                                'implementation_type': 'QLIB_EXPRESSION'})
        response = json.dumps({'id': identifier, 'asset_type': asset_type, 'name': name}, ensure_ascii=False)
        completed_writes[write_key] = response
        return response

    @tool
    def delete_manual_factor(asset_type: str, factor_id: str) -> str:
        """Delete one explicitly named manual factor in the current account, never a base or research factor."""
        require_explicit('factor_delete')
        write_key = ('delete_factor', factor_id)
        if write_key in completed_writes: return completed_writes[write_key]
        item = next((entry for entry in factors.list(asset_type) if entry['id'] == factor_id), None)
        if not item or item['category'] != 'manual':
            raise ValueError('只允许删除当前账户该市场的手动因子')
        factors.delete(factor_id)
        response = json.dumps({'id': factor_id, 'status': 'deleted'}, ensure_ascii=False)
        completed_writes[write_key] = response
        return response

    @tool
    async def save_research_factor(run_id: str, iteration: int, factor_id: str) -> str:
        """Save an evaluated research factor through the existing research service."""
        require_mutation_run(run_id)
        require_explicit('factor_add')
        identifier = await research.save_iteration_factor(run_id, iteration, factor_id)
        return json.dumps({'id': identifier, 'run_id': run_id, 'iteration': iteration}, ensure_ascii=False)

    @tool
    def experiment_schema(asset_type: str) -> str:
        """Get validated business defaults and JSON schema for experiment settings."""
        defaults = {'asset_type': asset_type, 'market': 'main_dev' if asset_type == 'future' else 'test250'}
        settings = PreparationSettings.model_validate(defaults)
        return json.dumps({'defaults': settings.model_dump(mode='json'),
                           'schema': PreparationSettings.model_json_schema(),
                           'coverage_check': '数据覆盖在确认后由原实验准备模块检查；此处仅说明参数规则'}, ensure_ascii=False)

    @tool
    def validate_experiment_settings(settings_json: str) -> str:
        """Validate parameter shape and compatibility only; actual data coverage is checked during preparation."""
        settings = PreparationSettings.model_validate_json(settings_json)
        return json.dumps({'settings': settings.model_dump(mode='json'), 'data_coverage_verified': False}, ensure_ascii=False)

    @tool
    async def current_experiment_draft(run_id: str) -> str:
        """Get the validated chat draft or current research settings while awaiting confirmation."""
        require_mutation_run(run_id)
        interaction = interaction_for(await research.state(run_id), factors, recoverable=run_id not in getattr(research, 'archived', {}))
        if interaction['type'] != 'experiment_settings': raise RuntimeError('当前没有可修改的实验设置')
        draft = store.get_draft(conversation_id, run_id, interaction['revision']) if store and conversation_id else None
        return json.dumps({'revision': interaction['revision'], 'settings': draft or interaction['settings']}, ensure_ascii=False)

    @tool
    async def propose_experiment_settings(run_id: str, revision: str, patch_json: str) -> str:
        """Validate and save a conversational settings draft; does not start preparation or training."""
        require_mutation_run(run_id)
        require_explicit('draft_settings')
        if not store or not conversation_id: raise RuntimeError('对话草稿不可用')
        current = interaction_for(await research.state(run_id), factors, recoverable=run_id not in getattr(research, 'archived', {}))
        if current['type'] != 'experiment_settings' or current['revision'] != revision:
            raise RuntimeError('研究状态已变化，请重新读取设置')
        patch = json.loads(patch_json)
        if not isinstance(patch, dict) or 'asset_type' in patch: raise ValueError('设置补丁无效或尝试更改研究类型')
        base = store.get_draft(conversation_id, run_id, revision) or current['settings']
        settings = PreparationSettings.model_validate({**base, **patch})
        if settings.asset_type != base['asset_type']: raise ValueError('不可更改研究类型')
        store.save_draft(conversation_id, run_id, revision, settings.model_dump(mode='json'))
        return json.dumps({'revision': revision, 'settings': settings.model_dump(mode='json')}, ensure_ascii=False)

    @tool
    async def update_baseline_selection(run_id: str, revision: str, add_ids: list[str], remove_ids: list[str]) -> str:
        """Update only the chat draft baseline IDs using actual library records; does not start training."""
        require_mutation_run(run_id)
        require_explicit('draft_baselines')
        if not store or not conversation_id: raise RuntimeError('对话草稿不可用')
        current = interaction_for(await research.state(run_id), factors, recoverable=run_id not in getattr(research, 'archived', {}))
        if current['type'] != 'experiment_settings' or current['revision'] != revision:
            raise RuntimeError('研究状态已变化，请重新读取因子列表')
        base = store.get_draft(conversation_id, run_id, revision) or current['settings']
        ids = base.get('baseline_factor_ids')
        if ids is None: ids = [f['id'] for f in factors.list(base['asset_type']) if f['category'] == 'base']
        selected = [item for item in ids if item not in remove_ids]
        for item in add_ids:
            if item not in selected: selected.append(item)
        resolved = factors.resolve(base['asset_type'], selected, previous=base.get('baseline_factors'))
        updated = PreparationSettings.model_validate({**base, 'baseline_factor_ids': selected,
                                                     'baseline_factors': resolved}).model_dump(mode='json')
        store.save_draft(conversation_id, run_id, revision, updated)
        return json.dumps({'selected_ids': selected, 'count': len(selected), 'revision': revision}, ensure_ascii=False)

    @tool
    async def create_research(research_request: str, asset_type: str = 'stock') -> str:
        """Create a real manual-approval research from an explicit user request. This starts hypothesis analysis, not training."""
        if allowed_run:
            raise ValueError('当前对话已绑定研究；新建研究请开启新对话')
        require_explicit('create')
        if 'create' in completed_writes: return completed_writes['create']
        if asset_type not in ('stock', 'future'):
            raise ValueError('无效研究类型')
        if research.compute_queue:
            for existing_id in list(research.runs):
                existing = await research.state(existing_id)
                if existing.get('run_status') not in ('COMPLETED', 'FAILED', 'CANCELLED'):
                    raise RuntimeError('每个试用账号同时只能有一项未完成研究')
        settings = PreparationSettings.model_validate({'asset_type': asset_type, 'market': 'main_dev' if asset_type == 'future' else 'test250'})
        state = await research.start(research_request, 3, api_key=api_key, approval_mode='manual', preparation_settings=settings, require_preparation_confirmation=True, asset_type=asset_type)
        result = json.dumps({'run_id': state['run_id'], 'run_status': state['run_status']})
        completed_writes['create'] = result
        return result

    @tool
    async def decide_research(run_id: str, decision: str, revision: str, feedback: str = '') -> str:
        """Execute an explicit user approval decision: ACCEPT, REVISE, REJECT, or FINISH."""
        require_mutation_run(run_id)
        kind = {'ACCEPT':'accept','REVISE':'revise','REJECT':'reject','FINISH':'finish'}.get(decision)
        if not kind: raise ValueError('无效决定')
        require_explicit(kind)
        write_key = ('decision', run_id, revision)
        if write_key in completed_writes: return completed_writes[write_key]
        current = interaction_for(await research.state(run_id), factors, recoverable=run_id not in getattr(research, 'archived', {}))
        if current['type'] != 'decision' or current['revision'] != revision or decision not in current['decisions']:
            raise RuntimeError('研究状态已变化或当前不支持此决定')
        result = await research.approve(run_id, decision, feedback or None, wait=False)
        response = json.dumps({'run_id': run_id, 'status': result.get('run_status'), 'stage': result.get('current_stage')})
        completed_writes[write_key] = response
        return response

    @tool
    async def enable_auto_iterations(run_id: str, target_iteration: int | None = None) -> str:
        """Automatically confirm subsequent real research decisions through the business service up to a bounded final iteration."""
        require_mutation_run(run_id)
        require_explicit('auto')
        # A model-supplied count is not consent. Without a number in the user's
        # own message, use the service's bounded planned/default target.
        text = re.sub(r'\s+', '', user_message)
        stated = re.findall(r'(?:到第|至第|第|总共|一共|总计|迭代|自动跑)([0-9一二三四五六七八九十]+)(?:轮|次)', text)
        numerals = {'一':1,'二':2,'三':3,'四':4,'五':5,'六':6,'七':7,'八':8,'九':9}
        authorized = None
        if stated:
            count = stated[-1]
            if count.isdigit(): authorized = int(count)
            elif count == '十': authorized = 10
            elif '十' in count:
                tens, ones = count.split('十', 1)
                if (not tens or tens in numerals) and (not ones or ones in numerals):
                    authorized = (numerals.get(tens, 1) * 10) + numerals.get(ones, 0)
            else: authorized = numerals.get(count)
            if authorized is None: raise ToolException('请用明确的数字指定目标轮次')
        if authorized is not None and target_iteration not in (None, authorized):
            raise ToolException('指定轮次与用户当前消息不一致')
        target_iteration = authorized
        write_key = ('auto', run_id, target_iteration)
        if write_key in completed_writes: return completed_writes[write_key]
        result = await research.enable_auto_iterations(run_id, target_iteration)
        response = json.dumps(result, ensure_ascii=False)
        completed_writes[write_key] = response
        return response

    @tool
    def disable_auto_iterations(run_id: str) -> str:
        """Stop future automatic confirmations; any already-started Qlib computation continues independently."""
        require_mutation_run(run_id)
        require_explicit('auto_stop')
        previous = research.disable_auto_iterations(run_id)
        return json.dumps({'run_id': run_id, 'previous_target': previous, 'status': 'DISABLED'}, ensure_ascii=False)

    @tool
    async def confirm_experiment_settings(run_id: str, revision: str, settings_json: str = '') -> str:
        """Save validated settings and baseline factor IDs only while research waits for settings. This resumes preparation."""
        require_mutation_run(run_id)
        require_explicit('settings')
        write_key = ('settings', run_id, revision)
        if write_key in completed_writes: return completed_writes[write_key]
        current = interaction_for(await research.state(run_id), factors, recoverable=run_id not in getattr(research, 'archived', {}))
        if current['type'] != 'experiment_settings' or current['revision'] != revision:
            raise RuntimeError('研究状态已变化，请重新检查设置')
        if settings_json:
            settings = PreparationSettings.model_validate_json(settings_json)
        else:
            draft = store.get_draft(conversation_id, run_id, revision) if store and conversation_id else None
            settings = PreparationSettings.model_validate(draft or current['settings'])
        result = await research.configure_preparation(run_id, settings)
        if store and conversation_id: store.clear_draft(conversation_id)
        response = json.dumps({'run_id': run_id, 'status': result.get('run_status')})
        completed_writes[write_key] = response
        return response

    @tool
    def stop_training(run_id: str) -> str:
        """Stop the actual Qlib training process or cancel its queued computation when explicitly requested."""
        if allowed_run:
            require_mutation_run(run_id)
        else:
            active = set(research.experiment_backend.processes if research.experiment_backend else {})
            active |= set(research.evaluation_backend.processes if research.evaluation_backend else {})
            if research.compute_queue:
                active |= {item[0] for item in research.compute_queue.waiting}
            if active != {run_id}:
                raise RuntimeError('请指定唯一的活动研究并切换到其对话后再停止')
            research.require(run_id)
        require_explicit('stop')
        research.stop_training(run_id)
        return json.dumps({'run_id': run_id, 'status': 'STOP_REQUESTED'})

    @tool
    def validate_factor_expression(expression: str, asset_type: str) -> str:
        """Check a Qlib factor expression against the business allowlist."""
        from app.integrations.qlib.expressions import validate_expression
        validate_expression(expression, asset_type)
        return json.dumps({'valid': True, 'expression': expression})

    # Virtual mode confines all built-in file tools to curated skills. Deny writes,
    # and hide all file mutation and delegation tools from the model altogether.
    backend = FilesystemBackend(root_dir=str(SKILL_ROOT), virtual_mode=True)
    for guarded in (create_research, decide_research, enable_auto_iterations, disable_auto_iterations, confirm_experiment_settings, stop_training):
        guarded.handle_tool_error = True
    register_harness_profile('anthropic', HarnessProfile(
        excluded_tools={'write_file', 'edit_file', 'delete', 'execute', 'task'},
        general_purpose_subagent=GeneralPurposeSubagentProfile(enabled=False),
    ))
    # DeepSeek's Anthropic-compatible endpoint preserves complete thinking and
    # tool-use content blocks through LangChain's Anthropic message adapter.
    if model_override is not None:
        model = model_override
    else:
        from app.llm.deepseek_network import configure_deepseek_httpx_client
        from app.llm.settings import api_root, model_id, output_limit, temperature, thinking_mode

        max_tokens = output_limit(16000)
        mode = thinking_mode('enabled')
        thinking = {'type': mode}
        options = {}
        if mode == 'enabled':
            thinking['budget_tokens'] = min(10000, max_tokens - 1)
        elif temperature() is not None:
            options['temperature'] = temperature()
        model = ChatAnthropic(model=model_id(), anthropic_api_key=api_key,
                              base_url=f'{api_root()}/anthropic', thinking=thinking,
                              max_tokens=max_tokens, timeout=120, max_retries=3, **options)
        async_client = getattr(getattr(model, '_async_client', None), '_client', None)
        if async_client is not None:
            configure_deepseek_httpx_client(async_client)
    current_context = (f'\n当前页面绑定的研究 ID：{allowed_run}。用户说“这个研究”“当前研究”“左边的研究”均指此 ID。'
                       if allowed_run else '\n当前页面没有绑定研究；不要猜测“这个研究”的 ID。')
    if allowed_run and view_iteration is not None:
        current_context += f'当前左侧正在查看第 {view_iteration} 轮；讨论“这次实验”时优先读取该轮的真实结果。'
    return create_deep_agent(
        model=model, tools=[research_status, research_history, research_iteration, factor_history, research_diagnostics,
                            training_events, available_features, analyze_hypothesis, factor_library,
                            add_manual_factor, delete_manual_factor, save_research_factor, experiment_schema,
                            validate_experiment_settings, current_experiment_draft, propose_experiment_settings,
                            update_baseline_selection, create_research, decide_research,
                            enable_auto_iterations, disable_auto_iterations, confirm_experiment_settings,
                            stop_training, validate_factor_expression],
        system_prompt=PROMPT + current_context, backend=backend, skills=['/'],
        middleware=[FilesystemMiddleware(backend=backend, tools=['ls', 'read_file', 'glob', 'grep'])],
        permissions=[FilesystemPermission(operations=['write'], paths=['/**'], mode='deny')],
    )
