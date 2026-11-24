import {ApprovalFrame, type ApprovalProps} from '../ApprovalFrame';

export default function Approval(props: ApprovalProps) {
  const input = props.proposal.preflight.stage_input as {
    preparation?: {settings?: {model?: string; market?: string; train_start?: string; train_end?: string}};
    factor_specifications?: {factor_name: string}[];
  } | undefined;
  const settings = input?.preparation?.settings;
  return <ApprovalFrame {...props} summary={() => <section><h4>两组训练配置</h4>
    {settings && <p>{settings.model} · {settings.market} · {settings.train_start} 至 {settings.train_end}</p>}
    <dl className="v2-scope"><div><dt>对照组</dt><dd>使用准备阶段批准的对照因子</dd></div>
      <div><dt>实验组新增因子</dt><dd>{input?.factor_specifications?.map(f => f.factor_name).join('、') || '见已批准配置'}</dd></div></dl>
  </section>} />;
}
