import type {Run} from './api';
type Output={hypothesis_assessment:string;evidence_summary:string;proposed_next_hypothesis:string;rationale:string;limitations:string[];proposed_improvements:string[]};
export function Reflection({run}:{run:Run}){
 const result=run.module_details?.reflection?.output as Output|undefined;
 if(!result)return <div className="waiting-card"><span>◷</span><h3>等待研究分析</h3><p>回测完成后，DeepSeek 将分析本轮结果。</p></div>;
 return <div className="reflection-cards">{[['假设验证',result.hypothesis_assessment],['观察到的现象',result.evidence_summary],['新假设',result.proposed_next_hypothesis],['提出原因',result.rationale],['局限与后续验证', [...(result.limitations??[]),...(result.proposed_improvements??[])].join('\n')]].map(([title,body])=><article className="reflection-card" key={title}><h3>{title}</h3><p>{body||'暂无'}</p></article>)}<p className="training-footnote">以上为模型基于本轮结果生成的分析，下一轮不会自动执行。</p></div>;
}
