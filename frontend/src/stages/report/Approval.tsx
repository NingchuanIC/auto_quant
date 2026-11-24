import {ApprovalFrame, type ApprovalProps} from '../ApprovalFrame';

export default function Approval(props: ApprovalProps) {
  const input = props.proposal.preflight.stage_input as {
    test_window?: string; control?: Record<string, unknown>; experiment?: Record<string, unknown>;
    sections?: {stage: string; artifact_id: string}[];
  } | undefined;
  const metrics = Object.keys({...input?.control, ...input?.experiment});
  return <ApprovalFrame {...props} summary={() => <section><h4>本次报告的依据</h4>
    {input?.sections ? <ul>{input.sections.map(section =>
      <li key={section.artifact_id}>{section.stage} · <code>{section.artifact_id}</code></li>)}</ul> :
      <><p>测试窗口 {input?.test_window}</p><p>两组比较指标 {metrics.join('、')}</p></>}
  </section>} />;
}
