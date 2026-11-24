import type {ApprovalProps} from '../ApprovalFrame';
import {DiagnosticApproval} from '../factorDiagnostics';

export default function Approval(props: ApprovalProps) {
  return <DiagnosticApproval {...props} method="factor_correlation" />;
}
