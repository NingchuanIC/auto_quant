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
  expect(stage(/^研究假设/).getAttribute('aria-current')).toBe('step');
  expect(stage(/^研究假设/).getAttribute('data-status')).toBe('running');
  const attempts = within(nav).getByRole('combobox', {name: '阶段记录'});
  const first = within(attempts).getByRole('option', {name: /attempt-1/}) as HTMLOptionElement;
  fireEvent.change(attempts, {target: {value: first.value}});
  expect(stage(/^研究假设/).getAttribute('data-status')).toBe('running');
  expect(screen.getByRole('region', {name: '流程内容'}).querySelector('.v2-node-heading .v2-status')?.textContent).toBe('失败');
  fireEvent.click(stage(/^分析报告/));
  expect(stage(/^分析报告/).getAttribute('aria-pressed')).toBe('true');
  expect(stage(/^研究假设/).getAttribute('aria-current')).toBe('step');
  fireEvent.change(within(nav).getByRole('combobox', {name: '研究轮次'}), {target: {value: '1'}});
  expect(nav.querySelector('[aria-current="step"]')).toBeNull();
  expect(stage(/^研究假设/).getAttribute('data-status')).toBe('completed');
  expect(stage(/^分析报告/).getAttribute('data-status')).toBe('upcoming');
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
  expect(within(nav).getByRole('button', {name: /^研究假设/}).getAttribute('data-status')).toBe('upcoming');
  const nodes = [node('failure', 'hypothesis', 1, 'failed')];
  view.rerender(canvas({...base, nodes}));
  expect(within(nav).getByRole('button', {name: /^研究假设.*失败/}).getAttribute('aria-current')).toBe('step');
  view.rerender(canvas({...base, session: {...base.session, status: 'archived'}, nodes}));
  expect(nav.querySelector('[aria-current="step"]')).toBeNull();
  expect(within(nav).getByRole('button', {name: /^研究假设/}).getAttribute('data-status')).toBe('failed');
});
