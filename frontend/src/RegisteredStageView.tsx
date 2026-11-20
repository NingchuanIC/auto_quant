import {lazy, Suspense, useCallback, useEffect, useState} from 'react';
import type {Detail, Event, PreparationSettings, Run} from './api';
import {Experiment} from './Experiment';
import {PreparationCards, pendingPreparation} from './Preparation';
import {Reflection} from './Reflection';
import {SaveIterationFactors} from './SaveIterationFactors';
import {researchApi, type Execution, type Proposal, type ResearchArtifact, type ResearchNode, type ResearchState} from './researchApi';

const FactorCards = lazy(() => import('./FactorCards').then(module => ({default: module.FactorCards})));
const Evaluation = lazy(() => import('./Evaluation').then(module => ({default: module.Evaluation})));

export const stageTitles = {
  hypothesis: '研究假设', preparation: '实验准备', experiment: '实验执行',
  evaluation: '结果评估', report: '分析报告', reflection: '研究反思', iteration: '迭代交接',
} as const;
export type RegisteredStage = keyof typeof stageTitles;

function moduleDetail(artifact: ResearchArtifact): Detail {
  return {input: artifact.metadata.stage_input, output: artifact.content, metadata: artifact.metadata};
}

type Report = {test_window: string; summary: string; limitations: string[]; evaluation_warnings: string[];
  findings: {metric: string; control: number | null; experiment: number | null; interpretation: string}[]};
type Handoff = {completed_iteration: number; next_hypothesis: string;
  factors: {factor_id: string; factor_name: string; qlib_expression: string}[]};

const measureLabel: Record<string, string> = {ic: 'IC', icir: 'ICIR', rank_ic: 'Rank IC', rank_icir: 'Rank ICIR',
  cumulative_return: '累计收益', annualized_return: '年化收益', max_drawdown: '最大回撤',
  risk_adjusted_return: '收益风险比', excess_information_ratio: '超额信息比率',
  average_turnover: '平均换手率', total_cost: '累计成本', days: '回测交易日'};
const numberFormat = new Intl.NumberFormat('zh-CN', {maximumSignificantDigits: 6});
const percentageFormat = new Intl.NumberFormat('zh-CN', {style: 'percent', maximumFractionDigits: 3});

function reportValue(metric: string, value: number | null) {
  if (value === null) return '—';
  return (/^(cumulative_return|annualized_return|max_drawdown|average_turnover|total_cost)$/.test(metric)
    ? percentageFormat : numberFormat).format(value);
}

function AnalysisReport({report}: {report: Report}) {
  return <section className="v2-report-card">
    <p className="v2-muted">测试区间 {report.test_window}</p><p>{report.summary}</p>
    <div className="v2-report-table"><table>
      <thead><tr><th scope="col">指标</th><th scope="col">对照组</th><th scope="col">实验组</th><th scope="col">分析</th></tr></thead>
      <tbody>{report.findings.map(item => <tr key={item.metric}>
        <th scope="row">{measureLabel[item.metric] ?? item.metric}</th>
        <td>{reportValue(item.metric, item.control)}</td><td>{reportValue(item.metric, item.experiment)}</td><td>{item.interpretation}</td>
      </tr>)}</tbody>
    </table></div>
    <h3>结论边界</h3><ul>{[...new Set([...report.limitations, ...report.evaluation_warnings])].map(item => <li key={item}>{item}</li>)}</ul>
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
    case 'report':
      return result ? <AnalysisReport report={result.content as Report} /> : null;
    case 'reflection':
      return <><Reflection run={run} />{result && <SaveIterationFactors run={run}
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
