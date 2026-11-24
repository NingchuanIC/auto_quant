// @vitest-environment jsdom
import {cleanup, fireEvent, render, screen, within} from '@testing-library/react';
import {afterEach, expect, test, vi} from 'vitest';
import {ResearchCanvas} from './ResearchCanvas';
import type {Proposal, ResearchNode, ResearchState} from './researchApi';

afterEach(cleanup);

const base: ResearchState = {
  session: {id: 'timeline', title: '动量研究', brief: '检验价格动量', market: 'stock', status: 'active',
    active_turn: null, updated_at: '2026-01-01', holdout_start: null, plan: null},
  nodes: [], proposals: [], executions: [], artifacts: [], approvals: [], messages: [], activity: [],
  evidence: [], agent_error: null, cursor: 1,
};

function node(id: string, stage: string, iteration: number, status: string): ResearchNode {
  return {id, capability_id: 'stage.' + stage, title: id, iteration, status, execution_id: id,
    proposal_id: id, parent_node_ids: [], input_artifact_ids: [], output_artifact_ids: [], updated_at: '2026-01-01'};
}

function canvas(state: ResearchState) {
  return <ResearchCanvas state={state} busy={false} mutate={vi.fn()} />;
}

test('a retry stays current while another attempt, stage or round is inspected', () => {
  const nodes = [
    node('initial', 'hypothesis', 1, 'completed'), node('handoff', 'iteration', 1, 'completed'),
    node('attempt-1', 'hypothesis', 2, 'failed'), node('attempt-2', 'hypothesis', 2, 'running'),
  ];
  render(canvas({...base, nodes}));
  const nav = screen.getByRole('navigation', {name: '流程节点'});
  const stage = (name: RegExp) => within(nav).getByRole('button', {name});
  const retry = stage(/^研究假设.*attempt-2/);
  expect(retry.getAttribute('aria-current')).toBe('step');
  expect(retry.getAttribute('data-status')).toBe('running');
  fireEvent.click(stage(/^研究假设.*attempt-1/));
  expect(retry.getAttribute('aria-current')).toBe('step');
  expect(screen.getByRole('region', {name: '流程内容'}).querySelector('.v2-node-heading .v2-status')?.textContent).toBe('失败');
  expect(within(nav).queryByRole('button', {name: /^分析报告/})).toBeNull();
  fireEvent.change(within(nav).getByRole('combobox', {name: '研究轮次'}), {target: {value: '1'}});
  expect(nav.querySelector('[aria-current="step"]')).toBeNull();
  expect(stage(/^研究假设/).getAttribute('data-status')).toBe('completed');
  expect(stage(/^迭代交接/).getAttribute('data-status')).toBe('completed');
});

test('a pending proposal marks just its own stage and an archived study has no live step', () => {
  const pending: Proposal = {id: 'p', title: '准备股票池', research_question: '准备同一股票池', rationale: '公平比较',
    status: 'pending', version: 1, digest: 'a', capability_id: 'stage.preparation', skill: 'factor-research',
    preflight: {iteration: 1}, parameters: {}, input_artifact_ids: [], parent_node_ids: [], evidence_refs: [],
    expected_outputs: [], limitations: [], preserved_settings: [], changed_conditions: [], success_criteria: [], failure_criteria: []};
  const view = render(canvas({...base, proposals: [pending]}));
  const nav = screen.getByRole('navigation', {name: '流程节点'});
  expect(within(nav).getByRole('button', {name: /^实验准备.*待审批/}).getAttribute('aria-current')).toBe('step');
  expect(within(nav).queryByRole('button', {name: /^研究假设/})).toBeNull();
  const nodes = [node('failure', 'hypothesis', 1, 'failed')];
  view.rerender(canvas({...base, nodes}));
  expect(within(nav).getByRole('button', {name: /^研究假设.*失败/}).getAttribute('aria-current')).toBe('step');
  view.rerender(canvas({...base, session: {...base.session, status: 'archived'}, nodes}));
  expect(nav.querySelector('[aria-current="step"]')).toBeNull();
  expect(within(nav).getByRole('button', {name: /^研究假设/}).getAttribute('data-status')).toBe('failed');
});

test('an optional diagnostic is selectable and its metrics retain the linked evidence and validation window', () => {
  const diagnostic = {...node('validation-gap', 'diagnostic', 1, 'completed'), title: '检查两组的拟合差距', output_artifact_ids: ['d1']};
  const output = {method: 'fit_gap', experiment_id: 'train1', window: {start: '2024-01-01', end: '2024-03-31'},
    metrics: [{name: '验证损失 − 训练损失', group: 'experiment', value: 0.00123}], limitations: ['只覆盖验证区间']};
  render(canvas({...base, nodes: [diagnostic], executions: [{id: diagnostic.execution_id, node_id: diagnostic.id,
    status: 'completed', error: null, progress: null}], artifacts: [{id: 'd1', node_id: diagnostic.id, version: 1,
    schema_version: 1, type: 'StageDiagnostic', metadata: {iteration: 1}, content: output, evidence_ids: ['e-local']}],
    evidence: [{id: 'e-local', artifact_id: 'd1', kind: 'StageDiagnostic', observations: output},
      {id: 'e-other', artifact_id: 'another', kind: 'StageExperiment', observations: {}}]}));
  const path = screen.getByRole('navigation', {name: '流程节点'});
  expect(within(path).getByRole('button', {name: /检查两组的拟合差距/})).toBeTruthy();
  expect(within(path).queryByRole('button', {name: /分析报告/})).toBeNull();
  expect(screen.getByRole('cell', {name: '0.00123'})).toBeTruthy();
  expect(screen.getByText('验证区间 2024-01-01 至 2024-03-31')).toBeTruthy();
  const receipt = screen.getByRole('region', {name: '阶段审计'});
  expect(receipt.textContent).toContain('e-local');
  expect(receipt.textContent).not.toContain('e-other');
});
