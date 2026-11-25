import type {ApprovalProps} from '../ApprovalFrame';
import {ExperimentCheckApproval} from '../experimentChecks';

export default function Approval(props: ApprovalProps) {
  return <ExperimentCheckApproval {...props} method="marginal_contribution" />;
}
