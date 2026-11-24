import {type ResultProps, TestExposureNote, resultContext} from '../result';
import {lazy, Suspense, useCallback} from 'react';
import {researchApi} from '../../researchApi';
const Evaluation = lazy(() => import('../../Evaluation').then(module => ({default: module.Evaluation})));

export default function Result(props: ResultProps) {
  const {node, result, state} = props;
  const {session} = state;
  const {run} = resultContext(props);
  const artifactId = result?.id;
  const loadSeries = useCallback(() => artifactId ? researchApi.series(session.id, artifactId) : Promise.resolve({}), [session.id, artifactId]);
  return <Suspense fallback={<p>正在加载评估页面…</p>}>
    <TestExposureNote artifact={result} />
    <Evaluation run={run} running={node.status === 'running'} loadSeries={loadSeries} />
  </Suspense>;
}
