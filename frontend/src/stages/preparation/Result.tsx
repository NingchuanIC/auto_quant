import {type ResultProps, resultContext} from '../result';
import {PreparationCards, pendingPreparation} from '../../Preparation';

export default function Result(props: ResultProps) {
  const {state, node, result} = props;
  const {settings, values, iteration} = resultContext(props);
  const hypothesisArtifact = [...state.artifacts].reverse().find(
    item => item.type === 'StageHypothesis' && (node.parent_node_ids.includes(item.node_id) || item.metadata.iteration === iteration),
  ) ?? [...state.artifacts].reverse().find(item => item.type === 'StageHypothesis');
  const hypothesis = values?.hypothesis ?? hypothesisArtifact?.content;
  return result ? <PreparationCards showHeading={false} value={result.content} hypothesis={hypothesis} /> :
    settings && node.status === 'running' ? <PreparationCards showHeading={false} value={pendingPreparation(hypothesis, settings)} hypothesis={hypothesis} /> : null;
}
