// @vitest-environment jsdom
import {cleanup, fireEvent, render, screen, within} from '@testing-library/react';
import {afterEach, expect, it, vi} from 'vitest';
import {ConfigProvider} from 'antd';
import type {Execution, ResearchArtifact, ResearchNode, ResearchState, StageDefinition} from '../../researchApi';
import {researchApi} from '../../researchApi';
import {stageUI} from '../registry';
import StageCatalog from '../StageCatalog';
import manifest from '../../../../backend/app/research_v2/stages/walk_forward/stage.json';

afterEach(() => {cleanup(); vi.restoreAllMocks();});

it('shows the frozen input and closeout policy in the registered approval sandbox', async () => {
  const definition = {...manifest, id: 'stage.walk_forward', description: '需要异常表现', artifact_type: 'StageReport',
    executor: 'execute', preflight: 'preflight', result_card: 'Result.tsx', approval_card: 'Approval.tsx',
    input_schema: {}, module_input_schema: {}, output_schema: {}} satisfies StageDefinition;
  vi.spyOn(researchApi, 'stageCatalog').mockResolvedValue([definition]);
  const decide = vi.spyOn(researchApi, 'decide');
  render(<ConfigProvider button={{autoInsertSpace: false}}><StageCatalog /></ConfigProvider>);
  expect(await screen.findByRole('heading', {name: manifest.name})).toBeTruthy();
  fireEvent.click(screen.getByRole('button', {name: '审批沙盒'}));
  expect(screen.getByText('example-evaluation')).toBeTruthy();
  expect(screen.getByText(/本次审批同时授权自动汇总和结束研究/)).toBeTruthy();
  fireEvent.click(screen.getByRole('button', {name: '编辑覆盖门槛'}));
  fireEvent.change(screen.getByRole('spinbutton', {name: '每期最少有效交易日'}), {target: {value: '6'}});
  fireEvent.click(screen.getByRole('button', {name: '保存新版本'}));
  expect(screen.getByText(/至少 6 个有效交易日/)).toBeTruthy();
  fireEvent.click(screen.getByRole('button', {name: '批准执行'}));
  expect(screen.getByText('示例提案已批准')).toBeTruthy();
  expect(decide).not.toHaveBeenCalled();
});

it('uses the independent stage result card inside the aggregate report', () => {
  const window = {start: '2020-01-01', end: '2020-03-31'};
  const period = {valid_days: 8, low_breadth_days: 2, unscorable_days: 0,
    mean_rank_ic_a: .03, mean_rank_ic_b: .07, mean_gain: .04};
  const report: ResearchArtifact = {
    id: 'walk', node_id: 'walk-node', type: 'StageReport', version: 1, schema_version: 1, metadata: {}, evidence_ids: [],
    content: {status: 'insufficient',
      summary: '第 2 窗口样本缺失', valid_windows: 2, hits: 1, assessment_window: window, development_window: window,
      windows: [{number: 2, train_start: window.start, train_end: '2020-02-01',
        score_start: '2020-02-02', score_end: window.end, score_label_end: '2020-03-27', hit: null,
        train: period, validation: period, gap: '缺少收益标签', recorders: {}, segments: {}}],
      rule: {min_valid_days: 10, min_shared_instruments: 5}, limitations: ['仅评议已冻结方案'],
      method: '配对 Rank IC', source_artifact_ids: ['eval', 'fit']},
  };
  const walkNode = {id: 'walk-node', execution_id: 'walk-run', capability_id: 'stage.walk_forward', title: manifest.name} as ResearchNode;
  const state = {artifacts: [report], nodes: [walkNode], executions: [{id: 'walk-run'}], proposals: []} as unknown as ResearchState;
  const aggregate: ResearchArtifact = {...report, id: 'aggregate', node_id: 'report-node',
    content: {sections: [{artifact_id: 'walk', stage: 'StageReport', observations: report.content}]}};
  const Card = stageUI.report.Result;
  render(<Card stage="report" state={state} node={{} as ResearchNode} execution={{} as Execution} result={aggregate}
    onStop={async () => undefined} />);
  fireEvent.click(screen.getByText(manifest.name));
  const result = within(screen.getByRole('region', {name: 'Walk-forward 过拟合检测结果'}));
  expect(result.getByText('样本覆盖不足')).toBeTruthy();
  fireEvent.click(result.getByText(/窗口 2 · 样本外/));
  expect(result.getByText('缺少收益标签')).toBeTruthy();
  expect(result.getByText(/样本外 Rank IC · 对照 0.0300/)).toBeTruthy();
});
