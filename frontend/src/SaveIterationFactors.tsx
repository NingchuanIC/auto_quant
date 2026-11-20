import {useState} from 'react';
import {api,type Run} from './api';

type Factor={factor_id:string;factor_name:string;qlib_expression?:string};
export function SaveIterationFactors({run,saveFactor=api.saveFactor}:{run:Run;saveFactor?:typeof api.saveFactor}) {
 const [saved,setSaved]=useState<string[]>([]),[error,setError]=useState(''),[busy,setBusy]=useState('');
 const factors=(run.module_details?.hypothesis?.output as {factor_specifications?:Factor[]}|undefined)?.factor_specifications ?? [];
 if(!run.module_details?.evaluation || !run.module_details?.reflection || !factors.length) return null;
 async function save(f:Factor){setBusy(f.factor_id);setError('');try{await saveFactor(run.run_id,run.iteration_number,f.factor_id);setSaved(x=>[...x,`${run.iteration_number}:${f.factor_id}`])}catch(e){setError(e instanceof Error?e.message:'保存失败')}finally{setBusy('')}}
 return <section className="save-factors"><h2>保存本轮因子</h2><p>加入因子库后可在后续实验中使用，不会改变研究进度。</p>{factors.map(f=><div className="save-factor-row" key={f.factor_id}><div><strong>{f.factor_name}</strong><code>{f.qlib_expression}</code></div><button disabled={!!busy || saved.includes(`${run.iteration_number}:${f.factor_id}`)} onClick={()=>save(f)}>{saved.includes(`${run.iteration_number}:${f.factor_id}`)?'已加入':'加入因子库'}</button></div>)}{error&&<p className="error" role="alert">{error}</p>}</section>;
}
