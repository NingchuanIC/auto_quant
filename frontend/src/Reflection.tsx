import type {Run} from './api';

type Output = {
  decision?: string; hypothesis_assessment?: string; evidence_summary?: string; rationale: string;
  proposed_next_hypothesis?: string; proposed_next_experiment_settings?: string;
  limitations?: string[]; proposed_improvements?: string[];
};

export function Reflection({run}: {run: Run}) {
  const result = run.module_details?.reflection?.output as Output | undefined;
  if (!result) return <div className="waiting-card"><span>◷</span><h3>等待研究反思</h3></div>;
  const sections = [
    ['假设评估', result.hypothesis_assessment], ['证据摘要', result.evidence_summary], ['判断依据', result.rationale],
    ['适用范围', result.limitations?.join('\n')], ['改进建议', result.proposed_improvements?.join('\n')],
    ['后续假设', result.proposed_next_hypothesis], ['后续实验设置', result.proposed_next_experiment_settings],
  ];
  return <div className="reflection-cards">
    {result.decision === 'ASSESSMENT_ONLY' && <p className="training-footnote">本次反思仅评议现有证据。</p>}
    {sections.filter(([, body]) => body?.trim()).map(([title, body]) =>
      <article className="reflection-card" key={title}><h3>{title}</h3><p className="v2-message-text">{body}</p></article>)}
  </div>;
}
