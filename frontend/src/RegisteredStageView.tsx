import {lazy, Suspense, useCallback, useEffect, useState} from 'react';
import type {Detail, Event, PreparationSettings, Run} from './api';
import {Experiment} from './Experiment';
import {PreparationCards, pendingPreparation} from './Preparation';
import {Reflection} from './Reflection';
import {MeasurementResult, type Measurement} from './Measurement';
import {SaveIterationFactors} from './SaveIterationFactors';
import {artifactSeriesUrl, researchApi, type Execution, type Proposal, type ResearchArtifact, type ResearchNode, type ResearchState} from './researchApi';

import type {Report} from './AnalysisReport';

const AnalysisReport = lazy(() => import('./AnalysisReport'));
const FactorCards = lazy(() => import('./FactorCards').then(module => ({default: module.FactorCards})));
const Evaluation = lazy(() => import('./Evaluation').then(module => ({default: module.Evaluation})));

export const stageTitles = {
  hypothesis: '研究假设', preparation: '实验准备', experiment: '实验执行',
  evaluation: '结果评估', diagnostic: '补充诊断', measurement: '因子与后续收益',
  report: '分析报告', reflection: '研究反思', iteration: '迭代交接',
} as const;
export type RegisteredStage = keyof typeof stageTitles;

function moduleDetail(artifact: ResearchArtifact): Detail {
  return {input: artifact.metadata.stage_input, output: artifact.content, metadata: artifact.metadata};
}

type Handoff = {completed_iteration: number; next_hypothesis: string;
  factors: {factor_id: string; factor_name: string; qlib_expression: string}[]};

type TestExposure = {window: {start: string; end: string}; status: 'first_observation' | 'overlapping_window'; prior_artifact_ids: string[]};
function TestExposureNote({artifact}: {artifact?: ResearchArtifact}) {
  const exposure = artifact?.metadata.test_exposure as TestExposure | undefined;
  if (!exposure) return null;
  return <section className="lab-test-exposure" aria-label="测试样本使用记录">
    <strong>{exposure.status === 'overlapping_window' ? '测试窗口与既有结果重叠' : '本研究首次观察该测试窗口'}</strong>
    <p>{exposure.window.start} 至 {exposure.window.end}</p>
    {exposure.status === 'overlapping_window' && <details><summary>查看重叠的既有产物（{exposure.prior_artifact_ids.length}）</summary>
      <p>本次结果再次使用已观察的测试区间，不能作为独立样本验证。</p>
      {exposure.prior_artifact_ids.map(id => <code key={id}>{id}</code>)}</details>}
  </section>;
}

export default function RegisteredStageView({stage, state, node, execution, proposal, result, onStop}: {
  stage: RegisteredStage; state: ResearchState; node: ResearchNode; execution: Execution;
  proposal?: Proposal; result?: ResearchArtifact; onStop: () => Promise<unknown>;
}) {
  const {session} = state;
  const [events, setEvents] = useState<Event[]>([]);
  const [logError, setLogError] = useState('');
  const input = result?.metadata.stage_input ?? proposal?.preflight.stage_input;
  const values = input as {settings?: PreparationSettings; hypothesis?: unknown; preparation?: {settings?: PreparationSettings}} | undefined;
  const settings = values?.settings ?? values?.preparation?.settings;
  const iteration = Number(result?.metadata.iteration ?? proposal?.preflight.iteration ?? 1);
  const lineage = result?.metadata.stage_lineage as Record<string, string> | undefined;
  const details: Record<string, Detail> = {};
  if (result) details[stage] = moduleDetail(result);
  for (const [name, ref] of Object.entries(lineage ?? {})) {
    const artifact = state.artifacts.find(item => item.id === ref);
    if (artifact) details[name] = moduleDetail(artifact);
  }
  const run: Run = {
    run_id: node.execution_id, asset_type: session.market, user_request: session.brief ?? '', current_stage: stage,
    run_status: node.status === 'canceled' ? 'CANCELLED' : node.status.toUpperCase(),
    iteration_number: iteration, maximum_iterations: iteration,
    pending_approval: false, outcome: null, error: execution.error?.message ?? null,
    preparation_settings: settings, module_details: details,
  };

  useEffect(() => {
    if (stage !== 'experiment') return;
    let current = true;
    researchApi.logs(session.id, execution.id).then(items => {
      if (!current) return;
      setLogError('');
      setEvents(items.map(item => ({
        sequence: item.sequence, timestamp: item.timestamp, module_name: stage, severity: 'INFO',
        event_type: String(item.payload.source ?? (item.type === 'execution.started' ? 'MODULE_STARTED' : item.type)),
        message: String(item.payload.message ?? ''), payload: {...item.payload, iteration},
      })));
    }).catch(err => { if (current) setLogError(err.message); });
    return () => { current = false; };
  }, [stage, state.cursor, session.id, execution.id, iteration]);

  const artifactId = result?.id;
  const loadSeries = useCallback(() => artifactId ? researchApi.series(session.id, artifactId) : Promise.resolve({}), [session.id, artifactId]);
  switch (stage) {
    case 'hypothesis': {
      const description = result?.content.hypothesis_description;
      return result ? <>
        {typeof description === 'string' && <div className="hypothesis-summary"><p>{description}</p></div>}
        <Suspense fallback={<p>正在加载因子方案…</p>}><FactorCards value={result.content} /></Suspense>
      </> : null;
    }
    case 'preparation':
      return result ? <PreparationCards showHeading={false} value={result.content} /> :
        settings && node.status === 'running' ? <PreparationCards showHeading={false} value={pendingPreparation(values?.hypothesis, settings)} /> : null;
    case 'experiment':
      return <>{logError && <p role="alert">{logError}</p>}<Experiment run={run} events={events} onStop={onStop} /></>;
    case 'evaluation':
      return <Suspense fallback={<p>正在加载评估页面…</p>}>
        <TestExposureNote artifact={result} />
        <Evaluation run={run} running={node.status === 'running'} loadSeries={loadSeries} />
      </Suspense>;
    case 'measurement':
      return result ? <><TestExposureNote artifact={result} /><MeasurementResult result={result.content as Measurement} />
        {result.integrity?.some(item => item.name === 'daily.json') && <a className="lab-daily-file"
          href={artifactSeriesUrl(session.id, result.id)} download="daily.json">下载逐日测量记录（JSON）</a>}</> : null;
    case 'diagnostic': {
      if (!result) return null;
      const diagnostic = result.content as {method: string; experiment_id: string; window: {start: string; end: string};
        metrics: {name: string; group: string; value: number}[]; limitations: string[]};
      const groups: Record<string, string> = {control: '对照组', experiment: '实验组', comparison: '两组对比'};
      return <div className="lab-diagnostic">
        <h3>{diagnostic.method === 'fit_gap' ? '训练与验证损失差距' : '验证窗稳定性'}</h3>
        <p className="v2-muted">验证区间 {diagnostic.window.start} 至 {diagnostic.window.end}</p>
        <div className="v2-table-scroll"><table><thead><tr><th>指标</th><th>组别</th><th>数值</th></tr></thead>
          <tbody>{diagnostic.metrics.map((metric, i) => <tr key={i}><th scope="row">{metric.name}</th>
            <td>{groups[metric.group] ?? metric.group}</td>
            <td>{Number.isFinite(metric.value) ? metric.value.toLocaleString('zh-CN', {maximumSignificantDigits: 7}) : '—'}</td>
          </tr>)}</tbody></table></div>
        {!!diagnostic.limitations.length && <section><h4>解释边界</h4><ul>{diagnostic.limitations.map((item, i) => <li key={i}>{item}</li>)}</ul></section>}
      </div>;
    }
    case 'report':
      return result ? <Suspense fallback={<p>正在加载分析报告…</p>}>
        <AnalysisReport report={result.content as Report} />
      </Suspense> : null;
    case 'reflection':
      return <><Reflection run={run} />{result && result.content.decision !== 'ASSESSMENT_ONLY'
        && !!result.content.proposed_next_hypothesis && <SaveIterationFactors run={run}
        saveFactor={(_runId, _iteration, factorId) => researchApi.saveStageFactor(session.id, result.id, factorId)} />}</>;
    case 'iteration': {
      if (!result) return null;
      const handoff = result.content as Handoff;
      return <section className="v2-handoff-card">
        <h3>第 {handoff.completed_iteration} 轮收尾</h3>
        <p>以下 Qlib 表达式将作为第 {handoff.completed_iteration + 1} 轮「研究假设」的输入。</p>
        {handoff.factors.map(factor => <div key={factor.factor_id}><strong>{factor.factor_name}</strong>
          <pre><code>{factor.qlib_expression}</code></pre></div>)}
        <details className="v2-disclosure"><summary>下一轮假设</summary><p className="v2-message-text">{handoff.next_hypothesis}</p></details>
      </section>;
    }
  }
}
