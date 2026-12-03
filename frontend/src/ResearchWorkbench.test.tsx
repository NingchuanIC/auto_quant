// @vitest-environment jsdom
import {act, cleanup, fireEvent, render, screen, waitFor, within} from '@testing-library/react';
import {afterEach, expect, test, vi} from 'vitest';
import ResearchWorkbench from './ResearchWorkbench';
import type {Proposal, ResearchState} from './researchApi';

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  sessionStorage.removeItem('quant-deepseek-key');
  sessionStorage.removeItem('quant-deepseek-key-owner');
  sessionStorage.removeItem('quant-model-access:local');
  window.location.hash = '';
});

const proposal: Proposal = {
  id: 'proposed-validation', title: '抽样验证三日反转', capability_id: 'factor.validate', skill: 'factor-research',
  research_question: '验证因子覆盖率', rationale: '先运行真实 Qlib 表达式',
  status: 'pending', version: 1, digest: 'a'.repeat(64), parameters: {pool: 'test250'},
  preflight: {}, input_artifact_ids: [], parent_node_ids: [], evidence_refs: [], expected_outputs: ['ValidatedFactor'],
  preserved_settings: [], changed_conditions: [], limitations: [], success_criteria: ['有有限值'], failure_criteria: ['无有效数据'],
};

test('saves edited research questions through the registered hypothesis template', async () => {
  vi.stubGlobal('EventSource', undefined);
  window.location.hash = '#research/signal-audit';
  const pending = {...proposal, capability_id: 'stage.hypothesis', title: '持仓研究假设',
    parameters: {research_request: '检验持仓变化'}};
  const state: ResearchState = {
    session: {id: 'signal-audit', title: '持仓研究', brief: '检验持仓变化', market: 'future', status: 'active', approval_mode: 'manual',
      active_turn: null, updated_at: '2026-01-01', holdout_start: null, plan: null},
    proposals: [pending], nodes: [], executions: [], artifacts: [], messages: [], approvals: [], evidence: [],
    cursor: 1, activity: [], agent_error: null,
  };
  const saved: unknown[] = [];
  vi.stubGlobal('fetch', vi.fn(async (url: string, init?: RequestInit) => {
    if (init?.method === 'PUT') saved.push(JSON.parse(String(init.body)));
    const data = url === '/api/research/sessions' ? [state.session] : url.endsWith('/signal-audit') ? state :
      url.endsWith('/model-access') ? {server_key_configured: true} : {};
    return {ok: true, status: 200, json: async () => data};
  }));
  render(<ResearchWorkbench />);
  const review = within(await screen.findByRole('dialog', {name: '提案审批'}));
  fireEvent.click(review.getByRole('button', {name: '编辑'}));
  fireEvent.change(review.getByLabelText('检验假设'), {target: {value: '检验持仓变化作为模型特征'}});
  fireEvent.click(review.getByRole('button', {name: '保存新版本'}));
  await waitFor(() => expect(saved).toHaveLength(1));
  expect(saved[0]).toMatchObject({version: 1, parameters: {research_request: '检验持仓变化作为模型特征'}});
});

async function dismissDialog(dialog: HTMLElement, via: 'keyboard' | 'button' = 'keyboard') {
  if (via === 'button') fireEvent.click(within(dialog).getByRole('button', {name: '关闭'}));
  else fireEvent.keyDown(dialog, {key: 'Escape', keyCode: 27});
  await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull());
}

async function openApprovalHistory() {
  fireEvent.click(screen.getByRole('button', {name: '研究选项'}));
  fireEvent.click(await screen.findByRole('menuitem', {name: '审批历史'}));
  return screen.findByRole('dialog', {name: '审批历史'});
}

function thinkingIndicator(agent: HTMLElement) {
  return agent.querySelector('.v2-turn-thinking[role="status"]');
}

test('runs the demo inside its source research and only writes to demo endpoints', async ({onTestFinished}) => {
  const brief = '成交量下降之后，股票会反弹吗？';
  const source: ResearchState = {
    session: {id: 'volume', title: '成交量研究', market: 'stock', status: 'active', brief,
      active_turn: null, updated_at: '2026-01-01', holdout_start: null, plan: null},
    cursor: 0, proposals: [], nodes: [], executions: [], approvals: [], artifacts: [], activity: [], evidence: [],
    agent_error: null, messages: [{id: 'm1', role: 'user', content: brief, created_at: '2026-01-01'}],
  };
  window.location.hash = '#research/volume';
  vi.stubGlobal('EventSource', undefined);
  const endpoint = '/api/research/workflow-demo';
  const demoId = 'demo-volume';
  onTestFinished(() => sessionStorage.removeItem('quant-demo-paused:' + demoId));
  let step = 0;
  const writes: unknown[] = [];
  vi.stubGlobal('fetch', vi.fn(async (url: string, init?: RequestInit) => {
    if (init?.method && init.method !== 'GET') writes.push([init.method, url, JSON.parse(String(init.body))]);
    if (url === `${endpoint}/${demoId}/advance`) step++;
    const demo = {session_id: demoId, source_id: source.session.id, step, phase: step ? 'pending' : 'origin',
      stage: step ? 'hypothesis' : 'origin', completed_stages: 0, total_steps: 21, finished: false, source_brief: brief};
    const responses: Record<string, unknown> = {
      '/api/session': {}, '/api/research/sessions': [source.session], '/api/research/sessions/model-access': {server_key_configured: true},
      '/api/research/sessions/volume': source, [endpoint]: demo, [`${endpoint}/${demoId}/advance`]: demo,
      [`/api/research/sessions/${demoId}`]: {...source, session: {...source.session, id: demoId, workflow_demo: demo}, cursor: step,
        proposals: step ? [{...proposal, capability_id: 'stage.hypothesis'}] : []},
    };
    return {ok: url in responses, status: url in responses ? 200 : 404, json: async () => responses[url]};
  }));
  render(<ResearchWorkbench />);
  const draft = await screen.findByRole('textbox', {name: '研究消息'}) as HTMLTextAreaElement;
  expect(screen.queryByRole('button', {name: '运行演示'})).toBeNull();
  fireEvent.change(draft, {target: {value: '留给正式研究的问题'}});
  window.location.hash = '#research/volume?demo=start';
  fireEvent(window, new HashChangeEvent('hashchange'));
  await screen.findByRole('group', {name: '演示播放控制'});
  expect(window.location.hash).toBe('#research/volume?demo=demo-volume');
  expect(within(screen.getByRole('article', {name: '原始假设'})).getByText(brief)).toBeTruthy();
  expect(within(screen.getByRole('log', {name: '研究对话记录'})).getByText(brief)).toBeTruthy();
  fireEvent.click(screen.getByRole('button', {name: '下一步'}));
  const pending = await screen.findByRole('dialog', {name: '提案审批'});
  expect(within(pending).getByRole('button', {name: '批准并运行（演示）'})).toBeTruthy();
  await dismissDialog(pending, 'button');
  fireEvent.click(screen.getByRole('button', {name: '退出演示'}));
  expect((await screen.findByRole('textbox', {name: '研究消息'}) as HTMLTextAreaElement).value).toBe('留给正式研究的问题');
  expect(window.location.hash).toBe('#research/volume');
  expect(writes).toEqual([['POST', endpoint, {source_id: 'volume'}], ['POST', endpoint + '/demo-volume/advance', {expected_step: 0}]]);
});

test('a new session reveals only reached stages and exposes actual operation data after approval', async () => {
  window.location.hash = '#research/test-session';
  sessionStorage.setItem('quant-deepseek-key', 'test-key');
  sessionStorage.setItem('quant-deepseek-key-owner', 'local');
  vi.stubGlobal('EventSource', undefined);
  let state: ResearchState = {session: {id: 'test-session', title: '反转研究', market: 'stock', status: 'active',
    brief: null, active_turn: null, updated_at: '2026-01-01', holdout_start: null, plan: null},
    cursor: 1, nodes: [], proposals: [], artifacts: [], executions: [], agent_error: null, messages: [], approvals: [],
    activity: [{turn_id: 'turn-1', name: 'inspect_local_dataset', status: 'success'}],
    evidence: [{id: 'e1', artifact_id: 'a1', kind: '数据检查', observations: {fields: 6}}]};
  let releaseSend!: () => void;
  const pendingSend = new Promise<void>(resolve => { releaseSend = resolve; });
  const fetcher = vi.fn(async (url: string, init?: RequestInit) => {
    if (url.endsWith('/messages')) {
      await pendingSend;
      const body = JSON.parse(String(init?.body));
      expect(body.message).toBe('先研究反转。');
      state = {...state, cursor: 2, session: {...state.session, brief: body.message}, proposals: [proposal]};
    }
    if (url.endsWith('/approve')) {
      expect(JSON.parse(String(init?.body))).toMatchObject({version: 1, digest: proposal.digest});
      state = {...state, cursor: 3, proposals: [{...proposal, status: 'approved'}],
        nodes: [{id: 'node', capability_id: 'factor.validate', title: proposal.title, status: 'queued',
          execution_id: 'execution', proposal_id: proposal.id, input_artifact_ids: [], output_artifact_ids: [],
          parent_node_ids: [], updated_at: '2026-01-01'}],
        executions: [{id: 'execution', node_id: 'node', status: 'queued', error: null, progress: null}]};
    }
    const {evidence, ...snapshot} = state;
    // A frontend reload can still be connected to a running backend with the old field name.
    const data = url === '/api/session' ? {} : url === '/api/research/sessions' ? [state.session] : {...snapshot, evidences: evidence};
    return {ok: true, status: 200, json: async () => data};
  });
  vi.stubGlobal('fetch', fetcher);
  const app = render(<ResearchWorkbench />);
  const initialFlow = await screen.findByRole('navigation', {name: '流程节点'});
  const stageRail = within(initialFlow).getByRole('toolbar', {name: '切换研究步骤'});
  expect(within(stageRail).getAllByRole('button')).toHaveLength(1);
  const start = within(initialFlow).getByRole('button', {name: /原始假设/});
  expect(start.getAttribute('aria-current')).toBe('step');
  expect(within(initialFlow).queryByRole('button', {name: /结果评估/})).toBeNull();
  expect(document.querySelector('.v2-workspace-grid')?.getAttribute('data-mobile-pane')).toBe('workflow');
  expect(screen.getByRole('region', {name: '流程内容'}).querySelector('table')).toBeNull();
  expect(fetcher.mock.calls.some(([, init]) => init?.method === 'POST')).toBe(false);
  const agent = screen.getByRole('region', {name: 'Deep Agent'});
  expect(within(agent).queryByText('inspect_local_dataset')).toBeNull();
  expect(within(agent).queryByText('已验证的研究观察')).toBeNull();
  const details = screen.getByRole('region', {name: '流程内容'});
  const record = within(details).getByText('本次研究记录明细').closest('details');
  expect(record?.open).toBe(false);
  expect(record?.textContent).toContain('inspect_local_dataset');
  expect(record?.textContent).toContain('数据检查');
  const input = within(agent).getByRole('textbox', {name: '研究消息'});
  fireEvent.change(input, {target: {value: '先研究反转。'}});
  fireEvent.keyDown(input, {key: 'Enter', shiftKey: true});
  fireEvent.keyDown(input, {key: 'Enter', isComposing: true});
  fireEvent.keyDown(input, {key: 'Enter', keyCode: 229});
  expect(fetcher.mock.calls.some(([url]) => url.endsWith('/messages'))).toBe(false);
  fireEvent.keyDown(input, {key: 'Enter'});
  await waitFor(() => expect(thinkingIndicator(agent)?.textContent).toContain('正在思考'));
  expect(thinkingIndicator(agent)?.querySelector('.anticon-loading')).toBeTruthy();
  const log = within(agent).getByRole('log', {name: '研究对话记录'});
  const question = within(log).getByRole('article', {name: '你的消息'});
  expect(question.textContent).toContain('先研究反转。');
  expect(question.nextElementSibling).toBe(thinkingIndicator(agent));
  await act(async () => { releaseSend(); });
  const arriving = await screen.findByRole('dialog', {name: '提案审批'});
  expect(within(arriving).getByRole('article', {name: '待审批提案'})).toBeTruthy();
  expect(thinkingIndicator(agent)).toBeNull();
  await dismissDialog(arriving);
  fireEvent.change(within(agent).getByRole('textbox', {name: '研究消息'}), {target: {value: '暂存这条问题'}});
  const emptyHistory = await openApprovalHistory();
  expect(within(emptyHistory).queryByRole('button', {name: '批准执行'})).toBeNull();
  expect(within(emptyHistory).getByText('暂无审批记录。')).toBeTruthy();
  await dismissDialog(emptyHistory, 'button');
  fireEvent.click(screen.getByRole('button', {name: /待审批\s*1/}));
  const review = await screen.findByRole('dialog', {name: '提案审批'});
  const card = within(review).getByRole('article', {name: '待审批提案'});
  expect(within(card).getByText(proposal.title)).toBeTruthy();
  expect(within(card).getByText('无有效数据')).toBeTruthy();
  expect(screen.queryByLabelText('研究依赖图')).toBeNull();
  fireEvent.click(within(card).getByRole('button', {name: '批准执行'}));
  await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull());
  const flow = screen.getByRole('navigation', {name: '流程节点'});
  fireEvent.click(await within(flow).findByRole('button', {name: /抽样验证三日反转/}));
  const content = screen.getByRole('region', {name: '流程内容'});
  expect(within(content).getByRole('heading', {name: proposal.title})).toBeTruthy();
  expect(screen.getByRole('link', {name: '因子库'}).getAttribute('href')).toBe('#factors');
  expect(screen.getByRole('link', {name: '可用字段'}).getAttribute('href')).toBe('#features');
  expect((within(agent).getByRole('textbox', {name: '研究消息'}) as HTMLTextAreaElement).value).toBe('暂存这条问题');
  const calls = fetcher.mock.calls.filter(([url]) => url.endsWith('/approve'));
  expect(calls).toHaveLength(1);
  const historyDialog = await openApprovalHistory();
  const history = within(historyDialog).getByRole('region', {name: '审批历史'});
  expect(within(history).getByText('已批准 · 版本 1')).toBeTruthy();
  await dismissDialog(historyDialog, 'button');
  fireEvent.click(screen.getByRole('link', {name: '新建研究'}));
  await screen.findByRole('textbox', {name: '研究假设'});
  fireEvent.click(within(screen.getByRole('region', {name: '研究记录'})).getByRole('link', {name: '反转研究'}));
  expect(((await screen.findByRole('textbox', {name: '研究消息'})) as HTMLTextAreaElement).value).toBe('暂存这条问题');
  app.unmount();
  render(<ResearchWorkbench />);
  expect(await screen.findByLabelText('研究依赖图')).toBeTruthy();
  expect(fetcher.mock.calls.filter(([url]) => url.endsWith('/approve'))).toHaveLength(1);
});

test('configures the key only from the sidebar and keeps the draft and settings until submission', async () => {
  vi.stubGlobal('EventSource', undefined);
  const hypothesis = '  总股本变化会影响短期反转。\n重点检验股息率条件。  ';
  const session = {id: 'key-required', title: '增长率研究', market: 'stock', status: 'active',
    brief: hypothesis, active_turn: null, updated_at: '2026-01-01', holdout_start: null, plan: null};
  const fetcher = vi.fn(async (url: string, init?: RequestInit) => {
    let data: unknown = [];
    if (url === '/api/research/sessions' && init?.method !== 'POST') data = window.location.hash.includes(session.id) ? [session] : [];
    if (url.endsWith('/model-access')) data = {server_key_configured: false};
    if (url === '/api/session') data = {};
    if (url === '/api/research/sessions' && init?.method === 'POST') {
      const body = JSON.parse(String(init.body));
      expect(body).toMatchObject({hypothesis, approval_mode: 'auto', maximum_iterations: 2,
        llm: {provider: 'openai', model: 'gpt-5.4-mini', reasoning_effort: 'high', api_key: 'test-key'}});
      expect(body).not.toHaveProperty('deepseek_api_key');
      expect(body).not.toHaveProperty('title');
      data = session;
    }
    if (url.endsWith(session.id)) data = {session, cursor: 0, nodes: [], proposals: [], artifacts: [],
      executions: [], agent_error: null, evidence: [], activity: [], messages: [], approvals: []};
    return {ok: true, status: 200, json: async () => data};
  });
  vi.stubGlobal('fetch', fetcher);
  render(<ResearchWorkbench />);
  fireEvent.change(screen.getByRole('textbox', {name: '研究假设'}), {target: {value: hypothesis}});
  expect(screen.getByRole('button', {name: /审批方式.*自动审批/})).toBeTruthy();
  fireEvent.click(screen.getByText('实验设置', {selector: 'summary'}));
  fireEvent.change(screen.getByRole('spinbutton', {name: '最大迭代轮次'}), {target: {value: '2'}});
  expect(screen.queryByRole('button', {name: '开始研究'})).toBeNull();
  const form = screen.getByRole('form', {name: '新建研究'});
  expect(within(form).queryByRole('button', {name: /API Key/})).toBeNull();
  fireEvent.submit(form);
  expect(fetcher.mock.calls.some(([, init]) => init?.method === 'POST')).toBe(false);
  expect(screen.queryByRole('dialog')).toBeNull();
  const sidebar = screen.getByRole('complementary', {name: '侧边栏'});
  fireEvent.click(within(sidebar).getByRole('button', {name: 'API Key'}));
  const dialog = within(screen.getByRole('dialog'));
  fireEvent.change(dialog.getByLabelText('提供商'), {target: {value: 'openai'}});
  fireEvent.change(dialog.getByLabelText('模型'), {target: {value: 'gpt-5.4-mini'}});
  fireEvent.change(dialog.getByLabelText('推理强度'), {target: {value: 'high'}});
  fireEvent.change(dialog.getByLabelText('API Key'), {target: {value: 'test-key'}});
  fireEvent.click(screen.getByRole('button', {name: '保存到当前标签页'}));
  expect((within(form).getByRole('textbox', {name: '研究假设'}) as HTMLTextAreaElement).value).toBe(hypothesis);
  expect((within(form).getByRole('spinbutton', {name: '最大迭代轮次'}) as HTMLInputElement).value).toBe('2');
  fireEvent.click(within(form).getByRole('button', {name: '开始研究'}));
  expect(await screen.findByRole('textbox', {name: '研究消息'})).toBeTruthy();
  const records = screen.getByRole('region', {name: '研究记录'});
  expect((await within(records).findByRole('link', {name: session.title})).getAttribute('aria-current')).toBe('page');
  fireEvent.click(screen.getByRole('button', {name: 'API Key'}));
  fireEvent.click(screen.getByRole('button', {name: '清除已缓存 Key'}));
  expect(screen.queryByRole('textbox', {name: '研究消息'})).toBeNull();
  const agent = screen.getByRole('region', {name: 'Deep Agent'});
  expect(within(agent).queryByRole('button', {name: /API Key/})).toBeNull();
  expect(within(agent).getByText(/侧边栏设置 API Key/)).toBeTruthy();
});

test('starts a research session with server model access and no tab key', async () => {
  vi.stubGlobal('EventSource', undefined);
  const session = {id: 'server-key', title: '成交量研究', market: 'stock', status: 'active',
    brief: '成交量和价格走势有关吗？', active_turn: null, updated_at: '2026-01-01', holdout_start: null, plan: null};
  const fetcher = vi.fn(async (url: string, init?: RequestInit) => {
    let data: unknown = [];
    if (url.endsWith('/model-access')) data = {server_key_configured: true};
    if (url.endsWith('/sessions') && init?.method === 'POST') data = session;
    if (url.endsWith(session.id)) data = {session, cursor: 1, nodes: [], proposals: [], artifacts: [],
      executions: [], agent_error: null, evidence: [], activity: [], messages: [], approvals: []};
    return {ok: true, status: 200, json: async () => data};
  });
  vi.stubGlobal('fetch', fetcher);
  render(<ResearchWorkbench />);
  const form = screen.getByRole('form', {name: '新建研究'});
  fireEvent.change(within(form).getByRole('textbox', {name: '研究假设'}), {target: {value: session.brief}});
  fireEvent.click(await within(form).findByRole('button', {name: '开始研究'}));
  await screen.findByRole('textbox', {name: '研究消息'});
  const requests = fetcher.mock.calls.filter(([, init]) => init?.method === 'POST');
  expect(requests).toHaveLength(1);
  const body = JSON.parse(String(requests[0][1]?.body));
  expect(body).toMatchObject({hypothesis: session.brief, approval_mode: 'auto', maximum_iterations: 3, market: 'stock'});
  expect(body).not.toHaveProperty('deepseek_api_key');
});

test('lists only current sessions and searches full hypotheses as well as titles', async () => {
  const base = {market: 'stock', status: 'active', active_turn: null, updated_at: '2026-01-01', holdout_start: null, plan: null};
  const fetcher = vi.fn(async (url: string) => ({ok: true, json: async () => url === '/api/research/sessions' ? [
    {...base, id: 'first', title: '动量因子', brief: '价格在放量之后产生延续性。'.repeat(50) + '仅假设里出现的股息关键词'},
    {...base, id: 'second', title: '短期反转', brief: '测试价格反转'},
  ] : {}}));
  vi.stubGlobal('fetch', fetcher);
  render(<ResearchWorkbench />);
  const records = within(screen.getByRole('region', {name: '研究记录'}));
  expect(await records.findByText('动量因子')).toBeTruthy();
  expect(records.getByText('短期反转')).toBeTruthy();
  expect(screen.getByRole('link', {name: '因子库'})).toBeTruthy();
  expect(screen.getByRole('link', {name: '可用字段'})).toBeTruthy();
  fireEvent.change(screen.getByRole('searchbox', {name: '搜索研究标题或假设'}), {target: {value: '动量 股息关键词'}});
  expect(records.getByText('动量因子')).toBeTruthy();
  expect(records.queryByText('短期反转')).toBeNull();
  expect(fetcher.mock.calls.map(([url]) => url)).not.toContain('/api/runs');
});

test('renders the original factor cards for a completed registered stage', async () => {
  window.location.hash = '#research/completed-hypothesis';
  vi.stubGlobal('EventSource', undefined);
  const state: ResearchState = {
    session: {id: 'completed-hypothesis', title: '价格反转', market: 'stock', status: 'active',
      brief: '检验三日价格反转。', active_turn: null, updated_at: '2026-01-01', holdout_start: null, plan: null},
    cursor: 1, proposals: [], agent_error: null, evidence: [], activity: [], messages: [], approvals: [],
    nodes: [{id: 'node', title: '三日反转候选方案', capability_id: 'stage.hypothesis', status: 'completed',
      execution_id: 'execution', proposal_id: 'proposal', input_artifact_ids: [], output_artifact_ids: ['result'],
      parent_node_ids: [], updated_at: '2026-01-01'}],
    executions: [{id: 'execution', node_id: 'node', status: 'completed', error: null, progress: null}],
    artifacts: [{id: 'result', type: 'StageHypothesis', version: 1, schema_version: 1, node_id: 'node',
      evidence_ids: [], metadata: {iteration: 1}, content: {
        hypothesis_description: '近期下跌越多的股票，预期涨幅越高。',
        factor_specifications: [{factor_id: 'rev3', factor_name: '三日收盘价反转', description: '近三日收益率取反。'}],
        formulas: [{factor_id: 'rev3', expression: 'Qlib: Ref($close,3)/$close-1', variables: {}}],
      }}],
  };
  vi.stubGlobal('fetch', vi.fn(async (url: string) => ({ok: true, status: 200, json: async () =>
    url.endsWith('/events') ? [] : url === '/api/research/sessions' ? [state.session] : url.endsWith(state.session.id) ? state : {}})));
  render(<ResearchWorkbench />);
  const flow = await screen.findByRole('navigation', {name: '流程节点'});
  const origin = within(flow).getByRole('button', {name: /原始假设/});
  const hypothesis = within(flow).getByRole('button', {name: /研究假设.*已完成/});
  fireEvent.keyDown(origin, {key: 'ArrowRight'});
  expect(document.activeElement).toBe(hypothesis);
  expect(hypothesis.getAttribute('aria-pressed')).toBe('true');
  const content = screen.getByRole('region', {name: '流程内容'});
  expect(await within(content).findByRole('heading', {name: '因子方案'})).toBeTruthy();
  expect(within(content).getByRole('heading', {name: '三日收盘价反转'})).toBeTruthy();
  expect(within(content).getByText('Ref($close,3)/$close-1')).toBeTruthy();
  fireEvent.keyDown(hypothesis, {key: 'Home'});
  expect(document.activeElement).toBe(origin);
  expect(within(content).getByRole('heading', {name: '原始假设'})).toBeTruthy();
});

test('shows the spinner for the active model turn and edits factors inside the preparation approval', async () => {
  window.location.hash = '#research/preparation';
  sessionStorage.setItem('quant-deepseek-key', 'test-key');
  sessionStorage.setItem('quant-deepseek-key-owner', 'local');
  vi.stubGlobal('EventSource', undefined);
  const factor = {id: 'base:MA5', name: 'MA5', expression: 'Mean($close,5)', description: '',
    source: '基础因子库', category: 'base', required_fields: ['$close']};
  const settings = {asset_type: 'stock', market: 'test250', model: 'LightGBM', baseline_factor_ids: [factor.id],
    baseline_factors: [factor], train_start: '2018-01-02', train_end: '2018-04-27', valid_start: '2018-05-02',
    valid_end: '2018-06-29', test_start: '2018-07-02', test_end: '2018-08-31'};
  let pending = {...proposal, capability_id: 'stage.preparation', title: '准备实验',
    preflight: {stage_input: {settings}}};
  let state: ResearchState = {
    session: {id: 'preparation', title: '研究', brief: '计算反转', status: 'active', market: 'stock',
      active_turn: 'in-progress', updated_at: '2026-01-01', holdout_start: null, plan: null},
    cursor: 1, nodes: [], executions: [], messages: [], proposals: [pending], approvals: [], artifacts: [],
    evidence: [], activity: [], agent_error: null,
  };
  const fetcher = vi.fn(async (url: string, init?: RequestInit) => {
    if (init?.method === 'PUT') {
      expect(JSON.parse(String(init.body)).parameters.settings).toMatchObject({baseline_factor_ids: [factor.id, 'base:MA10']});
      expect(JSON.parse(String(init.body)).parameters.settings).not.toHaveProperty('baseline_factors');
      pending = {...pending, version: 2};
      state = {...state, session: {...state.session, active_turn: null}, proposals: [pending]};
    }
    const data = url.startsWith('/api/factors?') ? [factor, {...factor, id: 'base:MA10', name: 'MA10'}] :
      url === '/api/research/sessions' ? [state.session] : url.endsWith(state.session.id) ? state : {};
    return {ok: true, status: 200, json: async () => data};
  });
  vi.stubGlobal('fetch', fetcher);
  render(<ResearchWorkbench />);
  const agent = await screen.findByRole('region', {name: 'Deep Agent'});
  expect(thinkingIndicator(agent)?.textContent).toContain('正在思考');
  expect(thinkingIndicator(agent)?.querySelector('.anticon-loading')).toBeTruthy();
  const review = await screen.findByRole('dialog', {name: '提案审批'});
  fireEvent.click(within(review).getByRole('button', {name: '选择对照因子'}));
  fireEvent.click(await within(review).findByRole('checkbox', {name: /MA10/}));
  fireEvent.click(within(review).getByRole('button', {name: '保存对照因子'}));
  expect(await within(review).findByText('版本 2')).toBeTruthy();
  expect(thinkingIndicator(agent)).toBeNull();
});

test('keeps an unsent hypothesis while looking up fields and returns to it from the sidebar', async () => {
  vi.stubGlobal('fetch', vi.fn(async () => ({ok: true, status: 200, json: async () => []})));
  render(<ResearchWorkbench />);
  const draft = '在计算这个因子前，需要确认成交量字段。';
  fireEvent.change(screen.getByRole('textbox', {name: '研究假设'}), {target: {value: draft}});
  const nav = screen.getByRole('navigation', {name: '研究导航'});
  fireEvent.click(within(nav).getByRole('link', {name: '可用字段'}));
  await screen.findByRole('heading', {name: '可用字段'});
  expect(screen.queryByRole('textbox', {name: '研究假设'})).toBeNull();
  fireEvent.click(within(nav).getByRole('link', {name: '新建研究'}));
  const editor = await screen.findByRole('textbox', {name: '研究假设'});
  expect((editor as HTMLTextAreaElement).value).toBe(draft);
  expect(document.activeElement).toBe(editor);
});

function openSessionWithProposal(status: 'active' | 'archived', approvalMode: 'manual' | 'auto', initial = proposal) {
  const session = {id: 'pending-review', title: '反转实验', market: 'stock' as const, status, approval_mode: approvalMode,
    brief: '检验短期反转。', active_turn: null, updated_at: '2026-01-01', holdout_start: null, plan: null};
  let state: ResearchState = {session, cursor: 1, proposals: [initial], nodes: [], executions: [],
    messages: [], approvals: [], artifacts: [], evidence: [], activity: [], agent_error: null};
  let notify: () => void = () => { throw new Error('The workbench has not subscribed to the session stream'); };
  window.location.hash = '#research/' + session.id;
  vi.stubGlobal('EventSource', class {
    onmessage?: () => void;
    constructor() { notify = () => { this.onmessage?.(); }; }
    close() {}
  });
  vi.stubGlobal('fetch', vi.fn(async (url: string) => ({
    ok: true, status: 200, json: async () => {
      if (url.endsWith('/sessions')) return [session];
      if (url.endsWith('/model-access')) return {server_key_configured: true};
      if (url.endsWith('/' + session.id)) return state;
      return {};
    },
  })));
  render(<ResearchWorkbench />);
  return async (proposals: Proposal[]) => {
    state = {...state, proposals, cursor: state.cursor + 1};
    await act(async () => { notify(); });
  };
}

test('dismissed reviews stay closed across snapshots and reopen for a new version or a new proposal', async () => {
  const publish = openSessionWithProposal('active', 'manual');
  const initial = await screen.findByRole('dialog', {name: '提案审批'});
  expect(within(initial).getByText(proposal.title)).toBeTruthy();
  await dismissDialog(initial);

  await publish([{...proposal}]);
  expect(screen.queryByRole('dialog')).toBeNull();

  const revision = {...proposal, version: 2, digest: 'b'.repeat(64), review_reason: '请确认修订后的参数。'};
  await publish([revision]);
  const revised = await screen.findByRole('dialog', {name: '提案审批'});
  expect(within(revised).getByText('版本 2')).toBeTruthy();
  fireEvent.click(within(revised).getByRole('button', {name: '在对话中回复'}));
  await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull());
  const draft = screen.getByRole('textbox', {name: '研究消息'});
  await waitFor(() => expect(document.activeElement).toBe(draft));
  fireEvent.change(draft, {target: {value: '保留当前模型。'}});
  await publish([revision]);
  expect(screen.queryByRole('dialog')).toBeNull();

  const next = {...proposal, id: 'next-window', title: '验证下一个区间'};
  await publish([{...revision, status: 'approved'}, next]);
  const nextDialog = await screen.findByRole('dialog', {name: '提案审批'});
  expect(within(nextDialog).getByRole('article', {name: '待审批提案'}).textContent).toContain(next.title);
  await dismissDialog(nextDialog);
  expect((draft as HTMLTextAreaElement).value).toBe('保留当前模型。');
});

test.each([['archived', 'manual', 'pending'], ['active', 'auto', 'approved']] as const)(
  'keeps the conversation visible without an approval dialog for %s / %s / %s',
  async (status, approvalMode, proposalStatus) => {
    const initial = {...proposal, status: proposalStatus};
    const publish = openSessionWithProposal(status, approvalMode, initial);
    const agent = await screen.findByRole('region', {name: 'Deep Agent'});
    expect(screen.queryByRole('dialog')).toBeNull();
    expect(thinkingIndicator(agent)).toBeNull();
    await publish([{...initial, version: 2, digest: 'c'.repeat(64)}]);
    expect(screen.queryByRole('dialog')).toBeNull();
    if (status === 'archived') {
      const history = await openApprovalHistory();
      expect(within(history).queryByRole('button', {name: '批准执行'})).toBeNull();
    }
  },
);

test('opens a human confirmation request during an otherwise automatic research session', async () => {
  const pending = {...proposal, review_reason: '修改验证区间需要人工确认。'};
  openSessionWithProposal('active', 'auto', pending);
  const dialog = await screen.findByRole('dialog', {name: '提案审批'});
  const card = within(dialog).getByRole('article', {name: '待审批提案'});
  expect(within(card).getByText(pending.review_reason)).toBeTruthy();
  expect(within(card).getByRole('button', {name: '批准执行'})).toBeTruthy();
});

test('the policy editor switches future actions to manual review while preserving an existing proposal', async () => {
  window.location.hash = '#research/policy';
  vi.stubGlobal('EventSource', undefined);
  let state: ResearchState = {session: {id: 'policy', title: '策略切换', brief: '检验信号', status: 'active',
    market: 'stock', approval_mode: 'auto', maximum_iterations: 3, updated_at: '2026-01-01',
    active_turn: null, holdout_start: null, plan: null}, cursor: 1, proposals: [proposal], nodes: [], artifacts: [],
    evidence: [], executions: [], activity: [], agent_error: null, messages: [], approvals: []};
  const fetcher = vi.fn(async (url: string, options?: RequestInit) => {
    if (options?.method === 'PATCH') {
      expect(url).toBe('/api/research/sessions/policy/policy');
      expect(JSON.parse(String(options.body))).toEqual({approval_mode: 'manual'});
      state = {...state, cursor: 2, session: {...state.session, approval_mode: 'manual', maximum_iterations: null}};
    }
    const result = url === '/api/research/sessions/policy/policy' ? state.session : url === '/api/research/sessions/policy'
      ? state : url === '/api/research/sessions' ? [state.session] : {};
    return {ok: true, status: 200, json: async () => result};
  });
  vi.stubGlobal('fetch', fetcher);
  render(<ResearchWorkbench />);
  await dismissDialog(await screen.findByRole('dialog', {name: '提案审批'}));
  fireEvent.click(screen.getByRole('button', {name: '实验审批策略'}));
  const policy = await screen.findByRole('dialog');
  expect(within(policy).getByText('实验审批策略')).toBeTruthy();
  fireEvent.click(within(policy).getByRole('radio', {name: '逐项审批'}));
  fireEvent.click(within(policy).getByRole('button', {name: '保存策略'}));
  await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull());
  expect(screen.getByRole('button', {name: '实验审批策略'}).textContent).toContain('逐项审批');
  expect(screen.getByRole('button', {name: '待审批 1'})).toBeTruthy();
  expect(fetcher.mock.calls.filter(([, init]) => init?.method === 'PATCH')).toHaveLength(1);
});
