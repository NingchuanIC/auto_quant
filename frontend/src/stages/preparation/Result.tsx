import {type ResultProps, resultContext} from '../result';
import {PreparationCards, pendingPreparation} from '../../Preparation';

export default function Result(props: ResultProps) {
  const {node, result} = props;
  const {settings, values} = resultContext(props);
  return result ? <PreparationCards showHeading={false} value={result.content} /> :
    settings && node.status === 'running' ? <PreparationCards showHeading={false} value={pendingPreparation(values?.hypothesis, settings)} /> : null;
}
