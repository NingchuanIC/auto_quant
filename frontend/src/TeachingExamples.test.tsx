// @vitest-environment jsdom
import {cleanup, fireEvent, render, screen, waitFor, within} from '@testing-library/react';
import {afterEach, expect, test, vi} from 'vitest';
import ResearchWorkbench from './ResearchWorkbench';
import type {ResearchExampleId, ResearchSession} from './researchApi';

afterEach(() => { cleanup(); vi.unstubAllGlobals(); window.location.hash = ''; });

const examples = [
  ['momentum', '价格动量'], ['volume', '成交量变化'], ['stability', '波动与风险'],
] as const;

function serve(example: ResearchExampleId, firstAttempt?: Promise<void>, failOnce = false) {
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
      if (writes.length === 1 && firstAttempt) await firstAttempt;
      if (writes.length === 1 && failOnce) return json({error: {message: '示例服务暂时不可用'}}, 503);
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
  return {writes, title};
}

test.each(examples)('launches the %s teaching example into a persistent research URL without credentials', async (id, name) => {
  const {writes, title} = serve(id);
  render(<ResearchWorkbench />);
  const card = screen.getByRole('button', {name: '运行' + name + '示例'});
  const draft = screen.getByRole('textbox', {name: '研究假设'});
  fireEvent.change(draft, {target: {value: '保留我的问题'}});
  fireEvent.click(card);
  const main = await screen.findByRole('main', {name: ''});
  await within(main).findByRole('heading', {name: title});
  expect(window.location.hash).toBe('#research/example-1');
  expect(writes).toEqual([{url: '/api/research/sessions/examples/' + id, body: undefined}]);
  expect(within(main).getByText('教学模拟数据')).toBeTruthy();
  expect(await within(screen.getByRole('region', {name: '研究记录'})).findByRole('link', {name: title})).toBeTruthy();
  fireEvent.click(within(main).getByRole('button', {name: '重新演示'}));
  await waitFor(() => expect(window.location.hash).toBe('#research/example-2'));
  expect(JSON.parse(writes[1].body!)).toEqual({restart_of: 'example-1'});
  fireEvent.click(screen.getByRole('button', {name: '退出演示'}));
  await screen.findByRole('heading', {name: '新建研究'});
  expect((screen.getByRole('textbox', {name: '研究假设'}) as HTMLTextAreaElement).value).toBe('保留我的问题');
});

test('keeps the stock examples clearly labelled in the futures view, blocks repeated clicks and lets the user retry', async () => {
  let release!: () => void;
  const {writes, title} = serve('volume', new Promise<void>(resolve => {release = resolve;}), true);
  render(<ResearchWorkbench />);
  fireEvent.click(screen.getByRole('button', {name: '研究市场：股票'}));
  fireEvent.click(await screen.findByRole('menuitem', {name: '期货'}));
  const area = screen.getByRole('region', {name: '运行股票示例'});
  expect(within(area).getByText('教学模拟数据')).toBeTruthy();
  const card = within(area).getByRole('button', {name:'运行成交量变化示例'}) as HTMLButtonElement;
  fireEvent.click(card); fireEvent.click(card);
  expect(card.disabled).toBe(true); expect(writes.length).toBe(1);
  release();
  expect((await screen.findByRole('alert')).textContent).toContain('示例服务暂时不可用');
  fireEvent.click(card);
  await screen.findByRole('heading', {name:title});
  expect(writes.length).toBe(2);
});
