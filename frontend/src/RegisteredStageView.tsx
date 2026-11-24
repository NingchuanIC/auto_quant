import {lazy, Suspense, useCallback, useEffect, useState} from 'react';
import type {Detail, Event, PreparationSettings, Run} from './api';
import {AnalysisReport, type Report} from './AnalysisReport';
import {Experiment} from './Experiment';
import {PreparationCards, pendingPreparation} from './Preparation';
import {Reflection} from './Reflection';
import {SaveIterationFactors} from './SaveIterationFactors';
import {researchApi, type Execution, type Proposal, type ResearchArtifact, type ResearchNode, type ResearchState} from './researchApi';

const FactorCards = lazy(() => import('./FactorCards').then(module => ({default: module.FactorCards})));
const Evaluation = lazy(() => import('./Evaluation').then(module => ({default: module.Evaluation})));

export const stageTitles = {
  hypothesis: '研究假设', preparation: '实验准备', experiment: '实验执行',
  evaluation: '结果评估', diagnosis: '过拟合风险诊断', report: '分析报告', reflection: '研究反思', iteration: '迭代交接',
} as const;
export type RegisteredStage = keyof typeof stageTitles;

function moduleDetail(artifact: ResearchArtifact): Detail {
  return {input: artifact.metadata.stage_input, output: artifact.content, metadata: artifact.metadata};
}

type Handoff = {completed_iteration: number; next_hypothesis: string;
  factors: {factor_id: string; factor_name: string; qlib_expression: string}[]};

const numberFormat = new Intl.NumberFormat('zh-CN', {maximumSignificantDigits: 6});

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
        {typeof description === 'string' && <div className="hypothesis-summary"><span>研究假设</span><p>{description}</p></div>}
        <Suspense fallback={<p>正在加载因子方案…</p>}><FactorCards value={result.content} /></Suspense>
      </> : null;
    }
    case 'preparation':
      return result ? <PreparationCards value={result.content} /> :
        settings && node.status === 'running' ? <PreparationCards value={pendingPreparation(values?.hypothesis, settings)} /> : null;
    case 'experiment':
      return <>{logError && <p role="alert">{logError}</p>}<Experiment run={run} events={events} onStop={onStop} /></>;
    case 'evaluation':
      return <Suspense fallback={<p>正在加载评估页面…</p>}>
        <Evaluation run={run} running={node.status === 'running'} loadSeries={loadSeries} />
      </Suspense>;
    case 'diagnosis': {
      if (!result) return null;
      const d = result.content as {evaluation_id: string; triggers: {message: string}[]; findings: string[];
        risk_interpretation: string; next_step: string;
        interval: {valid_days: number; lower: number | null; upper: number | null;
          config: {confidence: number; block_length: number; draws: number; seed: number}; completed_draws: number}};
      const ci = d.interval;
      return <section className="v2-report-card">
        <h3>本轮触发原因</h3><ul>{d.triggers.map(t => <li key={t.message}>{t.message}</li>)}</ul>
        <h3>验证期平均排名增益</h3>
        <p>{ci.config.confidence * 100}% 区间 {ci.lower === null || ci.upper === null ? '不可估计' :
          `[${numberFormat.format(ci.lower)}, ${numberFormat.format(ci.upper)}]`} · 有效 {ci.valid_days} 天</p>
        <p>块长 {ci.config.block_length} 个交易日 · 完成 {ci.completed_draws} / {ci.config.draws} 次抽样 · 种子 {ci.config.seed}</p>
        {d.findings.map(f => <p key={f}>{f}</p>)}<p>{d.risk_interpretation}</p>
        <h3>下一步建议</h3><p>{d.next_step}</p><small>来源评估 {d.evaluation_id}</small>
      </section>;
    }
    case 'report':
      return result ? <AnalysisReport report={result.content as Report} /> : null;
    case 'reflection':
      return <>{node.round_completed && <p>第 {iteration} 轮已完成报告与反思</p>}<Reflection run={run} />{session.status !== 'stopped' && result && <SaveIterationFactors run={run}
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
