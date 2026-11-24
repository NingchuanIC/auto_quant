// @vitest-environment jsdom
import {cleanup, fireEvent, render, screen, within} from '@testing-library/react';
import {afterEach, expect, test, vi} from 'vitest';
import riskSample from '../../backend/tests/fixtures/report-risk.json';
import {AnalysisReport, type Report} from './AnalysisReport';
import ResearchWorkbench from './ResearchWorkbench';
import type {Proposal, ResearchState} from './researchApi';

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  sessionStorage.removeItem('quant-deepseek-key');
  sessionStorage.removeItem('quant-deepseek-key-owner');
  window.location.hash = '';
});

const proposal: Proposal = {
  id: 'proposed-validation', title: '抽样验证三日反转', capability_id: 'factor.validate', skill: 'factor-research',
  research_question: '验证因子覆盖率', rationale: '先运行真实 Qlib 表达式',
  status: 'pending', version: 1, digest: 'a'.repeat(64), parameters: {pool: 'test250'},
  preflight: {}, input_artifact_ids: [], parent_node_ids: [], evidence_refs: [], expected_outputs: ['ValidatedFactor'],
  preserved_settings: [], changed_conditions: [], limitations: [], success_criteria: ['有有限值'], failure_criteria: ['无有效数据'],
};

test('the empty session sends the original brief and only reveals a node on approval', async () => {
  window.location.hash = '#research/test-session';
  sessionStorage.setItem('quant-deepseek-key', 'test-key');
  sessionStorage.setItem('quant-deepseek-key-owner', 'local');
  vi.stubGlobal('EventSource', undefined);
  let state: ResearchState = {session: {id: 'test-session', title: '反转研究', market: 'stock', status: 'active',
    brief: null, active_turn: null, updated_at: '2026-01-01', holdout_start: null, plan: null},
    cursor: 1, nodes: [], proposals: [], artifacts: [], executions: [], agent_error: null, evidence: [], activity: [], messages: [], approvals: []};
  const fetcher = vi.fn(async (url: string, init?: RequestInit) => {
    if (url.endsWith('/messages')) {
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
    const data = url === '/api/session' ? {} : {...snapshot, evidences: evidence};
    return {ok: true, status: 200, json: async () => data};
  });
  vi.stubGlobal('fetch', fetcher);
  const app = render(<ResearchWorkbench />);
  await screen.findByText('批准提案后，操作会出现在这里。');
  fireEvent.change(screen.getByRole('textbox', {name: '研究消息'}), {target: {value: '先研究反转。'}});
  fireEvent.click(screen.getByRole('button', {name: '发送'}));
  const agent = screen.getByRole('region', {name: 'Deep Agent'});
  const approvalTab = await within(agent).findByRole('button', {name: /待审批\s*1/});
  expect(within(agent).queryByRole('article', {name: '待审批提案'})).toBeNull();
  fireEvent.change(within(agent).getByRole('textbox', {name: '研究消息'}), {target: {value: '暂存这条问题'}});
  fireEvent.click(approvalTab);
  const card = await screen.findByRole('article', {name: '待审批提案'});
  expect(within(card).getByText(proposal.title)).toBeTruthy();
  expect(within(card).getByText('无有效数据')).toBeTruthy();
  expect(screen.queryByLabelText('研究依赖图')).toBeNull();
  fireEvent.click(within(card).getByRole('button', {name: '批准执行'}));
  const flow = screen.getByRole('navigation', {name: '流程节点'});
  fireEvent.click(await within(flow).findByRole('button', {name: /抽样验证三日反转/}));
  const content = screen.getByRole('region', {name: '流程内容'});
  expect(within(content).getByRole('heading', {name: proposal.title})).toBeTruthy();
  expect(screen.queryByRole('link', {name: '因子库'})).toBeNull();
  expect(screen.queryByRole('link', {name: '可用字段'})).toBeNull();
  fireEvent.click(within(agent).getByRole('button', {name: '对话'}));
  expect((within(agent).getByRole('textbox', {name: '研究消息'}) as HTMLTextAreaElement).value).toBe('暂存这条问题');
  const calls = fetcher.mock.calls.filter(([url]) => url.endsWith('/approve'));
  expect(calls).toHaveLength(1);
  fireEvent.click(within(agent).getByRole('button', {name: '待审批'}));
  const history = within(agent).getByRole('region', {name: '审批历史'});
  expect(within(history).getByText('已批准 · 版本 1')).toBeTruthy();
  app.unmount();
  render(<ResearchWorkbench />);
  expect(await screen.findByLabelText('研究依赖图')).toBeTruthy();
  expect(fetcher.mock.calls.filter(([url]) => url.endsWith('/approve'))).toHaveLength(1);
});

test('requires a configured key to create a session and to send research messages', async () => {
  vi.stubGlobal('EventSource', undefined);
  const hypothesis = '  总股本变化会影响短期反转。\n重点检验股息率条件。  ';
  const session = {id: 'key-required', title: '增长率研究', market: 'stock', status: 'active',
    brief: hypothesis, active_turn: null, updated_at: '2026-01-01', holdout_start: null, plan: null};
  const fetcher = vi.fn(async (url: string, init?: RequestInit) => {
    let data: unknown = [];
    if (url.endsWith('/model-access')) data = {server_key_configured: false};
    if (url === '/api/session') data = {};
    if (url === '/api/research/sessions' && init?.method === 'POST') {
      const body = JSON.parse(String(init.body));
      expect(body).toMatchObject({hypothesis, deepseek_api_key: 'test-key', approval_mode: 'auto', maximum_iterations: 2});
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
  expect((screen.getByRole('radio', {name: '人工审批'}) as HTMLInputElement).checked).toBe(true);
  fireEvent.click(screen.getByRole('radio', {name: '自动审批'}));
  fireEvent.change(screen.getByRole('spinbutton', {name: '最大迭代轮次'}), {target: {value: '2'}});
  expect(screen.queryByRole('button', {name: '开始研究'})).toBeNull();
  fireEvent.click(screen.getByRole('button', {name: '配置 API Key'}));
  expect(fetcher.mock.calls.some(([, init]) => init?.method === 'POST')).toBe(false);
  fireEvent.change(screen.getByLabelText('API Key'), {target: {value: 'test-key'}});
  fireEvent.click(screen.getByRole('button', {name: '保存到当前标签页'}));
  fireEvent.click(screen.getByRole('button', {name: '开始研究'}));
  expect(await screen.findByRole('textbox', {name: '研究消息'})).toBeTruthy();
  fireEvent.click(screen.getByRole('button', {name: 'API Key'}));
  fireEvent.click(screen.getByRole('button', {name: '清除已缓存 Key'}));
  expect(screen.queryByRole('textbox', {name: '研究消息'})).toBeNull();
  expect(screen.getByText('等待 API 配置')).toBeTruthy();
});

test('lists only current sessions and searches full hypotheses as well as titles', async () => {
  const base = {market: 'stock', status: 'active', active_turn: null, updated_at: '2026-01-01', holdout_start: null, plan: null};
  const fetcher = vi.fn(async (url: string) => ({ok: true, json: async () => url === '/api/research/sessions' ? [
    {...base, id: 'first', title: '动量因子', brief: '价格在放量之后产生延续性。'.repeat(50) + '仅假设里出现的股息关键词'},
    {...base, id: 'second', title: '短期反转', brief: '测试价格反转'},
  ] : {}}));
  vi.stubGlobal('fetch', fetcher);
  render(<ResearchWorkbench />);
  expect(await screen.findByText('动量因子')).toBeTruthy();
  expect(screen.getByText('短期反转')).toBeTruthy();
  expect(screen.getByRole('link', {name: '因子库'})).toBeTruthy();
  expect(screen.getByRole('link', {name: '可用字段'})).toBeTruthy();
  fireEvent.change(screen.getByRole('searchbox', {name: '搜索研究标题或假设'}), {target: {value: '动量 股息关键词'}});
  expect(screen.getByText('动量因子')).toBeTruthy();
  expect(screen.queryByText('短期反转')).toBeNull();
  expect(fetcher.mock.calls.map(([url]) => url)).not.toContain('/api/runs');
});

test.each([true, false])('orders shuffled study nodes by their dependencies (timestamps present: %s)', async times => {
  window.location.hash = '#research/imported';
  vi.stubGlobal('EventSource', undefined);
  const stages = ['hypothesis', 'preparation', 'experiment', 'evaluation', 'report'];
  const nodes = stages.map((stage, i) => ({
    id: stage, title: stage, capability_id: 'stage.' + stage, status: 'completed', iteration: 1,
    parent_node_ids: i ? [stages[i-1]] : [], created_at: times ? `2026-11-24T04:25:0${i}Z` : undefined,
    updated_at: '2026-11-24', execution_id: stage, proposal_id: stage, input_artifact_ids: [], output_artifact_ids: [],
  }));
  const state: ResearchState = {
    session: {id: 'imported', title: '三窗验收', market: 'stock', status: 'active', brief: '检验动量',
      active_turn: null, updated_at: '2026-11-24', holdout_start: null, plan: null},
    cursor: 1, nodes: [nodes[1], nodes[4], nodes[0], nodes[3], nodes[2]], proposals: [], agent_error: null,
    evidence: [], activity: [], messages: [], approvals: [], executions: [], artifacts: [],
  };
  vi.stubGlobal('fetch', vi.fn(async (url: string) => ({ok: true, status: 200,
    json: async () => url.endsWith('/imported') ? state : {}})));
  render(<ResearchWorkbench />);
  const flow = await screen.findByRole('navigation', {name: '流程节点'});
  expect(within(flow).getAllByRole('button').map(button => button.querySelector('strong')?.textContent))
    .toEqual(['原始假设', '研究假设', '实验准备', '实验执行', '结果评估', '分析报告']);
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
    url.endsWith('/events') ? [] : url.endsWith(state.session.id) ? state : {}})));
  render(<ResearchWorkbench />);
  const flow = await screen.findByRole('navigation', {name: '流程节点'});
  fireEvent.click(within(flow).getByRole('button', {name: /研究假设/}));
  const content = screen.getByRole('region', {name: '流程内容'});
  expect(await within(content).findByRole('heading', {name: '因子方案'})).toBeTruthy();
  expect(within(content).getByRole('heading', {name: '三日收盘价反转'})).toBeTruthy();
  expect(within(content).getByText('Ref($close,3)/$close-1')).toBeTruthy();
});

test('shows a thinking badge and exposes factor selection on the preparation approval', async () => {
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
      url.endsWith(state.session.id) ? state : {};
    return {ok: true, status: 200, json: async () => data};
  });
  vi.stubGlobal('fetch', fetcher);
  render(<ResearchWorkbench />);
  const agent = await screen.findByRole('region', {name: 'Deep Agent'});
  expect(within(agent).getByRole('status').textContent).toBe('正在思考');
  fireEvent.click(within(agent).getByRole('button', {name: /待审批/}));
  fireEvent.click(within(agent).getByRole('button', {name: '选择对照因子'}));
  fireEvent.click(await within(agent).findByRole('checkbox', {name: /MA10/}));
  fireEvent.click(within(agent).getByRole('button', {name: '保存对照因子'}));
  expect(await within(agent).findByText('版本 2')).toBeTruthy();
  expect(within(agent).getByRole('status').textContent).toBe('等待审批');
});

test.each([
  {role: 'validation', interval: '2020-02-03 至 2020-02-26', label: '验证区间'},
  {role: undefined, interval: '2022-05-02 至 2022-09-30', label: '测试区间'},
])('renders the stored $label on the report node', async ({role, interval, label}) => {
  window.location.hash = '#research/report';
  vi.stubGlobal('EventSource', undefined);
  const state: ResearchState = {
    session: {id: 'report', title: '报告', brief: '窗口检查', market: 'stock', status: 'active',
      active_turn: null, updated_at: '2023-01-01', holdout_start: null, plan: null},
    cursor: 1, proposals: [], agent_error: null, evidence: [], activity: [], messages: [], approvals: [],
    nodes: [{id: 'node', title: '回测报告', capability_id: 'stage.report', status: 'completed',
      execution_id: 'execution', proposal_id: 'proposal', input_artifact_ids: [], output_artifact_ids: ['result'],
      parent_node_ids: [], updated_at: '2023-01-01'}],
    executions: [{id: 'execution', node_id: 'node', status: 'completed', error: null, progress: null}],
    artifacts: [{id: 'result', type: 'StageReport', version: 1, schema_version: 1, node_id: 'node',
      evidence_ids: [], metadata: {iteration: 1}, content: {test_window: interval, ...(role && {window_role: role,
          risk_evidence: riskSample.report.risk_evidence}),
        summary: '回测结果', findings: [], limitations: [], evaluation_warnings: []}}],
  };
  vi.stubGlobal('fetch', vi.fn(async (url: string) => ({ok: true, status: 200, json: async () =>
    url.endsWith('/events') ? [] : url.endsWith('/report') ? state : {}})));
  render(<ResearchWorkbench />);
  const flow = await screen.findByRole('navigation', {name: '流程节点'});
  fireEvent.click(within(flow).getByRole('button', {name: /分析报告/}));
  expect(await screen.findByText(`${label} ${interval}`)).toBeTruthy();
  if (role) {
    const risk = within(screen.getByRole('region', {name: '过拟合风险检查'}));
    const received = riskSample.reflection_evidence;
    expect(risk.getByText('已完成深入诊断')).toBeTruthy();
    expect(risk.getByText('训练期改善明显，验证期尚未确认有正向增益。')).toBeTruthy();
    for (const key of ['train', 'validation'] as const) {
      const data = received.periods[key];
      const row = within(risk.getByRole('row', {name: new RegExp(key === 'train' ? '训练期' : '验证期')}));
      expect(row.getAllByRole('cell').map(td => Number(td.textContent))).toEqual([
        data.mean_rank_ic_a, data.mean_rank_ic_b, data.mean_gain, data.valid_days]);
    }
    const ci = received.interval;
    expect(risk.getByText(new RegExp(`\\[−${Math.abs(ci.lower).toFixed(3)}, \\+${ci.upper.toFixed(3)}\\]`))).toBeTruthy();
    expect(risk.getByText(new RegExp(received.evaluation_id + '.*' + received.diagnosis_id))).toBeTruthy();
  } else {
    expect(screen.getByText('该轮未记录此项诊断')).toBeTruthy();
  }
});

test('risk check distinguishes zero, missing observations and an unavailable interval', () => {
  const report = structuredClone(riskSample.report) as Report;
  const risk = report.risk_evidence!;
  risk.periods.train = {mean_gain: 0, mean_rank_ic_a: 0, mean_rank_ic_b: null, valid_days: 0};
  risk.interval = null;
  risk.status = 'routine';
  const {rerender} = render(<AnalysisReport report={report}/>);
  expect(screen.getByText('未触发深入检查')).toBeTruthy();
  const row = screen.getByRole('row', {name: /训练期/});
  expect(within(row).getAllByRole('cell').map(td => td.textContent)).toEqual(['0.000','缺失','0.000','0']);
  risk.status = 'insufficient';
  risk.interval = {...riskSample.reflection_evidence.interval, lower: null, upper: null};
  rerender(<AnalysisReport report={report}/>);
  expect(screen.getByText('证据不足')).toBeTruthy();
  expect(screen.getByText('不可估计')).toBeTruthy();
});

test('report displays the clustered-gain interval including its zero endpoint and sampling settings', () => {
  const report = structuredClone(riskSample.report) as Report;
  const risk = report.risk_evidence!;
  risk.periods.validation = {mean_rank_ic_a: 0, mean_rank_ic_b: .1, mean_gain: .1, valid_days: 40};
  risk.interval = {lower: 0, upper: .3, valid_days: 40, completed_draws: 2000,
    config: {confidence: .95, block_length: 5, seed: 42}};
  render(<AnalysisReport report={report}/>);
  const section = within(screen.getByRole('region', {name: '过拟合风险检查'}));
  expect(section.getByText('[0.000, +0.300]')).toBeTruthy();
  expect(section.getByText('验证期平均增益的 95% 区间')).toBeTruthy();
  expect(section.getByText(/40 个有效日 · 块长 5 日 · 完成 2000 次抽样 · 种子 42/)).toBeTruthy();
});
