// @vitest-environment jsdom
import {cleanup, fireEvent, render, screen, within} from '@testing-library/react';
import {afterEach, expect, test, vi} from 'vitest';
import {EvidenceReport, ResearchComparison} from './ResearchEvidence';
import {evaluationRecord} from './evaluationEvidence';
import type {ResearchArtifact, ResearchState} from './researchApi';

afterEach(cleanup);
function evaluation(id: string, round: number, gain: number, end = '2024-12-31'): ResearchArtifact {
  return {id, node_id: 'node-'+id, type: 'StageEvaluation', version:1, schema_version:1, evidence_ids:[],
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
  render(<ResearchComparison state={state} onInspect={inspect}/>);
  fireEvent.click(screen.getByRole('button',{name:'迭代汇总'}));
  const dialog = await screen.findByRole('dialog');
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
  render(<ResearchComparison state={{...state,artifacts:[state.artifacts[0],old]}} onInspect={vi.fn()}/>);
  fireEvent.click(screen.getByText('迭代汇总'));
  expect(screen.getByText(/样本指纹缺失/)).toBeTruthy();
  expect(screen.queryByText('Δ +4.00 个百分点')).toBeNull();
});
