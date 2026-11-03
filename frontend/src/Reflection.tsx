import type {Run} from './api';
type Output={hypothesis_assessment?:string;evidence_summary?:string;proposed_next_hypothesis:string;proposed_next_experiment_settings?:string;rationale:string;limitations?:string[];proposed_improvements?:string[]};
export function Reflection({run}:{run:Run}){
 const result=run.module_details?.reflection?.output as Output|undefined;
 if(!result)return <div className="waiting-card"><span>◷</span><h3>等待研究分析</h3><p>回测完成后，DeepSeek 将分析本轮结果。</p></div>;
 const reason=[result.rationale,result.hypothesis_assessment,result.evidence_summary,...(result.limitations??[]),...(result.proposed_improvements??[])].filter(Boolean).join('\n');
 return <div className="reflection-cards">{[['新假设',[result.proposed_next_experiment_settings ? `实验设置：${result.proposed_next_experiment_settings}` : '',result.proposed_next_hypothesis].filter(Boolean).join('\n')],['提出原因',reason]].map(([title,body])=><article className="reflection-card" key={title}><h3>{title}</h3><p>{body||'暂无'}</p></article>)}<p className="training-footnote">以上为模型基于本轮结果生成的分析。</p></div>;
}
