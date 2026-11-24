import {ApprovalFrame, type ApprovalProps} from '../ApprovalFrame';

export default function Approval(props: ApprovalProps) {
  const input = props.proposal.preflight.stage_input as {
    experiment?: {execution_status?: string; group_results?: {group: string}[];
      training_metadata?: {settings?: {test_start: string; test_end: string}}};
  } | undefined;
  const experiment = input?.experiment;
  const settings = experiment?.training_metadata?.settings;
  return <ApprovalFrame {...props} summary={() => <section><h4>待评估的训练结果</h4>
    {settings && <p>测试窗口 {settings.test_start} 至 {settings.test_end}</p>}
    <ul>{experiment?.group_results?.map(row => <li key={row.group}>{row.group === 'control' ? '对照组' : '实验组'}</li>)}</ul>
  </section>} />;
}
