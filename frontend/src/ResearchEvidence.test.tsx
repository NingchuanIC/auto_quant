// @vitest-environment jsdom
import {cleanup, fireEvent, render, screen, within} from '@testing-library/react';
import {afterEach, expect, test, vi} from 'vitest';
import {EvidenceReport, ResearchIterationSummary} from './ResearchEvidence';
import {evaluationRecord} from './evaluationEvidence';
import type {ResearchArtifact, ResearchState} from './researchApi';

afterEach(cleanup);
function evaluation(id: string, round: number, gain: number, end = '2024-12-31'): ResearchArtifact {
  return {id, node_id: 'node-'+id, type: 'StageEvaluation', version:1, schema_version:1, evidence_ids:[], quality:'verified',
    metadata:{iteration:round}, content:{metadata:{test_start:'2024-01-01',test_end:end,market:'test250',
      benchmark:'SH000300',sample_fingerprint:'sample',label_expression:'label',mode:'QLIB',strategy:{topk:50}},
      groups:[{group:'control',metrics:{cumulative_return:0}},{group:'experiment',metrics:{cumulative_return:gain}}]}};
}
const state: ResearchState = {session:{id:'s',market:'stock',status:'archived',brief:'检验假设',title:null,
  active_turn:null,updated_at:'',holdout_start:null,plan:null},cursor:0,nodes:[],messages:[],approvals:[],
  executions:[],proposals:[],evidence:[],activity:[],agent_error:null,artifacts:[
    evaluation('first',1,.04),evaluation('retry',1,.06),evaluation('later',2,.10,'2025-12-31')]};

test('an evaluation with no report shows measured differences and preserves missing metrics', () => {
  render(<EvidenceReport record={evaluationRecord(state,state.artifacts[0])}/>);
  expect(screen.getByText('+4.00 个百分点')).toBeTruthy();
  expect(screen.getByText('0.00%')).toBeTruthy();
  expect(within(screen.getByText('Rank IC',{selector:'th'}).closest('tr')!).getAllByText('—')).toHaveLength(3);
});
test('keeps retries separate, switches comparison baseline and opens the exact assessment', async () => {
  const inspect = vi.fn();
  render(<ResearchIterationSummary state={state} onInspect={inspect}/>);
  fireEvent.click(screen.getByRole('button',{name:'迭代汇总'}));
  const dialog = await screen.findByRole('dialog');
  fireEvent.click(within(dialog).getByText('回测证据与比较'));
  expect(within(dialog).getAllByText('查看评估')).toHaveLength(3);
  expect(within(dialog).getByText('Δ +2.00 个百分点')).toBeTruthy();
  expect(within(dialog).getByText('测试终点不同')).toBeTruthy();
  fireEvent.change(within(dialog).getByRole('combobox',{name:'比较基准'}),{target:{value:'retry'}});
  expect(within(dialog).getByText('Δ -2.00 个百分点')).toBeTruthy();
  fireEvent.click(within(dialog).getAllByText('查看评估')[1]);
  expect(inspect).toHaveBeenCalledWith('node-retry');
});
test('legacy records with missing scope cannot produce a cross-evaluation delta', () => {
  const old=evaluation('old',1,.08);
  old.content.metadata={};
  render(<ResearchIterationSummary state={{...state,artifacts:[state.artifacts[0],old]}} onInspect={vi.fn()}/>);
  fireEvent.click(screen.getByText('迭代汇总'));
  fireEvent.click(screen.getByText('回测证据与比较'));
  expect(screen.getByText(/样本指纹缺失/)).toBeTruthy();
  expect(screen.queryByText('Δ +4.00 个百分点')).toBeNull();
});

test('plots the saved values once per round, keeps missing metrics empty and breaks the line across a window change', () => {
  const third = evaluation('third', 3, .2, '2025-12-31');
  render(<ResearchIterationSummary state={{...state, artifacts: [...state.artifacts, third], session: {
    ...state.session, iteration_summaries: {
      '1': {rank_ic: .1, cumulative_return: .12, max_drawdown: -.03, assessment: '排序能力提高。'},
      '2': {rank_ic: .2, cumulative_return: .15, max_drawdown: null, assessment: null},
      '3': {rank_ic: .3, cumulative_return: .20, max_drawdown: 0, assessment: '继续观察。'},
    },
  }}} onInspect={vi.fn()} />);
  fireEvent.click(screen.getByRole('button', {name: '迭代汇总'}));
  const table = within(screen.getByRole('table', {name: '各轮指标与评价'}));
  expect(table.getAllByRole('row')).toHaveLength(4);
  expect(table.getByRole('cell', {name: '12.00%'})).toBeTruthy();
  expect(table.getByRole('cell', {name: '排序能力提高。'})).toBeTruthy();
  expect(table.getByRole('cell', {name: '0.00%'})).toBeTruthy();
  const chart = screen.getByRole('img', {name: 'Rank IC按研究轮次变化'});
  expect(chart.querySelectorAll('circle')).toHaveLength(3);
  expect(chart.querySelectorAll('.trend-line')).toHaveLength(1);
  expect(within(chart).getByText('换窗')).toBeTruthy();
  fireEvent.change(screen.getByLabelText('趋势指标'), {target: {value: 'max_drawdown'}});
  const drawdown = screen.getByRole('img', {name: '最大回撤按研究轮次变化'});
  expect(drawdown.querySelectorAll('circle')).toHaveLength(2);
  expect(drawdown.querySelectorAll('.trend-line')).toHaveLength(0);
});

test('falls back to verified StageReflection assessment on the final round when StageIteration was not run', () => {
  const third = evaluation('third', 3, .2, '2024-12-31');
  const finalReflection: ResearchArtifact = {
    id: 'refl-3', node_id: 'node-refl-3', type: 'StageReflection', version: 1, schema_version: 1,
    evidence_ids: [], quality: 'verified', metadata: {iteration: 3},
    content: {hypothesis_assessment: '第三轮实验组 Rank IC 与累计收益均显著优于对照组。'},
  };
  render(<ResearchIterationSummary state={{...state, artifacts: [...state.artifacts, third, finalReflection], session: {
    ...state.session, iteration_summaries: {
      '1': {rank_ic: .08, cumulative_return: -.10, max_drawdown: -.13, assessment: '首轮初见正向增量。'},
      '2': {rank_ic: .10, cumulative_return: -.09, max_drawdown: -.12, assessment: '二轮缩短窗口后增益扩大。'},
      '3': {rank_ic: .12, cumulative_return: -.08, max_drawdown: -.11, assessment: null},
    },
  }}} onInspect={vi.fn()} />);
  fireEvent.click(screen.getByRole('button', {name: '迭代汇总'}));
  const table = within(screen.getByRole('table', {name: '各轮指标与评价'}));
  expect(table.getByRole('cell', {name: '第三轮实验组 Rank IC 与累计收益均显著优于对照组。'})).toBeTruthy();
});
