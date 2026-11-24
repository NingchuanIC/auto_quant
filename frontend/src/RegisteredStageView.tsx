import {stageUI, type RegisteredStage} from './stages/registry';
import type {ResultProps} from './stages/result';
export {stageTitles, type RegisteredStage} from './stages/registry';

export default function RegisteredStageView(props: ResultProps & {stage: RegisteredStage}) {
  const Result = stageUI[props.stage].Result;
  return <Result {...props} />;
}
