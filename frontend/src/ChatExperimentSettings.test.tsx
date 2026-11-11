// @vitest-environment jsdom
import { afterEach, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { ChatExperimentSettings } from './ChatExperimentSettings';
import { defaultSettings, futureDefaultSettings } from './Preparation';
import type { ChatInteraction, PreparationSettings } from './api';

afterEach(() => { cleanup(); vi.unstubAllGlobals(); });

const interaction: ChatInteraction = {
  type: 'experiment_settings', market_options: ['test250', 'csi300'],
  model_options: ['LightGBM', 'XGBoost'],
  schema: { properties: { train_start: {type:'string',format:'date'},
                          train_end: {type:'string',format:'date'}, max_depth:{type:'integer',minimum:1,maximum:16} } },
};

it('uses backend market options and date schema for stock settings', () => {
  vi.stubGlobal('fetch', vi.fn().mockResolvedValue({ok:true,json:async()=>[]}));
  const change = vi.fn<(next:PreparationSettings)=>void>();
  render(<ChatExperimentSettings interaction={interaction} value={defaultSettings} onChange={change} disabled={false}/>);
  expect(screen.getByRole('option',{name:'测试250'})).toBeTruthy();
  expect(screen.queryByRole('option',{name:'期货动态主力开发池'})).toBeNull();
  const start = screen.getByLabelText('训练开始') as HTMLInputElement;
  expect(start.type).toBe('date');
  fireEvent.change(start,{target:{value:'2009-01-01'}});
  expect(change.mock.calls.at(-1)?.[0].train_start).toBe('2009-01-01');
});

it('shows only future market options in the experiment editor', async () => {
  const change = vi.fn<(next:PreparationSettings)=>void>();
  const futureInteraction = {...interaction,market_options:['main_dev']};
  render(<ChatExperimentSettings interaction={futureInteraction}
    value={{...futureDefaultSettings,baseline_factor_ids:[]}} onChange={change} disabled={false}/>);
  expect(screen.getByRole('option',{name:'期货动态主力开发池'})).toBeTruthy();
  expect(screen.queryByRole('option',{name:'测试250'})).toBeNull();
  expect(screen.queryByText('对照组因子')).toBeNull();
});
