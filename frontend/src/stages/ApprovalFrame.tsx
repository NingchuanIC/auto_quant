import {useState, type ReactNode} from 'react';
import {Button, Input} from 'antd';
import {DataView} from '../DataView';
import type {Proposal} from '../researchApi';

export type ApprovalProps = {
  proposal: Proposal; busy: boolean; demoActions?: ReactNode; onDiscuss: () => void;
  onEdit: (parameters: Proposal['parameters'], feedback: string) => void;
  onDecide: (action: 'approve' | 'reject', feedback: string) => void;
};
type Section = 'baseline' | 'settings';
type FrameProps = ApprovalProps & {
  summary?: (open: (section: Section) => void) => ReactNode;
  editLabel?: string; fields?: (section: Section) => ReactNode;
  reset?: () => void; save?: () => Proposal['parameters'];
};
export function ApprovalFrame({proposal, busy, onDecide, onEdit, demoActions, onDiscuss,
  summary, editLabel = '编辑', fields, reset, save}: FrameProps) {
  const [editor, setEditor] = useState<Section | null>(null);
  const [error, setError] = useState('');
  const [feedback, setFeedback] = useState('');
  const reviewReason = proposal.review_reason || proposal.confirmation_reason;
  function openEditor(section: Section) { reset?.(); setError(''); setEditor(section); }
  function edit() {
    if (!save) return;
    try { onEdit(save(), feedback); } catch (err) { setError(err instanceof Error ? err.message : String(err)); }
  }
  const scope = [
    ['输入产物', proposal.input_artifact_ids], ['证据引用', proposal.evidence_refs],
    ['保留设置', proposal.preserved_settings], ['改变的条件', proposal.changed_conditions],
  ] as const;
  const review = [
    ['预计产物', proposal.expected_outputs], ['成功条件', proposal.success_criteria],
    ['失败条件', proposal.failure_criteria], ['限制', proposal.limitations],
  ] as const;
  return <article className="v2-proposal" aria-label="待审批提案">
    <div className="v2-proposal-heading">
      <small className="v2-muted">版本 {proposal.version}</small>
      <h3>{proposal.title}</h3>
      <p>{proposal.research_question}</p>
      {proposal.rationale !== proposal.research_question && <p className="v2-proposal-rationale">{proposal.rationale}</p>}
    </div>
    {reviewReason && <div className="v2-review-reason">
      <p>{reviewReason}</p>{!demoActions && <Button size="small" onClick={onDiscuss}>在对话中回复</Button>}
    </div>}
    {!demoActions && !editor && summary?.(openEditor)}
    <dl className="v2-scope">{review.filter(([, values]) => values.length).map(([name, values]) =>
      <div key={name}><dt>{name}</dt><dd><ul>{values.map((value, index) => <li key={index}>{value}</li>)}</ul></dd></div>)}</dl>
    <details className="v2-disclosure"><summary>依赖、执行参数与预检</summary><div>
      <div className="v2-tools"><code>{proposal.capability_id}</code><code>{proposal.skill}</code></div>
      {scope.some(([, values]) => values.length) && <dl className="v2-scope">
        {scope.filter(([, values]) => values.length).map(([name, values]) =>
          <div key={name}><dt>{name}</dt><dd><ul>{values.map((value, index) => <li key={index}>{value}</li>)}</ul></dd></div>)}
      </dl>}
      <DataView value={proposal.preflight.stage_input ?? proposal.preflight} />
    </div></details>
    {demoActions ? <div className="v2-proposal-actions">{demoActions}</div> : <><label className="v2-feedback">审批反馈<Input placeholder="例如：保留公式，仅改变验证窗口" maxLength={2000}
      value={feedback} onChange={e => setFeedback(e.target.value)} /></label>
    {error && <p role="alert" className="v2-error">{error}</p>}
    {editor && fields?.(editor)}
    <div className="v2-proposal-actions">
      {editor ? <><Button type="primary" disabled={busy} onClick={edit}>{editor === 'baseline' ? '保存对照因子' : '保存新版本'}</Button>
        <Button disabled={busy} onClick={() => {setEditor(null); setError('');}}>取消编辑</Button></> :
        <><Button type="primary" disabled={busy} onClick={() => onDecide('approve', feedback)}>批准执行</Button>
          {save && <Button disabled={busy} onClick={() => openEditor('settings')}>{editLabel}</Button>}
          <Button disabled={busy} onClick={() => onDecide('reject', feedback)}>拒绝</Button></>}
    </div></>}
  </article>;
}

