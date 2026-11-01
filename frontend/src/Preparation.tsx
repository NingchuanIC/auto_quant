import type {PreparationSettings} from './api';

export const defaultSettings: PreparationSettings = {model:'LightGBM',market:'csi300',instrument_limit:null,max_depth:8,num_leaves:210,learning_rate:0.2,num_boost_round:1000,early_stopping_rounds:50,train_start:'2008-01-01',train_end:'2014-12-31',valid_start:'2015-01-01',valid_end:'2016-12-31',test_start:'2017-01-01',test_end:'2020-08-01'};
export function PreparationSettingsForm({value,onChange}:{value:PreparationSettings;onChange:(value:PreparationSettings)=>void}) {
 const numberFields: [keyof PreparationSettings,string,number,number,number][] = [['max_depth','树最大深度',1,32,1],['num_leaves','叶节点数',2,2048,1],['learning_rate','学习率',0.001,1,0.001],['num_boost_round','训练轮数',1,100000,1],['early_stopping_rounds','提前停止轮数',1,10000,1]];
 const dateFields: [keyof PreparationSettings,string][] = [['train_start','训练开始'],['train_end','训练结束'],['valid_start','验证开始'],['valid_end','验证结束'],['test_start','测试开始'],['test_end','测试结束']];
 return <><label className="model-select">实验模型<select value={value.model} onChange={e=>onChange({...value,model:e.target.value})}><option>LightGBM</option><option>XGBoost</option></select></label><details className="settings"><summary>实验详细设置</summary><div className="settings-inner"><p>数据源为 Qlib 官方 A 股日频示例数据。基础因子取 Alpha158 的 20 个表达式。默认标签为 t+1 收盘价至 t+2 收盘价的一日收益；三个数据区间末尾各剔除两个交易日的标签。叶节点数仅适用于 LightGBM。设置标的上限会使用固定股票列表，不再按指数成分历史变化。</p><div className="settings-grid"><label>股票池<select value={value.market} onChange={e=>onChange({...value,market:e.target.value})}><option value="csi300">沪深 300</option><option value="csi500">中证 500</option><option value="all">全部 A 股</option></select></label><label>标的数量上限（留空为全部）<input type="number" min="1" max="3000" placeholder="全部" value={value.instrument_limit ?? ''} onChange={e=>onChange({...value,instrument_limit:e.target.value ? Number(e.target.value) : null})}/></label>{numberFields.filter(([key])=>value.model==='LightGBM'||key!=='num_leaves').map(([key,label,min,max,step])=><label key={key}>{label}<input type="number" min={min} max={max} step={step} value={value[key] ?? ''} onChange={e=>onChange({...value,[key]:Number(e.target.value)})}/></label>)}{dateFields.map(([key,label])=><label key={key}>{label}<input type="date" value={value[key] ?? ''} onChange={e=>onChange({...value,[key]:e.target.value})}/></label>)}</div></div></details></>;
}
type PreparedFactor = {name:string;category:string;required_fields:string[];status:string;detail:string};
type Output = {model_status?:string;model_detail?:string;data_status?:string;data_detail?:string;factors?:PreparedFactor[];requirements?:{name:string;kind:string;status:string;detail:string}[];settings?:PreparationSettings};
export function pendingPreparation(hypothesis:unknown, settings:PreparationSettings): Output {
 const base=['KMID','KLEN','KMID2','KUP','KUP2','KLOW','KLOW2','KSFT','KSFT2','OPEN0','HIGH0','LOW0', ...['ROC','MA'].flatMap(op=>[5,10,20,60].map(n=>`${op}${n}`))];
 const factors = ((hypothesis as {factor_specifications?:{factor_name:string;required_fields:string[]}[]})?.factor_specifications ?? []);
 return {settings, model_status:'PENDING',model_detail:'正在检查模型库。',data_status:'PENDING',data_detail:'正在下载或检查数据；首次下载可能需要较长时间。',factors:[...base.map(name=>({name,category:'基础因子',required_fields:[],status:'PENDING',detail:'等待数据检查'})),...factors.map(f=>({name:f.factor_name,category:'新因子',required_fields:f.required_fields || [],status:'PENDING',detail:'等待数据检查'}))]};
}
export function PreparationCards({value}:{value:unknown}) {
 const data=value as Output;
 const label=(status:string|undefined,ready:string) => status==='READY'?ready:status==='PENDING'?'准备中':'未就绪';
 const style=(status:string|undefined)=>status==='READY'?'success':status==='PENDING'?'running':'failed';
 const factors = data.factors ?? [];
 const newFactors = factors.filter(factor => factor.category === '新因子');
 const baseFactors = factors.filter(factor => factor.category !== '新因子');
 const factorCard = (factor:PreparedFactor,index:number) => <article className={'prep-card factor-readiness '+(factor.category==='新因子'?'new-factor':'')} key={`${factor.category}-${factor.name}-${index}`}><div className="prep-row"><div><small className={factor.category==='新因子'?'new-factor-badge':''}>{factor.category}</small><h3>{factor.name}</h3></div><span className={'status '+style(factor.status)}>{label(factor.status,'数据已抽样检查')}</span></div><p>{factor.required_fields.join('、') || (factor.status === 'PENDING' ? '正在检查所需字段' : '所需数据未明确')} · {factor.detail}</p></article>;
 return <div className="prep-results">
  <div className="factor-heading"><div><h2>实验准备</h2><p>模型和各因子的原始数据准备情况</p></div></div>
  <div className="experiment-groups" aria-label="实验分组方案">
   <article className="group-card experiment-group"><span className="group-badge">实验组</span><h3>添加新因子</h3><p>基础因子 + 本次研究的新因子</p><span className="group-note">{newFactors.length} 个新因子 · 待实验</span></article>
   <article className="group-card control-group"><span className="group-badge">对照组</span><h3>不添加新因子</h3><p>仅使用基础因子</p><span className="group-note">基准方案 · 待实验</span></article>
  </div>
  <article className="prep-card"><div className="prep-row"><div><small>选择的模型</small><h3>{data.settings?.model ?? 'LightGBM'}</h3></div><span className={'status '+style(data.model_status)}>{label(data.model_status,'已就绪')}</span></div><p>{data.model_detail || '模型准备状态暂无'}</p></article>
  <article className="prep-card"><div className="prep-row"><div><small>数据源</small><h3>Qlib A 股日频 · {({csi300:'沪深 300',csi500:'中证 500',all:'全部 A 股'} as Record<string,string>)[data.settings?.market ?? 'csi300']}</h3></div><span className={'status '+style(data.data_status)}>{label(data.data_status,'已抽样检查')}</span></div><p>{data.data_detail}</p>{data.requirements?.map((item,index)=><p key={`${item.name}-${index}`}>{item.name}：{item.status === 'READY' ? '已检查' : '未就绪'} · {item.detail}</p>)}</article>
  <div className="factor-heading"><h2>新因子数据准备</h2><span>{newFactors.length} 个因子</span></div>
  {newFactors.length ? newFactors.map(factorCard) : <div className="factor-empty">暂无新因子</div>}
  <div className="factor-heading"><h2>基础因子数据准备</h2><span>{baseFactors.length} 个因子</span></div>
  {baseFactors.map(factorCard)}
 </div>;
}
