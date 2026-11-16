// @vitest-environment jsdom
import { afterEach, expect, it } from 'vitest';
import { cleanup, render, screen } from '@testing-library/react';
import { Experiment } from './Experiment';
import type { Run } from './api';

afterEach(cleanup);

it('shows the real Qlib experiment and recorder IDs for both groups',()=>{
  const run={run_id:'research-id',run_status:'COMPLETED',iteration_number:2,
    preparation_settings:{model:'LightGBM',num_boost_round:100},
    module_details:{experiment:{output:{group_results:[
      {group:'control',experiment_id:'qlib-control-42',recorder_id:'record-control-7',best_iteration:30},
      {group:'experiment',experiment_id:'qlib-experiment-43',recorder_id:'record-experiment-8',best_iteration:25},
    ]}}}} as unknown as Run;
  render(<Experiment run={run} events={[]}/>);
  expect(screen.getByText('qlib-control-42')).toBeTruthy();
  expect(screen.getByText('qlib-experiment-43')).toBeTruthy();
  expect(screen.getByText('record-control-7')).toBeTruthy();
  expect(screen.getByText('record-experiment-8')).toBeTruthy();
});
