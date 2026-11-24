import {ApprovalFrame, type ApprovalProps} from '../ApprovalFrame';

export default function Approval(props: ApprovalProps) {
  const handoff = props.proposal.preflight.stage_input as {
    completed_iteration?: number; assessment?: string; next_hypothesis?: string;
    factors?: {factor_name: string; qlib_expression?: string}[];
  } | undefined;
  return <ApprovalFrame {...props} summary={() => <section>
    {handoff?.assessment && <><h4>写入迭代汇总的本轮评价</h4><p>{handoff.assessment}</p></>}
    <h4>交给下一轮的假设</h4><p>{handoff?.next_hypothesis}</p>
    <ul>{handoff?.factors?.map((factor, index) => <li key={index}><strong>{factor.factor_name}</strong>
      {factor.qlib_expression && <pre>{factor.qlib_expression}</pre>}</li>)}</ul>
  </section>} />;
}
