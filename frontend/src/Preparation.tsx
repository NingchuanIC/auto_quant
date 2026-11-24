import {useId} from 'react';
import type {PreparationSettings} from './api';

export const defaultSettings: PreparationSettings = {asset_type:'stock',model:'LightGBM',market:'test250',instrument_limit:null,max_depth:8,num_leaves:210,learning_rate:0.2,num_boost_round:1000,early_stopping_rounds:50,linear_estimator:'ols',linear_alpha:0,linear_fit_intercept:false,mlp_learning_rate:0.001,mlp_max_steps:300,mlp_batch_size:2000,mlp_hidden_size:256,mlp_early_stop_rounds:50,mlp_eval_steps:20,mlp_optimizer:'gd',mlp_weight_decay:0,train_start:'2017-09-25',train_end:'2018-06-29',valid_start:'2018-07-02',valid_end:'2018-09-28',test_start:'2018-10-08',test_end:'2019-04-26'};
export const futureDefaultSettings: PreparationSettings = {...defaultSettings, asset_type:'future',market:'main_dev',train_start:'2008-01-01',train_end:'2014-12-31',valid_start:'2015-01-01',valid_end:'2016-12-31',test_start:'2017-01-01',test_end:'2020-08-01'};
function returnWindow(days: 1 | 5 = 1) {
  return `从信号日后的第 1 个交易日收盘到第 ${days + 1} 个交易日收盘，计算 ${days} 个交易日的收益。`;
}

export function PreparationSettingsForm({value,onChange}:{value:PreparationSettings;onChange:(value:PreparationSettings)=>void}) {
 const horizon = value.label_horizon_days ?? 1;
 const windowId = useId();
 const numberFields: [keyof PreparationSettings,string,number,number,number][] = [['max_depth','树最大深度',1,32,1],['num_leaves','叶节点数',2,2048,1],['learning_rate','学习率',0.001,1,0.001],['num_boost_round','训练轮数',1,100000,1],['early_stopping_rounds','提前停止轮数',1,10000,1]];
 const dateFields: [keyof PreparationSettings,string][] = [['train_start','训练开始'],['train_end','训练结束'],['valid_start','验证开始'],['valid_end','验证结束'],['test_start','测试开始'],['test_end','测试结束']];
 return <><label className="model-select">实验模型<select value={value.model} onChange={e=>onChange({...value,model:e.target.value})}><option>LightGBM</option><option>XGBoost</option><option>LinearModel</option><option>MLP</option></select></label><details className="settings"><summary>实验详细设置</summary><div className="settings-inner"><p>{value.asset_type === 'future' ? '数据源为期货普通合约动态主力开发池。前一交易日持仓量决定下一交易日的成分。' : '数据源为 Qlib 官方 A 股日频示例数据。'}对照因子在上方选择。树模型参数仅对 LightGBM 和 XGBoost 生效。{value.asset_type === 'stock' ? '设置标的上限会使用固定股票列表，不再按指数成分历史变化。' : '期货池按日动态变化，不支持固定标的上限。'}</p>
  <p id={windowId}>{returnWindow(horizon)}训练、验证和测试区间分别剔除最后 {horizon + 1} 个交易日的信号，以免标签跨越区间。</p>
  <div className="settings-grid">
    <label>收益标签持有期
      <select value={horizon} disabled={value.asset_type === 'future'}
        aria-describedby={windowId}
        onChange={event => onChange({...value, label_horizon_days: event.target.value === '5' ? 5 : 1})}>
        <option value={1}>1 个交易日</option>
        {value.asset_type === 'stock' && <option value={5}>5 个交易日</option>}
      </select>
    </label>
    <label>{value.asset_type === 'future' ? '期货池' : '股票池'}<select value={value.market} onChange={e=>onChange({...value,market:e.target.value})}>{value.asset_type === 'future' ? <option value="main_dev">普通合约主力开发池</option> : <><option value="test250">测试250</option><option value="csi300">沪深 300</option><option value="csi500">中证 500</option><option value="all">全部 A 股</option></>}</select></label>{value.asset_type === 'stock' && <label>标的数量上限（留空为全部）<input type="number" min="1" max="3000" placeholder="全部" value={value.instrument_limit ?? ''} onChange={e=>onChange({...value,instrument_limit:e.target.value ? Number(e.target.value) : null})}/></label>}{numberFields.filter(([key])=>(value.model==='LightGBM'||value.model==='XGBoost')&&(value.model==='LightGBM'||key!=='num_leaves')).map(([key,label,min,max,step])=><label key={key}>{label}<input type="number" min={min} max={max} step={step} value={(value[key] ?? '') as string | number} onChange={e=>onChange({...value,[key]:Number(e.target.value)})}/></label>)}{value.model==='LinearModel' && <><label>线性回归方法<select value={value.linear_estimator} onChange={e=>onChange({...value,linear_estimator:e.target.value,linear_alpha:0})}><option value="ols">普通最小二乘</option><option value="nnls">非负最小二乘</option><option value="ridge">岭回归</option><option value="lasso">Lasso</option></select></label>{['ridge','lasso'].includes(value.linear_estimator) && <label>正则强度<input type="number" min="0" step="0.01" value={value.linear_alpha} onChange={e=>onChange({...value,linear_alpha:Number(e.target.value)})}/></label>}<label>拟合截距<select value={String(value.linear_fit_intercept)} onChange={e=>onChange({...value,linear_fit_intercept:e.target.value==='true'})}><option value="false">否</option><option value="true">是</option></select></label></>}{value.model==='MLP' && <><label>优化器<select value={value.mlp_optimizer} onChange={e=>onChange({...value,mlp_optimizer:e.target.value})}><option value="gd">梯度下降</option><option value="adam">Adam</option></select></label>{([['mlp_learning_rate','学习率',0.000001,1,0.0001],['mlp_max_steps','训练步数',1,100000,1],['mlp_batch_size','批次大小',2,100000,1],['mlp_hidden_size','隐藏层节点数',1,4096,1],['mlp_early_stop_rounds','提前停止次数',1,10000,1],['mlp_eval_steps','验证间隔步数',1,10000,1],['mlp_weight_decay','权重衰减',0,100,0.001]] as [keyof PreparationSettings,string,number,number,number][]).map(([key,label,min,max,step])=><label key={key}>{label}<input type="number" min={min} max={max} step={step} value={value[key] as number} onChange={e=>onChange({...value,[key]:Number(e.target.value)})}/></label>)}</>}{dateFields.map(([key,label])=><label key={key}>{label}<input type="date" value={(value[key] ?? '') as string | number} onChange={e=>onChange({...value,[key]:e.target.value})}/></label>)}</div></div></details></>;
}
type PreparedFactor = {name:string;category:string;required_fields:string[];status:string;detail:string};
type Output = {model_status?:string;model_detail?:string;data_status?:string;data_detail?:string;factors?:PreparedFactor[];requirements?:{name:string;kind:string;status:string;detail:string}[];settings?:PreparationSettings};
export function pendingPreparation(hypothesis:unknown, settings:PreparationSettings): Output {
 const fallback=['KMID','KLEN','KMID2','KUP','KUP2','KLOW','KLOW2','KSFT','KSFT2','OPEN0','HIGH0','LOW0', ...['ROC','MA'].flatMap(op=>[5,10,20,60].map(n=>`${op}${n}`))];
 const base=settings.baseline_factors?.map(f=>f.name) ?? fallback;
 const factors = ((hypothesis as {factor_specifications?:{factor_name:string;required_fields:string[]}[]})?.factor_specifications ?? []);
 return {settings, model_status:'PENDING',model_detail:'正在检查模型库。',data_status:'PENDING',data_detail:'正在下载或检查数据；首次下载可能需要较长时间。',factors:[...base.map(name=>({name,category:'对照因子',required_fields:[],status:'PENDING',detail:'等待数据检查'})),...factors.map(f=>({name:f.factor_name,category:'新因子',required_fields:f.required_fields || [],status:'PENDING',detail:'等待数据检查'}))]};
}
export function PreparationCards({value, showHeading = true}:{value:unknown; showHeading?:boolean}) {
 const data=value as Output;
 const label=(status:string|undefined,ready:string) => status==='READY'?ready:status==='PENDING'?'准备中':'未就绪';
 const style=(status:string|undefined)=>status==='READY'?'success':status==='PENDING'?'running':'failed';
 const factors = data.factors ?? [];
 const newFactors = factors.filter(factor => factor.category === '新因子');
 const baseFactors = factors.filter(factor => factor.category !== '新因子');
 const factorCard = (factor:PreparedFactor,index:number) => <article className={'prep-card factor-readiness '+(factor.category==='新因子'?'new-factor':'')} key={`${factor.category}-${factor.name}-${index}`}><div className="prep-row"><div><small className={factor.category==='新因子'?'new-factor-badge':''}>{factor.category}</small><h3>{factor.name}</h3></div><span className={'status '+style(factor.status)}>{label(factor.status,'数据已抽样检查')}</span></div><p>{factor.required_fields.join('、') || (factor.status === 'PENDING' ? '正在检查所需字段' : '所需数据未明确')} · {factor.detail}</p></article>;
 return <div className="prep-results">
  {showHeading && <div className="factor-heading"><div><h2>实验准备</h2><p>模型和各因子的原始数据准备情况</p></div></div>}
  <div className="experiment-groups" aria-label="实验分组方案">
   <article className="group-card experiment-group"><span className="group-badge">实验组</span><h3>添加新因子</h3><p>所选对照因子 + 本次研究的新因子</p><span className="group-note">{newFactors.length} 个新因子 · 待实验</span></article>
   <article className="group-card control-group"><span className="group-badge">对照组</span><h3>不添加新因子</h3><p>仅使用所选对照因子</p><span className="group-note">基准方案 · 待实验</span></article>
  </div>
  
  <article className="prep-card"><div className="prep-row"><div><small>数据源</small><h3>{data.settings?.asset_type === 'future' ? '期货普通合约' : 'Qlib A 股日频'} · {({main_dev:'主力开发池',test250:'测试250',csi300:'沪深 300',csi500:'中证 500',all:'全部 A 股'} as Record<string,string>)[data.settings?.market ?? 'test250']}</h3></div><span className={'status '+style(data.data_status)}>{label(data.data_status,'已抽样检查')}</span></div>
   {data.settings && <p><strong>收益标签</strong> · {returnWindow(data.settings.label_horizon_days)}</p>}
   <p>{data.data_detail}</p>{data.requirements?.map((item,index)=><p key={`${item.name}-${index}`}>{item.name}：{item.status === 'READY' ? '已检查' : '未就绪'} · {item.detail}</p>)}</article>
  <div className="factor-heading"><h2>新因子数据准备</h2><span>{newFactors.length} 个因子</span></div>
  {newFactors.length ? newFactors.map(factorCard) : <div className="factor-empty">暂无新因子</div>}
  <div className="factor-heading"><h2>对照因子数据准备</h2><span>{baseFactors.length} 个因子</span></div>
  {baseFactors.map(factorCard)}
 </div>;
}
