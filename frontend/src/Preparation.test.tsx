// @vitest-environment jsdom
import {cleanup, fireEvent, render, screen, within} from '@testing-library/react';
import {afterEach, expect, test, vi} from 'vitest';
import {defaultSettings, futureDefaultSettings, PreparationCards, PreparationSettingsForm} from './Preparation';

afterEach(cleanup);

test('editing the stock label changes the target window and the boundary of every segment', () => {
  const change = vi.fn();
  const {rerender} = render(<PreparationSettingsForm value={defaultSettings} onChange={change} />);
  fireEvent.click(screen.getByText('实验详细设置'));
  const horizon = screen.getByRole('combobox', {name: '收益标签持有期'}) as HTMLSelectElement;
  expect(horizon.value).toBe('1');
  expect(screen.getByText(/分别剔除最后 2 个交易日的信号/).textContent).toContain('第 2 个交易日收盘');

  fireEvent.change(horizon, {target: {value: '5'}});
  expect(change).toHaveBeenCalledWith({...defaultSettings, label_horizon_days: 5});
  rerender(<PreparationSettingsForm value={{...defaultSettings, label_horizon_days: 5}} onChange={change} />);
  expect(horizon.value).toBe('5');
  expect(screen.getByText(/分别剔除最后 6 个交易日的信号/).textContent).toContain('第 6 个交易日收盘');
});

test('futures retain only their supported one-day return window', () => {
  render(<PreparationSettingsForm value={futureDefaultSettings} onChange={vi.fn()} />);
  fireEvent.click(screen.getByText('实验详细设置'));
  const horizon = screen.getByRole('combobox', {name: '收益标签持有期'}) as HTMLSelectElement;
  expect(horizon.disabled).toBe(true);
  expect(horizon.value).toBe('1');
  expect(within(horizon).getAllByRole('option')).toHaveLength(1);
});

test('a saved five-day preparation and a legacy preparation describe their own return window', () => {
  const {rerender} = render(<PreparationCards value={{settings: {...defaultSettings, label_horizon_days: 5}}} />);
  expect(screen.getByText(/计算 5 个交易日的收益/).textContent).toContain('第 6 个交易日收盘');
  rerender(<PreparationCards value={{settings: defaultSettings}} />);
  expect(screen.getByText(/计算 1 个交易日的收益/).textContent).toContain('第 2 个交易日收盘');
});
