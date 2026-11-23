// @vitest-environment jsdom
import {act, cleanup, fireEvent, render, screen, waitFor, within} from '@testing-library/react';
import {afterEach, expect, test, vi} from 'vitest';
import ResearchWorkbench from './ResearchWorkbench';
import type {ResearchSession, ResearchState} from './researchApi';

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  sessionStorage.removeItem('quant-demo-paused:demo-one');
  window.history.replaceState(null, '', '#');
});

function setup(hash: string, rejectFirst = false) {
  const one: ResearchSession = {id: 'one', title: '第一项研究', brief: '测试价格变化', market: 'stock', status: 'active',
    active_turn: null, updated_at: '2026-02-01', holdout_start: null, plan: null};
  const two = {...one, id: 'two', title: '另一项研究'};
  const demo: ResearchSession = {...one, id: 'demo-one', workflow_demo: {session_id: 'demo-one', source_id: 'one',
    step: 0, total_steps: 21, completed_stages: 0, stage: 'origin', phase: 'origin', finished: false}};
  let records = [one, two];
  const events = new EventTarget();
  const writes: string[] = [];
  window.history.replaceState(null, '', hash);
  sessionStorage.setItem('quant-demo-paused:demo-one', '1');
  vi.stubGlobal('EventSource', class {
    addEventListener = events.addEventListener.bind(events);
    close() {}
  });
  vi.stubGlobal('fetch', vi.fn(async (url: string, init?: RequestInit) => {
    const id = url.split('/').at(-1);
    let status = 200;
    let data: unknown;
    if (init?.method === 'DELETE') {
      writes.push(url);
      if (rejectFirst && writes.length === 1) {
        status = 409;
        data = {error: {message: '当前研究仍有执行中的任务。'}};
      } else {
        records = records.filter(item => item.id !== id);
        status = 204;
      }
    } else if (url === '/api/research/sessions') data = records;
    else if (url.endsWith('/model-access')) data = {server_key_configured: true};
    else if (url === '/api/session') data = {};
    else {
      const session = [...records, demo].find(item => item.id === id);
      if (!session) throw new Error('Unexpected test request: ' + url);
      data = {session, cursor: 0, nodes: [], proposals: [], artifacts: [], executions: [], agent_error: null,
        evidence: [], activity: [], messages: [], approvals: []} satisfies ResearchState;
    }
    return {ok: status < 400, status, json: async () => data};
  }));
  render(<ResearchWorkbench />);
  return {writes, deleteFromOtherTab() {
    records = records.filter(item => item.id !== one.id);
    events.dispatchEvent(new Event('session.deleted'));
  }};
}

async function openConfirmation() {
  fireEvent.click(await screen.findByRole('menuitem', {name: '删除研究'}));
  return screen.findByRole('dialog', {name: '删除研究记录'});
}

test.each(['#research/one', '#research/one?demo=demo-one'])(
  'confirms deletion of the displayed source and returns to new research from %s', async hash => {
    const {writes} = setup(hash);
    const record = await screen.findByRole('link', {name: '第一项研究'});
    fireEvent.contextMenu(record);
    let dialog = await openConfirmation();
    expect(within(dialog).getByText('第一项研究')).toBeTruthy();
    expect(writes).toEqual([]);
    fireEvent.click(within(dialog).getByRole('button', {name: '取消'}));
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull());
    expect(writes).toEqual([]);
    expect(window.location.hash).toBe(hash);

    fireEvent.click(screen.getByRole('button', {name: '更多操作：第一项研究'}));
    dialog = await openConfirmation();
    fireEvent.click(within(dialog).getByRole('button', {name: '删除'}));
    expect(await screen.findByRole('textbox', {name: '研究假设'})).toBeTruthy();
    expect(screen.queryByRole('link', {name: '第一项研究'})).toBeNull();
    expect(screen.getByRole('link', {name: '另一项研究'})).toBeTruthy();
    expect(writes).toEqual(['/api/research/sessions/one']);
  },
);

test('keeps a busy record on failure and deletes it on retry without leaving another research', async () => {
  const {writes} = setup('#research/one', true);
  const draft = await screen.findByRole('textbox', {name: '研究消息'}) as HTMLTextAreaElement;
  fireEvent.change(draft, {target: {value: '当前输入要保留'}});
  const other = screen.getByRole('link', {name: '另一项研究'});
  fireEvent.keyDown(other, {key: 'F10', shiftKey: true});
  const dialog = await openConfirmation();
  fireEvent.click(within(dialog).getByRole('button', {name: '删除'}));
  expect((await within(dialog).findByRole('alert')).textContent).toContain('执行中的任务');
  expect(other.isConnected).toBe(true);
  fireEvent.click(within(dialog).getByRole('button', {name: '删除'}));
  await waitFor(() => expect(screen.queryByRole('link', {name: '另一项研究'})).toBeNull());
  expect(writes).toEqual(['/api/research/sessions/two', '/api/research/sessions/two']);
  expect(window.location.hash).toBe('#research/one');
  expect(draft.isConnected && draft.value).toBe('当前输入要保留');
});

test('leaves a linked demo when its research is deleted in another tab', async () => {
  const {writes, deleteFromOtherTab} = setup('#research/one?demo=demo-one');
  await screen.findByRole('button', {name: '退出演示'});
  act(deleteFromOtherTab);
  expect(await screen.findByRole('textbox', {name: '研究假设'})).toBeTruthy();
  await waitFor(() => expect(screen.queryByRole('link', {name: '第一项研究'})).toBeNull());
  expect(screen.getByRole('link', {name: '另一项研究'})).toBeTruthy();
  expect(writes).toEqual([]);
});
