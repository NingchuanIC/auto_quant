// @vitest-environment jsdom
import {cleanup, fireEvent, render, screen, waitFor, within} from '@testing-library/react';
import {afterEach, expect, test, vi} from 'vitest';
import ResearchWorkbench from './ResearchWorkbench';
import type {ResearchExampleId, ResearchSession} from './researchApi';

afterEach(() => { cleanup(); vi.unstubAllGlobals(); window.location.hash = ''; });

test('fills three distinct editable hypotheses and submits the chosen draft only on start', async () => {
  const writes: {url: string; body: Record<string, unknown>}[] = [];
  vi.stubGlobal('fetch', vi.fn(async (url: string, init?: RequestInit) => {
    if (init?.method === 'POST') {
      writes.push({url, body: JSON.parse(String(init.body))});
      return {ok: false, status: 503, json: async () => ({error: {message: '测试提交'}})};
    }
    const data = url.endsWith('/model-access') ? {server_key_configured: true} : url.endsWith('/sessions') ? [] : {};
    return {ok: true, status: 200, json: async () => data};
  }));
  render(<ResearchWorkbench />);
  const draft = screen.getByRole('textbox', {name: '研究假设'}) as HTMLTextAreaElement;
  const values = new Set<string>();
  for (const name of ['价格动量', '成交量变化', '波动与风险']) {
    fireEvent.click(screen.getByRole('button', {name: `填入${name}假设`}));
    expect(draft.value).toContain('股票');
    expect(document.activeElement).toBe(draft);
    values.add(draft.value);
  }
  expect(values.size).toBe(3);
  fireEvent.click(screen.getByRole('button', {name: '研究市场：股票'}));
  fireEvent.click(await screen.findByRole('menuitem', {name: '期货'}));
  fireEvent.click(screen.getByRole('button', {name: '填入成交量变化假设'}));
  expect(draft.value).toContain('期货品种');
  const edited = draft.value + ' 请分年份比较。';
  fireEvent.change(draft, {target: {value: edited}});
  expect(writes).toEqual([]);
  expect(window.location.hash).toBe('');
  fireEvent.click(await screen.findByRole('button', {name: '开始研究'}));
  await screen.findByRole('alert');
  expect(writes).toHaveLength(1);
  expect(writes[0]).toMatchObject({url: '/api/research/sessions', body: {hypothesis: edited, market: 'future', approval_mode: 'auto', maximum_iterations: 3}});
});

function serve(example: ResearchExampleId) {
  const title = '股票示例研究';
  const history: ResearchSession[] = [];
  let nextId = 1;
  const endpoint = '/api/research/sessions';
  const pending = {session_id: '', source_id: null, stage: 'origin', phase: 'origin' as const,
    example_id: example, step: 0, total_steps: 21, completed_stages: 0, finished: false};
  const writes: {url: string; body?: string}[] = [];
  const json = (data: unknown, status = 200) => ({ok: status < 400, status, json: async () => data});
  vi.stubGlobal('EventSource', undefined);
  vi.stubGlobal('fetch', vi.fn(async (url: string, init?: RequestInit) => {
    if (init?.method === 'POST') {
      writes.push({url, body: init.body as string | undefined});
      if (url !== endpoint + '/examples/' + example) throw Error('错误的示例接口');
      if (history.length && !init.body) return json(history[0], 201);
      const id = 'example-' + nextId++;
      const session: ResearchSession = {id, title, market: 'stock', status: 'active', active_turn: null,
        holdout_start: null, updated_at: '2026-11-01', brief: '比较两组股票的表现。', plan: null,
        workflow_demo: {...pending, session_id: id, step: 21, phase: 'completed', completed_stages: 7, finished: true}};
      history.push(session);
      return json(session, 201);
    }
    if (url === endpoint) return json(history);
    if (url === endpoint + '/model-access') return json({server_key_configured: false});
    if (url === '/api/session') return json({});
    const session = history.find(row => endpoint + '/' + row.id === url);
    if (session) return json({session, cursor: 42, nodes: [], artifacts: [], executions: [], proposals: [], approvals: [],
      messages: [], evidence: [], activity: [], agent_error: null});
    return json({}, 404);
  }));
  return {writes, title, openSaved: () => fetch(endpoint + '/examples/' + example, {method: 'POST'})};
}

test('can reopen and restart a previously saved teaching example', async () => {
  const {writes, title, openSaved} = serve('volume');
  await openSaved();
  window.location.hash = '#research/example-1';
  render(<ResearchWorkbench />);
  const main = await screen.findByRole('main', {name: ''});
  await within(main).findByRole('heading', {name: title});
  expect(within(main).getByText('教学模拟数据')).toBeTruthy();
  fireEvent.click(within(main).getByRole('button', {name: '重新演示'}));
  await waitFor(() => expect(window.location.hash).toBe('#research/example-2'));
  expect(JSON.parse(writes[1].body!)).toEqual({restart_of: 'example-1'});
});
