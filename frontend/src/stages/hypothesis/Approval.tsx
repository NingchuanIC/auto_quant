import {ParameterApproval} from '../ParameterApproval';
import {ApprovalFrame, type ApprovalProps} from '../ApprovalFrame';
import {useState} from 'react';
import {Input} from 'antd';

export default function Approval(props: ApprovalProps) {
  const {proposal} = props;
  const input = proposal.preflight.stage_input as {research_request?: string; experiment_settings_request?: string} | undefined;
  const [hypothesisRequest, setHypothesisRequest] = useState(input?.research_request ?? '');
  const [settingsRequest, setSettingsRequest] = useState(input?.experiment_settings_request ?? '');
  if (proposal.input_artifact_ids.length) return <ParameterApproval {...props} />;
  return <ApprovalFrame {...props} reset={() => {setHypothesisRequest(input?.research_request ?? ''); setSettingsRequest(input?.experiment_settings_request ?? '');}}
    fields={() => <div className="lab-proposal-fields"><label>检验假设<Input.TextArea value={hypothesisRequest}
        maxLength={4000} rows={3} onChange={e => setHypothesisRequest(e.target.value)} /></label>
        <label>实验设置偏好<Input.TextArea value={settingsRequest} maxLength={4000} rows={2}
          onChange={e => setSettingsRequest(e.target.value)} /></label></div>} save={() => {
      if (!hypothesisRequest.trim()) throw new Error('请输入要检验的假设。');
      return {...proposal.parameters, research_request: hypothesisRequest.trim(), experiment_settings_request: settingsRequest.trim()};
    }} />;
}
