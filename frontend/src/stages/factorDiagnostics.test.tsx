// @vitest-environment jsdom
import {cleanup, fireEvent, render, screen, within} from '@testing-library/react';
import {ConfigProvider} from 'antd';
import {afterEach, expect, it, vi} from 'vitest';
import {researchApi, type Execution, type ResearchArtifact, type ResearchNode, type ResearchState,
  type StageDefinition} from '../researchApi';
import StageCatalog from './StageCatalog';
import {stageUI} from './registry';
import correlation from '../../../backend/app/research_v2/stages/factor_correlation/stage.json';
import orthogonalization from '../../../backend/app/research_v2/stages/orthogonalization/stage.json';
import neutralization from '../../../backend/app/research_v2/stages/neutralization/stage.json';

const manifests = {factor_correlation: correlation, orthogonalization, neutralization};
afterEach(() => {cleanup(); vi.restoreAllMocks();});

it('discovers all three approval sandboxes and saves an edited validation coverage rule', async () => {
  const stages = Object.entries(manifests).map(([slug, manifest]) => ({
    ...manifest, id: 'stage.' + slug, description: manifest.when, artifact_type: 'StageReport',
    executor: 'execute', preflight: 'preflight', result_card: 'Result.tsx', approval_card: 'Approval.tsx',
    input_schema: {}, module_input_schema: {}, output_schema: {},
  } satisfies StageDefinition));
  vi.spyOn(researchApi, 'stageCatalog').mockResolvedValue(stages);
  render(<ConfigProvider button={{autoInsertSpace: false}}><StageCatalog /></ConfigProvider>);
  for (const manifest of Object.values(manifests)) {
    fireEvent.click(await screen.findByRole('button', {name: new RegExp(manifest.name)}));
    fireEvent.click(screen.getByRole('button', {name: '审批沙盒'}));
    const approval = within(screen.getByRole('region', {name: '因子分析审批范围'}));
    expect(approval.getByText('example-experiment')).toBeTruthy();
    expect(approval.getByText(/验证期 · 可用于迭代/)).toBeTruthy();
  }
  expect(screen.getByText(/风险暴露 滞后 20 日/)).toBeTruthy();
  fireEvent.click(screen.getByRole('button', {name: '编辑覆盖门槛'}));
  fireEvent.change(screen.getByRole('spinbutton', {name: '最少有效交易日'}), {target: {value: '6'}});
  fireEvent.click(screen.getByRole('button', {name: '保存新版本'}));
  expect(screen.getByText(/至少 6 个有效交易日/)).toBeTruthy();
  fireEvent.click(screen.getByRole('button', {name: '批准执行'}));
  expect(screen.getByText('示例提案已批准')).toBeTruthy();
});

it('renders the registered diagnostics inside the aggregate and exposes numerical gaps', () => {
  const window = {start: '2020-01-01', end: '2020-04-01'};
  const candidate = {key: 'NEW_1', name: '新增因子', expression: '$volume'};
  const baseline = {key: 'BASE_1', name: '基准因子', expression: '$close'};
  const coverage = {available_days: 10, available_rows: 100, valid_days: 10, valid_rows: 99,
    observed: window, excluded_days: {}};
  const correlationRow = {candidate, baseline, coverage, mean_daily_value_rank_correlation: .6,
    daily_ic_correlation: null, forward_spread_correlation: -.1, gaps: ['逐日 IC 序列无变异。']};
  const residualRow = {factor: candidate, coverage, before: {ic: .2, rank_ic: .3, max_abs_exposure: .7},
    after: {ic: .1, rank_ic: .2, max_abs_exposure: 0},
    ic_delta: -.1, rank_ic_delta: -.1, mean_explained_variance: .35, dependent_control_days: 0, gap: null};
  const sources = Object.entries(manifests).map(([slug, manifest]) => {
    const node = {id: slug, execution_id: slug, capability_id: 'stage.' + slug, title: manifest.name} as ResearchNode;
    const artifact: ResearchArtifact = {
      id: slug, node_id: slug, type: 'StageReport', version: 1, schema_version: 1, metadata: {}, evidence_ids: [],
      content: {status: 'partial', summary: manifest.name + '摘要', method_id: slug, window, signal_window: window,
        split: 'test', pool: 'test250', label_horizon_days: 1, min_valid_days: 10, min_instruments: 20, expected_signal_days: 63,
        source_artifact_ids: ['fit', 'evaluation'], controls: [baseline],
        comparisons: [slug === 'factor_correlation' ? correlationRow : residualRow], method: '配对计算',
        limitations: ['描述性证据'], sample_sha256: 'sample', dataset_fingerprint: 'dataset'},
    };
    return {node, artifact};
  });
  const state = {artifacts: sources.map(({artifact}) => artifact), nodes: sources.map(({node}) => node),
    executions: sources.map(({node}) => ({id: node.execution_id})), proposals: []} as unknown as ResearchState;
  const aggregate: ResearchArtifact = {...sources[0].artifact, id: 'aggregate', content: {
    sections: sources.map(({artifact}) => ({artifact_id: artifact.id, stage: artifact.type, observations: artifact.content})),
  }};
  const Card = stageUI.report.Result;
  render(<Card stage="report" state={state} node={{} as ResearchNode} execution={{} as Execution} result={aggregate}
    onStop={async () => undefined} />);
  for (const manifest of Object.values(manifests)) fireEvent.click(screen.getByText(manifest.name));
  const results = screen.getAllByRole('region', {name: '独立因子分析结果'});
  expect(results).toHaveLength(3);
  const pair = within(results[0]);
  expect(pair.getByText(/测试期 · 仅评议冻结方案/)).toBeTruthy();
  fireEvent.click(pair.getByText(/因子值 0.6000/));
  expect(pair.getByText('逐日 IC 序列无变异。')).toBeTruthy();
  expect(pair.getByText(/99\/100 条标的日观测/)).toBeTruthy();
  for (const result of results.slice(1)) expect(within(result).getByText(/Rank IC 0.3000 → 0.2000/)).toBeTruthy();
});
