import {ApprovalFrame, type ApprovalProps} from '../ApprovalFrame';
import {useState} from 'react';

export default function Approval(props: ApprovalProps) {
  const initial = String(props.proposal.parameters.mode ?? '');
  const [reflectionMode, setReflectionMode] = useState(initial);
  return <ApprovalFrame {...props} reset={() => setReflectionMode(initial)} fields={() => <label className="lab-policy-field">反思方式<select value={reflectionMode} onChange={e => setReflectionMode(e.target.value)}>
        <option value="">由研究助手判断</option><option value="assessment_only">仅评议现有证据</option>
        <option value="propose_followup">提出后续研究方案</option></select></label>}
    save={() => ({...props.proposal.parameters, mode: reflectionMode || undefined})} />;
}
