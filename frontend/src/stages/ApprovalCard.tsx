import type {ReactNode} from 'react';
import type {ModelAccess} from '../modelAccess';
import {researchApi, type Proposal} from '../researchApi';
import {stageUI} from './registry';
import {ParameterApproval} from './ParameterApproval';

export function ApprovalCard({sessionId, proposal, apiKey, busy, mutate, onDiscuss, demoActions}: {
  sessionId: string; proposal: Proposal; apiKey: ModelAccess; busy: boolean;
  mutate: (action: () => Promise<unknown>) => void; onDiscuss: () => void; demoActions?: ReactNode;
}) {
  const Template = stageUI[proposal.capability_id.replace(/^stage\./, '')]?.Approval ?? ParameterApproval;
  return <Template {...{proposal, busy, demoActions, onDiscuss}}
    onEdit={(parameters, feedback) => mutate(() => researchApi.edit(sessionId, proposal, parameters, feedback))}
    onDecide={(action, feedback) => mutate(() => researchApi.decide(sessionId, proposal, action, feedback, apiKey))} />;
}
