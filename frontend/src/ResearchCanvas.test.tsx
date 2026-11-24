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

test('the registered handoff card and research summary display the saved round assessment', async () => {
  const assessment = '实验组的排序能力略有提升。';
  const handoff = {...node('handoff', 'iteration', 1, 'completed'), output_artifact_ids: ['handoff-result']};
  render(canvas({
    ...base,
    session: {...base.session, iteration_summaries: {
      '1': {rank_ic: .05, cumulative_return: .03, max_drawdown: -.07, assessment},
    }},
    nodes: [handoff],
    executions: [{id: handoff.execution_id, node_id: handoff.id, status: 'completed', error: null, progress: null}],
    artifacts: [{id: 'handoff-result', type: 'StageIteration', node_id: handoff.id, version: 1, schema_version: 1,
      evidence_ids: [], metadata: {iteration: 1}, content: {completed_iteration: 1, assessment,
        next_hypothesis: '比较更短的窗口', factors: []}}],
  }));
  expect(await screen.findByRole('heading', {name: '本轮评价'})).toBeTruthy();
  const nav = within(screen.getByRole('navigation', {name: '流程节点'}));
  fireEvent.click(nav.getByRole('button', {name: '迭代汇总'}));
  const summary = within(await screen.findByRole('dialog', {name: '研究迭代汇总'}));
  expect(summary.getByRole('cell', {name: assessment})).toBeTruthy();
  expect(summary.getByRole('cell', {name: '-7.00%'})).toBeTruthy();
});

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

test('an archived stage opens its original raw data and only its linked evidence', () => {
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
  expect(screen.getByRole('region', {name: '阶段审计'}).textContent).toContain('0.00123');
  const receipt = screen.getByRole('region', {name: '阶段审计'});
  expect(receipt.textContent).toContain('e-local');
  expect(receipt.textContent).not.toContain('e-other');
});

test('a recorded conclusion opens its cited measurement and keeps missing uncertainty distinct from a zero estimate', () => {
  const measured = {...node('measure-returns', 'measurement', 1, 'completed'), title: '比较价格动量与后续收益', output_artifact_ids: ['raw']};
  const content = {
    factor_id: 'momentum', expression: '$close/Ref($close,5)-1', pool: 'csi300', sample: 'validation',
    window: {start: '2024-01-02', end: '2024-03-29'}, label_horizon_days: 1, label_expression: 'Ref($close,-2)/Ref($close,-1)-1',
    instrument_limit: null, metrics: ['quantile_returns'], quantiles: 2,
    statistics: {signal_window: {start: '2024-01-02', end: '2024-03-27'}, signal_days: 40, universe_rows: 100,
      signal_rows: 95, paired_rows: 90, instruments: 8, sample_fingerprint: 'sample-id',
      estimates: [{metric: 'high_minus_low', mean: 0.002, ci95_low: null, ci95_high: null, days: 30, rows: 90, hac_lag: null}],
      groups: [{group: 1, mean_return: 0, days: 30, rows: 40, assigned_rows: 45},
        {group: 2, mean_return: 0.002, days: 30, rows: 50, assigned_rows: 50}], limitations: ['仅验证区间']},
  };
  const snapshot: ResearchState = {...base, nodes: [measured, node('latest', 'reflection', 2, 'completed')], artifacts: [{id: 'raw', type: 'StageMeasurement', metadata: {iteration: 1},
    content, node_id: measured.id, version: 1, schema_version: 1, evidence_ids: ['ev-1']}],
    executions: [{id: measured.execution_id, node_id: measured.id, status: 'completed', error: null, progress: null}],
    evidence: [{id: 'ev-1', artifact_id: 'raw', kind: 'StageMeasurement', observations: content}],
    session: {...base.session, conclusion: {outcome: 'inconclusive', answer: '现有样本不足以判定价格动量方向。', stop_reason: '样本范围已经覆盖。',
      limitations: ['置信区间不可用'], evidence_refs: ['ev-1'], turn_id: 'closing', created_at: '2026-01-01'}}};
  const view = render(canvas(snapshot));
  expect(screen.getByRole('article', {name: '研究结论'}).textContent).toContain('样本范围已经覆盖。');
  fireEvent.click(screen.getByRole('button', {name: /比较价格动量与后续收益.*ev-1/}));
  const archived = screen.getByRole('region', {name: '阶段审计'}).textContent;
  expect(archived).toContain('"ci95_low": null');
  expect(archived).toContain('"mean_return": 0,');
  expect(screen.getByRole('region', {name: '阶段审计'}).textContent).toContain('ev-1');
  fireEvent.click(screen.getByRole('button', {name: '研究结论 · 已收尾'}));
  expect(screen.getByRole('article', {name: '研究结论'})).toBeTruthy();
  view.rerender(canvas({...snapshot, session: base.session}));
  expect(screen.queryByRole('button', {name: /研究结论 · 已收尾/})).toBeNull();
});

test('a reflection can assess the current evidence without adding a follow-up hypothesis or closing the study', () => {
  const reflection = {...node('review-only', 'reflection', 1, 'completed'), output_artifact_ids: ['review']};
  render(canvas({...base, nodes: [reflection], executions: [{id: reflection.execution_id, node_id: reflection.id,
    error: null, progress: null, status: 'completed'}], artifacts: [{id: 'review', node_id: reflection.id,
    schema_version: 1, version: 1, type: 'StageReflection', metadata: {iteration: 1}, evidence_ids: [], content: {
      decision: 'ASSESSMENT_ONLY', evidence_summary: '已有两组观测。', hypothesis_assessment: '区间跨零。',
      rationale: '先评议现有样本。', proposed_next_hypothesis: '', limitations: [], proposed_improvements: [],
    }}]}));
  expect(screen.getByText('本次反思仅评议现有证据。')).toBeTruthy();
  expect(screen.queryByRole('heading', {name: '后续假设'})).toBeNull();
  expect(screen.queryByRole('article', {name: '研究结论'})).toBeNull();
});

test('the conclusion selector shows the original and revised records without modifying the study', () => {
  const original = {version: 1, outcome: 'contradicted' as const, answer: '原先提交的判断。', stop_reason: '首次停止依据。',
    limitations: ['原先的限制'], evidence_refs: ['original-ref'], turn_id: 'first-close', created_at: '2026-01-01'};
  const revised = {version: 2, outcome: 'inconclusive' as const, answer: '复评后的判断。', stop_reason: '复评停止依据。',
    limitations: ['复评的限制'], evidence_refs: ['revised-ref'], turn_id: 'second-close', created_at: '2026-01-02',
    validation: {measurement_check: {comparisons: [{evidence_id: 'revised-ref', metric: 'rank_ic', mean: 0.002,
      ci95_low: -0.003, ci95_high: 0.007, days: 31, rows: 620, hac_lag: 2}]}}};
  const state = {...base, session: {...base.session, conclusion: revised}, conclusion_versions: [original, revised]};
  const mutate = vi.fn();
  render(<ResearchCanvas state={state} busy={false} mutate={mutate} />);
  const article = within(screen.getByRole('article', {name: '研究结论'}));
  const versions = article.getByLabelText('结论版本') as HTMLSelectElement;
  expect(versions.value).toBe('second-close');
  expect(article.getByText('证据不足', {selector: '.v2-status'})).toBeTruthy();
  fireEvent.click(article.getByText('已核验的指标（1）'));
  expect(article.getByRole('cell', {name: '-0.003 至 0.007'})).toBeTruthy();
  fireEvent.change(versions, {target: {value: 'first-close'}});
  expect(article.getByText('与假设相反', {selector: '.v2-status'})).toBeTruthy();
  for (const value of [original.answer, original.stop_reason, ...original.limitations, ...original.evidence_refs]) {
    expect(article.getByText(value)).toBeTruthy();
  }
  expect(article.queryByText(revised.answer)).toBeNull();
  expect(article.queryByText('已核验的指标（1）')).toBeNull();
  fireEvent.change(versions, {target: {value: 'second-close'}});
  for (const value of [revised.answer, revised.stop_reason, ...revised.limitations, ...revised.evidence_refs]) {
    expect(article.getByText(value)).toBeTruthy();
  }
  expect(mutate).not.toHaveBeenCalled();
});

test('stopping clauses preserve approved wording, source observations and each version’s own assessments', () => {
  const saved = {outcome: 'inconclusive' as const, answer: '两个窗口的价格效应均不明确。', stop_reason: '已有样本覆盖不足。',
    evidence_refs: [], limitations: [], created_at: '2026-01-03'};
  const legacy = {...saved, turn_id: 'legacy', version: 1};
  const observations = [{evidence_id: 'observed', path: '/statistics/days', value: 12}];
  const clause = {criterion_id: 'time-window', evidence_id: 'registered', iteration: 3, index: 2, kind: 'failure' as const,
    status: 'met' as const, text: '行情缺失或配对样本不足时停止。', source_sha256: 'frozen-digest',
    stop_scope: 'as_written' as const,
    author_status: 'met' as const, independent_status: 'met' as const,
    evidence_refs: ['observed'], independent_evidence_refs: ['other-source'], observations, independent_observations: [],
    logic: {operator: 'or' as const, premise: '行情缺失或配对样本不足', consequence: '停止。', atoms: [
      {atom_id: 'missing', text: '行情缺失', status: 'not_met' as const, assessor_status: 'not_met' as const,
        verifier_status: 'not_met' as const, method: 'paired_reading' as const, observations: [], independent_observations: []},
      {atom_id: 'pairs', text: '配对样本不足', status: 'met' as const, assessor_status: 'met' as const,
        verifier_status: 'met' as const, method: 'paired_reading' as const, observations, independent_observations: []},
    ]}};
  const second = {...clause, criterion_id: 'window-comparison', iteration: 2, index: 1, kind: 'success' as const,
    status: 'undetermined' as const, independent_status: 'undetermined' as const, stop_scope: 'none' as const, logic: undefined,
    text: '两个窗口以相同频率记录。'};
  const unverified = {...second, criterion_id: 'stale-observation', text: '行情按交易日对齐。',
    verification_issues: {verifier: {code: 'CRITERION_EVIDENCE', message: '登记观测中没有该字段。'}}};
  const check = {criteria: [second, clause, unverified], stop_refs: [clause.criterion_id]};
  const revised = {...saved, version: 2, turn_id: 'new', validation: {criterion_check: check, measurement_check: null}};
  const discretionary = {...revised, version: 3, turn_id: 'separate', validation: {measurement_check: null,
    criterion_check: {criteria: [second], stop_refs: []}}};
  render(canvas({...base, session: {...base.session, conclusion: discretionary},
    conclusion_versions: [legacy, revised, discretionary]}));
  const versions = screen.getByLabelText('结论版本');
  expect(screen.getByText(/研究者自主决定停止/)).toBeTruthy();
  fireEvent.change(versions, {target: {value: revised.turn_id}});
  const panel = within(screen.getByRole('region', {name: '预设判据核验'}));
  const source = within(panel.getByText(clause.text).closest('li')!);
  expect(source.getByText('第 3 轮 · 失败判据 2')).toBeTruthy();
  expect(source.getByText('已满足', {selector: 'span'})).toBeTruthy();
  expect(source.getByText('仅限条款原文所述动作')).toBeTruthy();
  fireEvent.click(source.getByText('分项核验 · 任一项满足（或）'));
  expect(source.getByText('行情缺失').closest('li')?.textContent).toContain('未满足');
  expect(source.getByText('配对样本不足').closest('li')?.textContent).toContain('已满足');
  fireEvent.click(source.getByText('核对记录'));
  expect(source.getAllByText('observed/statistics/days').length).toBe(2);
  expect(source.getAllByText('12').length).toBe(2);
  expect(source.getByText('frozen-digest')).toBeTruthy();
  fireEvent.click(panel.getByText('其余预设判据（2）'));
  const comparison = within(panel.getByText(second.text).closest('li')!);
  expect(comparison.getByText('第 2 轮 · 成功判据 1')).toBeTruthy();
  expect(comparison.getByText('无法判定', {selector: 'span'})).toBeTruthy();
  const invalid = within(panel.getByText(unverified.text).closest('li')!);
  expect(invalid.getByText('系统未核证')).toBeTruthy();
  expect(invalid.getByLabelText('未核证原因').textContent).toContain('独立复核登记观测中没有该字段。');
  expect(invalid.getByText('CRITERION_EVIDENCE')).toBeTruthy();
  fireEvent.change(versions, {target: {value: legacy.turn_id}});
  expect(screen.queryByRole('region', {name: '预设判据核验'})).toBeNull();
});

test('a pending or failed closing review keeps the published version visible with its review status', () => {
  const original = {version: 1, outcome: 'inconclusive' as const, answer: '当前已保存的正文。', stop_reason: '当前停止依据。',
    limitations: [], evidence_refs: [], turn_id: 'closing', created_at: '2026-01-01'};
  const state = {...base, session: {...base.session, conclusion: original}, conclusion_versions: [original]};
  const view = render(canvas({...state, conclusion_revision: {status: 'running', error: null}}));
  expect(screen.getByRole('status', {name: '结论复核状态'}).textContent).toContain('正在复核结论');
  const error = {code: 'CONCLUSION_VALIDATION_FAILED', message: '指标比较与测量记录未对齐。', retryable: true};
  view.rerender(canvas({...state, conclusion_revision: {status: 'failed', error}}));
  const status = screen.getByRole('status', {name: '结论复核状态'});
  expect(status.textContent).toContain('本次结论复核失败');
  expect(status.textContent).toContain('当前采用第 1 版结论');
  expect(status.textContent).toContain(error.message);
  expect(screen.getByText(original.answer)).toBeTruthy();
  expect(screen.queryByLabelText('结论版本')).toBeNull();
});
