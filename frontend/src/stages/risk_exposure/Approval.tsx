import type {ApprovalProps} from '../ApprovalFrame';
import {ExperimentCheckApproval} from '../experimentChecks';

export default function Approval(props: ApprovalProps) {
  return <ExperimentCheckApproval {...props} method="risk_exposure" />;
}
