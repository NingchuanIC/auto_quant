// @vitest-environment jsdom
import {cleanup, fireEvent, render, screen, waitFor, within} from '@testing-library/react';
import {afterEach, expect, test, vi} from 'vitest';
import ResearchWorkbench from './ResearchWorkbench';
import {ResearchCanvas} from './ResearchCanvas';
import {canRetryExecution, recoveryFor} from './ResearchRecovery';
import type {Execution, ResearchState} from './researchApi';

const brief = '过去 10 个交易日涨幅靠前的股票，接下来一周的收益是否更高？';
const error = {code: 'HYPOTHESIS_BLOCKED', retryable: false, message:
  '当前系统仅支持 t+1 收盘至 t+2 收盘的单日收益标签。此外 Ref($close,10)/$close - 1 与过去 10 个交易日累计涨幅方向相反。'};
const failed: Execution = {id: 'execution', node_id: 'hypothesis', status: 'failed', error, progress: null, stage_notice: true};
const source: ResearchState = {
  session: {id: 'local-case', title: '短期动量', market: 'stock', status: 'active', brief, active_turn: null,
    updated_at: '2026-01-01', holdout_start: null, plan: null},
  cursor: 2, proposals: [], artifacts: [], approvals: [], activity: [], evidence: [], agent_error: null,
  nodes: [{id: 'hypothesis', title: '验证原始假设', capability_id: 'stage.hypothesis', proposal_id: 'p',
    execution_id: failed.id, status: 'failed', parent_node_ids: [], input_artifact_ids: [], output_artifact_ids: [],
    updated_at: '2026-01-01'}],
  executions: [failed], messages: [{id: 'm', turn_id: failed.id, role: 'assistant', created_at: '2026-01-01',
    content: '研究假设无法继续。' + error.message}],
};

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  window.history.replaceState(null, '', '#');
});

test('a recorded inverse momentum proposal can be revised from the workflow or chat without posting it', async () => {
  window.history.replaceState(null, '', '#research/local-case');
  vi.stubGlobal('EventSource', undefined);
  const writes: string[] = [];
  const responses: Record<string, unknown> = {'/api/session': {}, '/api/research/sessions': [source.session],
    '/api/research/sessions/model-access': {server_key_configured: true}, '/api/research/sessions/local-case': source};
  vi.stubGlobal('fetch', vi.fn(async (url: string, init?: RequestInit) => {
    if (init?.method && init.method !== 'GET') writes.push(url);
    return {ok: url in responses, status: url in responses ? 200 : 404, json: async () => responses[url]};
  }));
  render(<ResearchWorkbench />);
  const box = await screen.findByRole('textbox', {name: '研究消息'}) as HTMLTextAreaElement;
  fireEvent.change(box, {target: {value: '分组比例想用前 20%。'}});
  const timeline = screen.getByRole('navigation', {name: '流程节点'});
  fireEvent.click(within(timeline).getByRole('button', {name: /研究假设.*失败/}));
  const detail = screen.getByRole('region', {name: '流程内容'});
  const technical = within(detail).getByText('技术错误详情').closest('details');
  expect(technical?.open).toBe(false);
  expect(technical?.textContent).toContain('HYPOTHESIS_BLOCKED');
  expect(technical?.textContent).toContain(error.message);
  expect(within(detail).getByText(/分子、分母写反了/)).toBeTruthy();
  expect(screen.queryByRole('button', {name: '创建重试提案'})).toBeNull();
  fireEvent.click(within(detail).getByRole('button', {name: '起草修订方案'}));
  const draft = box.value;
  expect(draft.startsWith('分组比例想用前 20%。')).toBe(true);
  for (const text of ['$close / Ref($close, 10) - 1', 'label_horizon_days=5', 't+1 收盘', 't+6 收盘', '其余股票', '暂停并等我确认']) {
    expect(draft).toContain(text);
  }
  expect(draft).not.toContain('Ref($close,10)/$close');
  await waitFor(() => expect(document.activeElement).toBe(box));
  expect(document.querySelector('.v2-workspace-grid')?.getAttribute('data-mobile-pane')).toBe('agent');
  const chat = screen.getByRole('log', {name: '研究对话记录'});
  expect(chat.textContent).not.toContain(error.message);
  fireEvent.click(within(chat).getByRole('button', {name: '起草修订方案'}));
  expect(box.value).toBe(draft);
  expect(writes).toEqual([]);
});

test.each([
  ['unsupported_feature', '因子缺少字段 $pe', '先核对所需字段'],
  [undefined, '当前 Qlib 日频表达式不支持函数 Kalman', '这条公式需要换一种写法'],
  ['unclear_hypothesis', '比较条件不清楚', '先补清研究问题'],
  [undefined, '输出结构无法校验', '需要修订研究假设'],
])('recovery guidance follows this execution reason %s and error %s', (reason, message, title) => {
  const execution = {...failed, error: {...error, reason, message: message!}};
  const guidance = recoveryFor(source, execution);
  expect(guidance.title).toBe(title);
  expect(guidance.draft).toContain(message);
  expect(guidance.draft).not.toContain('label_horizon_days=5');
  expect(canRetryExecution(execution)).toBe(false);
});

test('other horizons and futures do not assume the five-day stock experiment', () => {
  for (const session of [{...source.session, brief: '未来一个月的成交量与股价有关吗？'}, {...source.session, market: 'future' as const}]) {
    expect(recoveryFor({...source, session}, failed).draft).not.toContain('label_horizon_days=5');
  }
});

test('an interrupted execution retains retry and archives allow reading the reason without making changes', () => {
  const interrupted = {...failed, error: {code: 'EXECUTION_INTERRUPTED', retryable: true, message: '服务重启中断了执行'}};
  const view = render(<ResearchCanvas state={{...source, executions: [interrupted]}} busy={false} mutate={vi.fn()} onDraftRecovery={vi.fn()} />);
  expect(screen.getByRole('button', {name: '创建重试提案'})).toBeTruthy();
  expect(screen.queryByRole('button', {name: '起草修订方案'})).toBeNull();
  view.rerender(<ResearchCanvas state={{...source, session: {...source.session, status: 'archived'}}}
    busy={false} mutate={vi.fn()} onDraftRecovery={vi.fn()} />);
  expect(screen.getByText('技术错误详情')).toBeTruthy();
  expect(screen.queryByRole('button', {name: '起草修订方案'})).toBeNull();
  expect(screen.queryByRole('button', {name: '创建重试提案'})).toBeNull();
});

test('event recovery retries the checkpoint once without resending the original question or losing the draft', async () => {
  window.history.replaceState(null, '', '#research/local-case');
  vi.stubGlobal('EventSource', undefined);
  const snapshot = {...source, nodes: [], executions: [], messages: [
    {id: 'user', role: 'user', content: brief, created_at: '2026-01-01'},
  ], retryable_event_turn_id: 'failed-event', agent_error: {code: 'NOT_FOUND', message: '当前研究中没有此记录', retryable: false}};
  const base = '/api/research/sessions/local-case';
  const writes: {url: string; body: unknown}[] = [];
  const responses: Record<string, unknown> = {'/api/session': {}, '/api/research/sessions': [source.session],
    '/api/research/sessions/model-access': {server_key_configured: true}, [base]: snapshot};
  vi.stubGlobal('fetch', vi.fn(async (url: string, init?: RequestInit) => {
    if (init?.method === 'POST') {
      writes.push({url, body: JSON.parse(String(init.body))});
      responses[base] = {...snapshot, agent_error: null, retryable_event_turn_id: null};
      return {ok: true, json: async () => ({})};
    }
    return {ok: url in responses, json: async () => responses[url]};
  }));
  render(<ResearchWorkbench />);
  const retry = await screen.findByRole('button', {name: '从断点继续'});
  expect(screen.queryByRole('button', {name: '填入上次消息'})).toBeNull();
  const draft = screen.getByRole('textbox', {name: '研究消息'}) as HTMLTextAreaElement;
  fireEvent.change(draft, {target: {value: '保留我的草稿'}});
  fireEvent.click(retry);
  await waitFor(() => expect(screen.queryByRole('button', {name: '从断点继续'})).toBeNull());
  expect(writes).toEqual([{url: base + '/turns/failed-event/retry', body: {llm: null}}]);
  expect(draft.value).toBe('保留我的草稿');
});
