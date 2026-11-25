// @vitest-environment jsdom
import {cleanup, fireEvent, render, screen, within} from '@testing-library/react';
import {ConfigProvider} from 'antd';
import {afterEach, expect, it, vi} from 'vitest';
import {researchApi, type Execution, type ResearchArtifact, type ResearchNode, type ResearchState,
  type StageDefinition} from '../researchApi';
import StageCatalog from './StageCatalog';
import {stageUI} from './registry';
import sensitivity from '../../../backend/app/research_v2/stages/parameter_sensitivity/stage.json';
import contribution from '../../../backend/app/research_v2/stages/marginal_contribution/stage.json';
import ablation from '../../../backend/app/research_v2/stages/ablation/stage.json';
import robustness from '../../../backend/app/research_v2/stages/robustness/stage.json';
import significance from '../../../backend/app/research_v2/stages/statistical_significance/stage.json';
import risk from '../../../backend/app/research_v2/stages/risk_exposure/stage.json';

const manifests = {parameter_sensitivity: sensitivity, marginal_contribution: contribution, ablation, robustness,
  statistical_significance: significance, risk_exposure: risk};
afterEach(() => {cleanup(); vi.restoreAllMocks();});

it('loads all six approval sandboxes and shows approved method details', async () => {
  vi.spyOn(researchApi, 'stageCatalog').mockResolvedValue(Object.entries(manifests).map(([slug, manifest]) => ({
    ...manifest, id: 'stage.' + slug, description: manifest.when, artifact_type: 'StageReport',
    executor: 'execute', preflight: 'preflight', result_card: 'Result.tsx', approval_card: 'Approval.tsx',
    input_schema: {}, module_input_schema: {}, output_schema: {},
  } satisfies StageDefinition)));
  render(<ConfigProvider button={{autoInsertSpace: false}}><StageCatalog /></ConfigProvider>);
  const expected = [/比较参数/, /多个新增因子按整组解释/, /移除因子 五日量比/, /2018-07-02 至 2018-07-30/,
    /80% 日历覆盖/, /20 日实现波动率/];
  for (const [index, manifest] of Object.values(manifests).entries()) {
    fireEvent.click(await screen.findByRole('button', {name: new RegExp(manifest.name)}));
    fireEvent.click(screen.getByRole('button', {name: '审批沙盒'}));
    const approval = within(screen.getByRole('region', {name: '独立实验检验审批范围'}));
    expect(approval.getByText(expected[index])).toBeTruthy();
  }
  fireEvent.click(screen.getByRole('button', {name: '编辑覆盖门槛'}));
  fireEvent.change(screen.getByRole('spinbutton', {name: '最少有效交易日'}), {target: {value: '15'}});
  fireEvent.click(screen.getByRole('button', {name: '保存新版本'}));
  expect(screen.getByText(/至少 15 个有效交易日/)).toBeTruthy();
  fireEvent.click(screen.getByRole('button', {name: '批准执行'}));
  expect(screen.getByText('示例提案已批准')).toBeTruthy();
});

it('renders six registered result cards inside an aggregate report', () => {
  const window = {start: '2020-01-01', end: '2020-03-31'};
  const coverage = {available_days: 40, valid_days: 39, available_rows: 800, valid_rows: 780,
    observed: window, excluded_days: {'有效标的不足': 1}};
  const comparison = {coverage, control_ic: .04, experiment_ic: .06, ic_delta: .02, control_rank_ic: .04,
    experiment_rank_ic: .1, rank_ic_delta: .06};
  const details = {
    parameter_sensitivity: {parameter: 'max_depth', reference_experiment_id: 'fit',
      comparisons: [{...comparison, experiment_id: 'fit', value: 8, gap_vs_reference: 0}]},
    marginal_contribution: {comparison, candidates: [{key: 'new', name: '因子', expression: '$volume'}]},
    ablation: {comparison, factor_name: '新增因子', factor_id: 'factor-1', recorders: []},
    robustness: {windows: [{window, signal_window: window, comparison}]},
    statistical_significance: {comparison, ci95: [.01, .11], p_value: .024, standard_error: .025, bandwidth: 4, gap: null,
      daily_rank_ic: [{date: '2020-01-02', rows: 20, control: .04, experiment: .1}]},
    risk_exposure: {risk: 'lagged_volatility', exposures: [{name: '滞后波动率', expression: 'Ref(Std($close,20),1)',
      statistic: 'pearson', coverage, control_mean_abs: .2, experiment_mean_abs: .25, abs_delta: .05,
      control_mean: -.2, experiment_mean: -.25}]},
  };
  const sources = Object.entries(manifests).map(([slug, manifest]) => {
    const artifact: ResearchArtifact = {id: slug, type: 'StageReport', node_id: slug, version: 1, schema_version: 1,
      metadata: {}, evidence_ids: [], content: {method_id: slug, status: 'complete', summary: '样本已核对', window,
        signal_window: window, split: 'validation', pool: 'test250', label_horizon_days: 1, expected_signal_days: 40,
        min_valid_days: 10, min_instruments: 20, method: '配对检验', limitations: [], sample_sha256: 'sample',
        dataset_fingerprint: 'dataset', source_artifact_ids: ['fit'], ...details[slug as keyof typeof details]}};
    const node = {id: slug, execution_id: slug, capability_id: 'stage.' + slug, title: manifest.name} as ResearchNode;
    return {artifact, node};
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
  const results = screen.getAllByRole('region', {name: '独立实验检验结果'});
  expect(results).toHaveLength(6);
  expect(within(results[0]).getByText(/相对参考 0.0000/)).toBeTruthy();
  expect(within(results[2]).getByText('移除指定因子组 → 全量组')).toBeTruthy();
  expect(within(results[4]).getByText(/95% 置信区间 0.0100 至 0.1100/)).toBeTruthy();
  expect(within(results[5]).getByText(/平均绝对暴露 0.2000 → 0.2500/)).toBeTruthy();
});
