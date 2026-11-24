// @vitest-environment jsdom
import {render, screen, within, cleanup} from '@testing-library/react';
import {afterEach, expect, test} from 'vitest';
import {Evaluation} from './Evaluation';
import type {Run} from './api';

afterEach(cleanup);

test('shows the saved comparison in IC points and leaves historical evaluations readable', () => {
  const detail = {input: {}, metadata: {}, output: {groups: [], warnings: [], metadata: {benchmark: '沪深300', method: ''}}};
  const run: Run = {run_id: 'evaluation', current_stage: 'evaluation', run_status: 'COMPLETED', user_request: '',
    iteration_number: 1, maximum_iterations: 1, pending_approval: false, outcome: null, error: null,
    module_details: {evaluation: detail}};
  const {rerender} = render(<Evaluation run={run} running={false}/>);
  expect(screen.queryByRole('region', {name: '过拟合基础检查'})).toBeNull();

  const basic_check = {status: 'needs_diagnosis', absolute_gain_change: .05, evidence_gaps: [],
    triggers: [{message: '训练增益 0.0400，验证增益 −0.0100，转为负值。'}],
    periods: {train: {valid_days: 42, mean_rank_ic_a: .02, mean_rank_ic_b: .06, mean_gain: .04},
      validation: {valid_days: 25, mean_rank_ic_a: .015, mean_rank_ic_b: .005, mean_gain: -.01}},
    thresholds: {min_valid_days: 20, min_shared_instruments: 5, positive_train_gain: .02,
      negligible_validation_gain: .005, large_gain_drop: .03, high_validation_gain: .08, high_cumulative_return: .5}};
  const next = {...detail, output: {...detail.output, metadata: {...detail.output.metadata, basic_check}}};
  rerender(<Evaluation run={{...run, module_details: {evaluation: next}}} running={false}/>);
  const check = within(screen.getByRole('region', {name: '过拟合基础检查'}));
  expect(check.getByRole('heading', {name: /需要诊断/})).toBeTruthy();
  expect(check.getByRole('row', {name: '验证期 25 0.0150 0.0050 -0.0100'})).toBeTruthy();
  expect(check.getByText(/0.0500 个 Rank IC 点/)).toBeTruthy();
  expect(check.getByText(/转为负值/)).toBeTruthy();
});
