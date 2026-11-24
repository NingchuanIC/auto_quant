import {type ResultProps, resultContext} from '../result';
import {Reflection} from '../../Reflection';
import {SaveIterationFactors} from '../../SaveIterationFactors';
import {researchApi} from '../../researchApi';

export default function Result(props: ResultProps) {
  const {result, execution, state} = props;
  const {session} = state;
  const {run} = resultContext(props);
  if (!result && (execution.status === 'failed' || execution.status === 'canceled')) return null;
  return <><Reflection run={run} />{result && result.content.decision !== 'ASSESSMENT_ONLY'
    && !!result.content.proposed_next_hypothesis && <SaveIterationFactors run={run}
    saveFactor={(_runId, _iteration, factorId) => researchApi.saveStageFactor(session.id, result.id, factorId)} />}</>;
}
