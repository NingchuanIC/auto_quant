import type {Run} from './api';
type Output={decision?:string;validation_target?:string;hypothesis_assessment?:string;evidence_summary?:string;proposed_next_hypothesis:string;proposed_next_experiment_settings?:string;rationale:string;limitations?:string[];proposed_improvements?:string[]};
export function Reflection({run}:{run:Run}){
 const result=run.module_details?.reflection?.output as Output|undefined;
 if(!result)return <div className="waiting-card"><span>◷</span><h3>等待研究分析</h3><p>回测完成后，DeepSeek 将分析本轮结果。</p></div>;
 const reason=[result.rationale,result.evidence_summary,...(result.limitations??[]),...(result.proposed_improvements??[])].filter(Boolean).join('\n');
 const decisions: Record<string,string> = {END:'结束研究',RECHECK_WINDOW:'保持公式不变，换开发窗口复核',NEW_FACTOR:'提出新因子假设'};
 const decision = decisions[result.decision ?? ''];
 const rows = [['假设验证结果',result.hypothesis_assessment]];
 if (decision) rows.push(['本轮决定',decision]);
 if (result.validation_target) rows.push(['下一轮待验证',result.validation_target]);
 if (result.proposed_next_hypothesis && result.decision !== 'RECHECK_WINDOW') rows.push(['新假设',result.proposed_next_hypothesis]);
 rows.push(['决定依据',reason]);
 return <div className="reflection-cards">{rows.map(([title,body])=><article className="reflection-card" key={title}><h3>{title}</h3><p>{body||'暂无'}</p></article>)}<p className="training-footnote">以上为模型基于本轮结果生成的分析。</p></div>;
}
