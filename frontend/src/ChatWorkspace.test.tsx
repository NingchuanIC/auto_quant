// @vitest-environment jsdom
import { afterEach, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import type { Run } from './api';
import { defaultSettings } from './Preparation';

const mocked = vi.hoisted(() => ({
  create: vi.fn(), get: vi.fn(), interaction: vi.fn(), action: vi.fn(),
  saveDraft: vi.fn(), getRun: vi.fn(), factors: vi.fn(),
}));
vi.mock('./api', () => ({
  api: {get: mocked.getRun,factors:mocked.factors},
  chatApi: {create: mocked.create, get: mocked.get, interaction: mocked.interaction,
    action: mocked.action, saveDraft: mocked.saveDraft},
}));
import { ChatWorkspace } from './ChatWorkspace';

afterEach(() => { cleanup(); localStorage.clear(); sessionStorage.clear(); vi.clearAllMocks(); });

it('submits a decision with real research ID and revision, then restores server transcript', async () => {
  HTMLElement.prototype.scrollIntoView = vi.fn();
  const run = {run_id:'run-1',run_status:'WAITING_FOR_APPROVAL',current_stage:'hypothesis',
    iteration_number:1,approval_stage:'hypothesis',pending_approval:true} as Run;
  mocked.create.mockResolvedValue({id:'conversation-1',run_id:'run-1'});
  mocked.interaction.mockResolvedValueOnce({type:'decision',run_id:'run-1',revision:'abcdefghijklmnopqrstuvwx',
    iteration:1,stage:'hypothesis',decisions:['ACCEPT','REVISE','REJECT']})
    .mockResolvedValue({type:'none'});
  mocked.action.mockResolvedValue({run_id:'run-1',status:'RUNNING'});
  mocked.getRun.mockResolvedValue({...run,run_status:'RUNNING',pending_approval:false});
  mocked.get.mockResolvedValue({id:'conversation-1',run_id:'run-1',messages:[
    {id:'confirmed',role:'assistant',content:'已执行接受并继续；研究状态：RUNNING。',
     created_at:new Date().toISOString(),references:['run-1']}]});
  const onRun = vi.fn();
  render(<ChatWorkspace run={run} apiKey="" onApiKeyRequired={vi.fn()} onRun={onRun}/>);
  fireEvent.click(await screen.findByRole('button',{name:'接受并继续'}));
  await waitFor(()=>expect(mocked.action).toHaveBeenCalledOnce());
  expect(mocked.action.mock.calls[0][1]).toMatchObject({run_id:'run-1',
    revision:'abcdefghijklmnopqrstuvwx',kind:'decision',decision:'ACCEPT'});
  await screen.findByText('已执行接受并继续；研究状态：RUNNING。');
  expect(onRun).toHaveBeenCalledWith(expect.objectContaining({run_status:'RUNNING'}));
  fireEvent.click(screen.getByRole('button',{name:/查看研究 run-1/}));
  await waitFor(()=>expect(mocked.getRun).toHaveBeenCalledTimes(2));
});

it('offers defaults first, edits factors in a dialog, and submits the chosen configuration', async () => {
  HTMLElement.prototype.scrollIntoView = vi.fn();
  mocked.create.mockResolvedValue({id:'conversation-settings',run_id:'run-settings'});
  mocked.get.mockResolvedValue({id:'conversation-settings',run_id:'run-settings',messages:[]});
  mocked.saveDraft.mockResolvedValue({revision:'revision-1'});
  mocked.factors.mockResolvedValue([{id:'base:one',name:'基础因子',expression:'$close',required_fields:['$close'],category:'base',asset_type:'shared',description:'基础',source:'built-in'},{id:'research:two',name:'动量因子',expression:'Ref($close, 5)/$close',required_fields:['$close'],category:'research',asset_type:'stock',description:'动量',source:'history'}]);
  mocked.interaction.mockResolvedValue({type:'experiment_settings',run_id:'run-settings',revision:'revision-1',iteration:1,settings:defaultSettings,factors:await mocked.factors(),label:'Ref($close, -2)/Ref($close, -1)-1',market_options:['test250'],model_options:['LightGBM'],schema:{properties:{train_start:{type:'string',format:'date'}}}});
  mocked.action.mockResolvedValue({run_id:'run-settings',status:'RUNNING'});
  mocked.getRun.mockResolvedValue({run_id:'run-settings',run_status:'RUNNING'});
  const run={run_id:'run-settings',run_status:'WAITING_FOR_SETTINGS',iteration_number:1,current_stage:'preparation',pending_approval:false,preparation_settings:defaultSettings} as Run;
  render(<ChatWorkspace run={run} apiKey="test-key" onApiKeyRequired={vi.fn()} onRun={vi.fn()}/>);
  expect(await screen.findByRole('button',{name:'直接使用默认设置并继续'})).toBeTruthy();
  expect(screen.queryByText('对照组因子')).toBeNull();
  fireEvent.click(screen.getByRole('button',{name:'编辑对照因子'}));
  expect(await screen.findByRole('dialog',{name:'选择对照因子'})).toBeTruthy();
  fireEvent.click(await screen.findByText('动量因子'));
  fireEvent.click(screen.getByRole('button',{name:'取消'}));
  expect(screen.getByRole('button',{name:'直接使用默认设置并继续'})).toBeTruthy();
  fireEvent.click(screen.getByRole('button',{name:'编辑对照因子'}));
  expect((await screen.findByLabelText(/动量因子/ ) as HTMLInputElement).checked).toBe(false);
  fireEvent.click(screen.getByText('动量因子'));
  fireEvent.click(screen.getByRole('button',{name:'保存更改'}));
  fireEvent.click(screen.getByRole('button',{name:'确认当前设置并继续'}));
  await waitFor(()=>expect(mocked.action).toHaveBeenCalledOnce());
  expect(mocked.action.mock.calls[0][1]).toMatchObject({kind:'experiment_settings',run_id:'run-settings',settings:{baseline_factor_ids:['base:one','research:two']}});
});
