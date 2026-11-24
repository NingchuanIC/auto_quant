// @vitest-environment jsdom
import {cleanup, fireEvent, render, screen, waitFor} from '@testing-library/react';
import {afterEach, expect, test, vi} from 'vitest';
import NewResearch from './NewResearch';
import {researchApi, type ResearchSession} from './researchApi';

const session = {id: 'test', title: '动量实验'} as ResearchSession;
const props = {apiKey: '', canResearch: true, owner: 'local', trialMode: false, computeSlots: 2, sessions: [],
  loading: false, historyError: '', onRefresh: vi.fn(), onCreated: vi.fn(), onDemo: vi.fn()};
afterEach(() => {cleanup(); vi.restoreAllMocks(); localStorage.clear();});

test('submits independent batch requests, keeps failed lines and reuses their request IDs', async () => {
  let fail = true;
  const create = vi.spyOn(researchApi, 'create').mockImplementation(async text => {
    if (text === '第二条' && fail) { fail = false; throw Error('连接中断'); }
    return session;
  });
  render(<NewResearch {...props}/>);
  fireEvent.click(screen.getByRole('button', {name: '批量'}));
  const input = screen.getByRole('textbox', {name: '批量研究假设'}) as HTMLTextAreaElement;
  fireEvent.change(input, {target: {value: '第一条\n第二条\n第三条'}});
  const start = screen.getByRole('button', {name: '建立批量实验'});
  fireEvent.click(start);
  await screen.findByRole('alert');
  expect(input.value).toBe('第二条');
  const attempts = create.mock.calls;
  expect(attempts).toHaveLength(3);
  expect(new Set(attempts.map(call => call[5])).size).toBe(3);
  fireEvent.click(start);
  await waitFor(() => expect(input.value).toBe(''));
  expect(attempts).toHaveLength(4);
  expect(attempts[3]).toEqual(attempts[1]);
});

test('applies saved preferences and optional evidence-led stopping to the next experiment', async () => {
  const create = vi.spyOn(researchApi, 'create').mockResolvedValue(session);
  const view = render(<NewResearch {...props}/>);
  fireEvent.click(screen.getByText('实验设置', {selector: 'summary'}));
  fireEvent.change(screen.getByLabelText(/我的研究偏好/), {target: {value: '优先线性模型'}});
  view.unmount();
  render(<NewResearch {...props}/>);
  fireEvent.click(screen.getByText('实验设置', {selector: 'summary'}));
  expect((screen.getByLabelText(/我的研究偏好/) as HTMLTextAreaElement).value).toBe('优先线性模型');
  fireEvent.click(screen.getByRole('checkbox', {name: /按证据收敛/}));
  fireEvent.change(screen.getByRole('textbox', {name: '研究假设'}), {target: {value: '比较价格反转'}});
  fireEvent.click(screen.getByRole('button', {name: '开始研究'}));
  await waitFor(() => expect(create).toHaveBeenCalledWith('比较价格反转', 'stock', '', 'auto', undefined, expect.any(String), '优先线性模型'));
});

test('filters the experiment register by the server activity state and displays the latest actual stage', () => {
  const sessions: ResearchSession[] = [
    {...session, id: 'pending', title: '等待复核的假设', status: 'active', updated_at: '2026-11-20', activity_status: 'pending_review', latest_stage_title: '因子可用性检验'},
    {...session, id: 'blocked', title: '数据不足的假设', status: 'active', updated_at: '2026-11-21', activity_status: 'blocked', latest_stage_title: '数据检查'},
  ];
  render(<NewResearch {...props} sessions={sessions}/>);
  fireEvent.change(screen.getByLabelText('筛选实验台账'), {target: {value: 'pending_review'}});
  expect(screen.getByText('因子可用性检验')).toBeTruthy();
  expect(screen.queryByText('数据不足的假设')).toBeNull();
  fireEvent.change(screen.getByLabelText('筛选实验台账'), {target: {value: 'blocked'}});
  expect(screen.getByText('数据检查')).toBeTruthy();
  expect(screen.queryByText('等待复核的假设')).toBeNull();
});
