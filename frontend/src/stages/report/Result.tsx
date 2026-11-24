import {type ResultProps} from '../result';
import {lazy, Suspense} from 'react';
import type {Report} from '../../AnalysisReport';
import {stageUI} from '../registry';
import {DataView} from '../../DataView';
const AnalysisReport = lazy(() => import('../../AnalysisReport'));

export default function Result(props: ResultProps) {
  const {result} = props;
  if (Array.isArray(result?.content.sections)) {
    const sections = result.content.sections as {artifact_id: string; stage: string; observations: Record<string, unknown>}[];
    return <section><h3>本轮报告汇总</h3>{sections.map(section => {
      const source = props.state.artifacts.find(item => item.id === section.artifact_id);
      const node = props.state.nodes.find(item => item.id === source?.node_id);
      const execution = props.state.executions.find(item => item.id === node?.execution_id);
      const slug = node?.capability_id.slice(6) ?? '';
      const SourceCard = stageUI[slug]?.Result;
      return <details key={section.artifact_id}><summary>{node?.title ?? section.stage}</summary>
        <p>来源产物 <code>{section.artifact_id}</code></p>
        {SourceCard && source && node && execution && !Array.isArray(source.content.sections)
          ? <SourceCard {...props} stage={slug} result={source} node={node} execution={execution}
              proposal={props.state.proposals.find(item => item.id === node.proposal_id)} />
          : <DataView value={section.observations} />}
      </details>;
    })}</section>;
  }
  return result ? <Suspense fallback={<p>正在加载聚合报告…</p>}>
    <AnalysisReport report={result.content as Report} />
  </Suspense> : null;
}
