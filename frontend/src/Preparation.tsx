import {useId, useMemo, useState} from 'react';
import type {PreparationSettings} from './api';

export const defaultSettings: PreparationSettings = {asset_type:'stock',model:'LightGBM',market:'test250',instrument_limit:null,max_depth:8,num_leaves:210,learning_rate:0.2,num_boost_round:1000,early_stopping_rounds:50,linear_estimator:'ols',linear_alpha:0,linear_fit_intercept:false,mlp_learning_rate:0.001,mlp_max_steps:300,mlp_batch_size:2000,mlp_hidden_size:256,mlp_early_stop_rounds:50,mlp_eval_steps:20,mlp_optimizer:'gd',mlp_weight_decay:0,train_start:'2017-09-25',train_end:'2018-06-29',valid_start:'2018-07-02',valid_end:'2018-09-28',test_start:'2018-10-08',test_end:'2019-04-26'};
export const futureDefaultSettings: PreparationSettings = {...defaultSettings, asset_type:'future',market:'main_dev',train_start:'2008-01-01',train_end:'2014-12-31',valid_start:'2015-01-01',valid_end:'2016-12-31',test_start:'2017-01-01',test_end:'2020-08-01'};

function returnWindow(days: 1 | 5 = 1) {
  return `从信号日后的第 1 个交易日收盘到第 ${days + 1} 个交易日收盘，计算 ${days} 个交易日的收益。`;
}

type FactorGuide = {title: string; desc: string; expr?: string};

const ALPHA158_GUIDE: Record<string, FactorGuide> = {
  KMID: {title: 'K线实体涨跌幅', desc: '收盘相对开盘涨跌幅，反映日内多空强弱', expr: '($close-$open)/$open'},
  KLEN: {title: '日内高低振幅', desc: '最高与最低价差占开盘价比例，衡量日内波动', expr: '($high-$low)/$open'},
  KMID2: {title: '实体占振幅比', desc: 'K线实体占全天振幅比例，衡量日内趋势纯粹度', expr: '($close-$open)/($high-$low+1e-12)'},
  KUP: {title: '上影线幅度', desc: '上影线占开盘价比例，反映日内上方抛压', expr: '($high-Greater($open, $close))/$open'},
  KUP2: {title: '上影线占振幅比', desc: '上影线占全天振幅比例，衡量冲高回落程度', expr: '($high-Greater($open, $close))/($high-$low+1e-12)'},
  KLOW: {title: '下影线幅度', desc: '下影线占开盘价比例，反映日内下方承接支撑', expr: '(Less($open, $close)-$low)/$open'},
  KLOW2: {title: '下影线占振幅比', desc: '下影线占全天振幅比例，衡量探底回升强度', expr: '(Less($open, $close)-$low)/($high-$low+1e-12)'},
  KSFT: {title: '收盘重心偏移', desc: '收盘价相对日内高低点中枢的偏移幅度', expr: '(2*$close-$high-$low)/$open'},
  KSFT2: {title: '收盘日内位置', desc: '收盘在全天高低区间中的相对强弱位置', expr: '(2*$close-$high-$low)/($high-$low+1e-12)'},
  OPEN0: {title: '开盘/收盘比', desc: '当日开盘价与收盘价之比', expr: '$open/$close'},
  HIGH0: {title: '最高/收盘比', desc: '当日最高价与收盘价之比', expr: '$high/$close'},
  LOW0: {title: '最低/收盘比', desc: '当日最低价与收盘价之比', expr: '$low/$close'},
  ...Object.fromEntries([5, 10, 20, 60].flatMap(n => [
    [`ROC${n}`, {title: `${n}日价格变动率`, desc: `${n}日前收盘价与当前收盘价之比，刻画${n}日动量/反转`, expr: `Ref($close, ${n})/$close`}],
    [`MA${n}`, {title: `${n}日均线偏离比`, desc: `过去${n}日均价与当前收盘价之比，衡量均线乖离`, expr: `Mean($close, ${n})/$close`}],
  ])),
};

function inferFactorGuide(name: string): FactorGuide | undefined {
  const upper = name.trim().toUpperCase();
  if (ALPHA158_GUIDE[upper]) return ALPHA158_GUIDE[upper];
  if (upper.includes('TURNOVER')) return {title: '换手率特征', desc: '衡量股票日均或近期换手活跃度与筹码交换强度'};
  if (upper.includes('PB') || upper.includes('BM')) return {title: '市净率估值特征', desc: '衡量股价相对于每股净资产的估值高低'};
  if (upper.includes('PE') || upper.includes('EP')) return {title: '市盈率估值特征', desc: '衡量股价相对于盈利水平的估值高低'};
  if (upper.includes('DV') || upper.includes('DIV')) return {title: '股息率特征', desc: '衡量现金分红回报率水平'};
  if (upper.includes('VWAP')) return {title: '量价均价偏离', desc: '收盘价相对日内成交均价（VWAP）的强弱偏离'};
  if (upper.includes('MV') || upper.includes('SIZE')) return {title: '市值规模特征', desc: '刻画公司总市值或流通市值规模效应'};
  const match = upper.match(/^([A-Z_]+?)_?(\d+)$/);
  if (!match) return undefined;
  const [, prefix, days] = match;
  if (['RET', 'MOM', 'MOMENTUM', 'RETURN'].includes(prefix)) {
    return {title: `${days}日价格动量`, desc: `过去 ${days} 个交易日累计涨跌幅，衡量短期趋势强弱`};
  }
  if (['ROC'].includes(prefix)) {
    return {title: `${days}日价格变动率`, desc: `${days} 日前收盘价相对当前价格比率`};
  }
  if (['MA', 'SMA', 'EMA'].includes(prefix)) {
    return {title: `${days}日均线偏离`, desc: `过去 ${days} 个交易日移动均线相对价格偏离度`};
  }
  if (['STD', 'VOLATILITY'].includes(prefix)) {
    return {title: `${days}日收益波动率`, desc: `过去 ${days} 个交易日价格或收益率标准差`};
  }
  if (['VOL', 'VMA', 'VOLUME_RATIO'].includes(prefix)) {
    return {title: `${days}日量能比率`, desc: `成交量相对过去 ${days} 个交易日均量的变化水平`};
  }
  return undefined;
}

function compactCoverage(detail: string, status: string): string {
  const ratio = detail.match(/(\d+(?:\.\d+)?%)/);
  if (status === 'READY' && ratio) return `有效 ${ratio[1]}`;
  if (status === 'READY') return '已就绪';
  if (status === 'PENDING') return '检查中';
  return '未就绪';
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
type HypothesisSpec = {
  factor_specifications?: {factor_id?: string; factor_name: string; description?: string; qlib_expression?: string}[];
  formulas?: {factor_id?: string | null; expression: string}[];
};
type Output = {model_status?:string;model_detail?:string;data_status?:string;data_detail?:string;factors?:PreparedFactor[];requirements?:{name:string;kind:string;status:string;detail:string}[];settings?:PreparationSettings};

export function pendingPreparation(hypothesis:unknown, settings:PreparationSettings): Output {
 const fallback=['KMID','KLEN','KMID2','KUP','KUP2','KLOW','KLOW2','KSFT','KSFT2','OPEN0','HIGH0','LOW0', ...['ROC','MA'].flatMap(op=>[5,10,20,60].map(n=>`${op}${n}`))];
 const base=settings.baseline_factors?.map(f=>f.name) ?? fallback;
 const factors = ((hypothesis as {factor_specifications?:{factor_name:string;required_fields:string[]}[]})?.factor_specifications ?? []);
 return {settings, model_status:'PENDING',model_detail:'正在检查模型库。',data_status:'PENDING',data_detail:'正在下载或检查数据；首次下载可能需要较长时间。',factors:[...base.map(name=>({name,category:'对照因子',required_fields:[],status:'PENDING',detail:'等待数据检查'})),...factors.map(f=>({name:f.factor_name,category:'新因子',required_fields:f.required_fields || [],status:'PENDING',detail:'等待数据检查'}))]};
}

export function PreparationCards({value, showHeading = true, hypothesis}:{value:unknown; showHeading?:boolean; hypothesis?:unknown}) {
 const data = value as Output;
 const [showAllBase, setShowAllBase] = useState(false);
 const [baseQuery, setBaseQuery] = useState('');
 const label = (status:string|undefined, ready:string) => status==='READY'?ready:status==='PENDING'?'准备中':'未就绪';
 const style = (status:string|undefined) => status==='READY'?'success':status==='PENDING'?'running':'failed';
 const factors = data.factors ?? [];
 const newFactors = factors.filter(factor => factor.category === '新因子');
 const baseFactors = factors.filter(factor => factor.category !== '新因子');

 const baselineMeta = useMemo(() => {
   const map = new Map<string, {desc?: string; expr?: string}>();
   for (const item of data.settings?.baseline_factors ?? []) {
     const cleanDesc = item.description && item.description !== 'Alpha158 基础因子' ? item.description : undefined;
     map.set(item.name.toUpperCase(), {desc: cleanDesc, expr: item.expression});
   }
   return map;
 }, [data.settings?.baseline_factors]);

 const hypothesisMeta = useMemo(() => {
   const specData = hypothesis as HypothesisSpec | undefined;
   const specs = specData?.factor_specifications ?? [];
   const formulas = specData?.formulas ?? [];
   const map = new Map<string, {desc?: string; expr?: string}>();
   for (const spec of specs) {
     const matchedFormula = formulas.find(f => f.factor_id && f.factor_id === spec.factor_id)
       ?? (specs.length === 1 && formulas.length === 1 ? formulas[0] : undefined);
     const expr = spec.qlib_expression || (matchedFormula?.expression?.startsWith('Qlib: ') ? matchedFormula.expression.slice(6) : matchedFormula?.expression);
     const info = {desc: spec.description, expr};
     if (spec.factor_name) map.set(spec.factor_name.toUpperCase(), info);
     if (spec.factor_id) map.set(spec.factor_id.toUpperCase(), info);
   }
   if (specs.length === 1) map.set('__SINGLE__', map.get(specs[0].factor_name.toUpperCase()) ?? {desc: specs[0].description});
   return map;
 }, [hypothesis]);

 function resolveFactorInfo(factor: PreparedFactor, isNew: boolean) {
   const key = factor.name.toUpperCase();
   const builtin = inferFactorGuide(factor.name);
   const baseInfo = baselineMeta.get(key);
   const hypInfo = hypothesisMeta.get(key) ?? (isNew && newFactors.length === 1 ? hypothesisMeta.get('__SINGLE__') : undefined);
   const title = builtin?.title;
   const desc = hypInfo?.desc || baseInfo?.desc || builtin?.desc || (isNew ? '本轮待检验候选特征因子' : '基准对照量价特征');
   const expr = hypInfo?.expr || baseInfo?.expr || builtin?.expr;
   return {title, desc, expr};
 }

 const sortedBase = useMemo(() => {
   const term = baseQuery.trim().toLowerCase();
   const enriched = baseFactors.map(factor => ({factor, info: resolveFactorInfo(factor, false)}));
   const filtered = !term ? enriched : enriched.filter(({factor, info}) =>
     [factor.name, info.title ?? '', info.desc, info.expr ?? '', ...factor.required_fields].some(text => text.toLowerCase().includes(term))
   );
   return filtered.sort((a, b) => (a.factor.status === 'READY' ? 1 : 0) - (b.factor.status === 'READY' ? 1 : 0));
 }, [baseFactors, baseQuery, baselineMeta, hypothesisMeta]);

 const defaultPreviewCount = 6;
 const hasMoreBase = sortedBase.length > defaultPreviewCount && !baseQuery.trim();
 const visibleBase = showAllBase || baseQuery.trim() ? sortedBase : sortedBase.slice(0, defaultPreviewCount);
 const readyBaseCount = baseFactors.filter(f => f.status === 'READY').length;
 const marketTitle = ({main_dev:'主力开发池',test250:'测试250',csi300:'沪深 300',csi500:'中证 500',all:'全部 A 股'} as Record<string,string>)[data.settings?.market ?? 'test250'] ?? data.settings?.market ?? '测试250';
 const failedReqs = (data.requirements ?? []).filter(item => item.status !== 'READY');

 return <div className="prep-results">
  {showHeading && <div className="factor-heading"><div><h2>实验准备</h2><p>模型、样本区间与各因子的含义及数据就绪情况</p></div></div>}

  <div className="experiment-groups prep-groups-compact" aria-label="实验分组方案">
   <article className="group-card experiment-group">
    <div className="prep-group-top"><span className="group-badge">实验组</span><span className="group-note">{baseFactors.length} 对照 + {newFactors.length} 新因子</span></div>
    <h3>添加新因子</h3>
    <p>在对照基准池之上加入本轮新因子{newFactors.length > 0 ? `（${newFactors.map(f => f.name).join('、')}）` : ''}</p>
   </article>
   <article className="group-card control-group">
    <div className="prep-group-top"><span className="group-badge">对照组</span><span className="group-note">仅 {baseFactors.length} 个基准因子</span></div>
    <h3>不添加新因子</h3>
    <p>仅使用所选对照因子训练同一模型作为比较基准</p>
   </article>
  </div>

  <article className="prep-card prep-env-card">
   <div className="prep-row">
    <div className="prep-env-title">
     <small>数据源与训练设置</small>
     <h3>{data.settings?.asset_type === 'future' ? '期货普通合约' : (data.data_detail?.includes('Tushare') ? 'Tushare A 股真实日频' : 'Qlib A 股日频')} · {marketTitle}{data.settings?.model ? ` · ${data.settings.model}` : ''}</h3>
    </div>
    <span className={'status '+style(data.data_status)}>{label(data.data_status,'已抽样检查')}</span>
   </div>
   {data.settings && <p className="prep-return-line"><strong>收益标签</strong> · {returnWindow(data.settings.label_horizon_days)}</p>}
   {data.settings?.train_start && <div className="prep-split-strip" aria-label="样本时间切分">
    <div><span>训练集</span><strong>{data.settings.train_start} ~ {data.settings.train_end}</strong></div>
    <div><span>验证集</span><strong>{data.settings.valid_start} ~ {data.settings.valid_end}</strong></div>
    <div><span>测试集</span><strong>{data.settings.test_start} ~ {data.settings.test_end}</strong></div>
   </div>}
   {!!data.requirements?.length && <div className="prep-req-pills">
    {data.requirements.map((item, index) => <span key={`${item.name}-${index}`} className={`prep-req-pill is-${style(item.status)}`} title={item.detail}>
     {item.status === 'READY' ? '✓' : '!' } {item.name} · {item.status === 'READY' ? '已检查' : '未就绪'}
    </span>)}
   </div>}
   {failedReqs.map((item, index) => <p key={`err-${index}`} className="prep-req-error">{item.name}：{item.detail}</p>)}
   {data.data_detail && <details className="prep-env-footnote"><summary>查看数据抽样说明</summary><p>{data.data_detail}</p></details>}
  </article>

  <section className="prep-section">
   <div className="prep-section-head">
    <div><h2>本轮新因子</h2><small>本次假设新增检验的核心特征</small></div>
    <span className="prep-count-pill">{newFactors.length} 个新因子</span>
   </div>
   {newFactors.length ? <div className="prep-new-list">
    {newFactors.map((factor, index) => {
      const info = resolveFactorInfo(factor, true);
      return <article className="prep-card factor-readiness new-factor prep-new-card" key={`new-${factor.name}-${index}`}>
       <div className="prep-row">
        <div className="prep-factor-title-row">
         <span className="new-factor-badge">新因子</span>
         <h3>{factor.name}</h3>
         {info.title && <span className="prep-factor-cn">{info.title}</span>}
        </div>
        <span className={'status '+style(factor.status)} title={factor.detail}>{compactCoverage(factor.detail, factor.status)}</span>
       </div>
       <p className="prep-factor-desc">{info.desc}</p>
       <div className="prep-factor-meta">
        {info.expr && <code className="prep-factor-expr">{info.expr}</code>}
        <span>字段：{factor.required_fields.join('、') || (factor.status === 'PENDING' ? '正在检查' : '未声明')}</span>
        <span>{factor.detail}</span>
       </div>
      </article>;
    })}
   </div> : <div className="factor-empty">暂无新因子</div>}
  </section>

  <section className="prep-section">
   <div className="prep-section-head">
    <div>
     <h2>对照因子基准池</h2>
     <small>用于构建基准模型的对照特征，点击展开可查看全部因子的中文含义与公式</small>
    </div>
    <div className="prep-base-controls">
     {baseFactors.length > 6 && <input
       type="search"
       className="prep-base-search"
       aria-label="筛选对照因子"
       placeholder="搜因子名 / 含义 / 公式…"
       value={baseQuery}
       onChange={e => setBaseQuery(e.target.value)}
     />}
     <span className="prep-count-pill">已就绪 {readyBaseCount}/{baseFactors.length}</span>
    </div>
   </div>
   {visibleBase.length ? <div className="prep-base-grid">
    {visibleBase.map(({factor, info}, index) => (
     <article className="prep-base-tile" key={`base-${factor.name}-${index}`} data-status={style(factor.status)} title={factor.detail}>
      <div className="prep-base-tile-top">
       <div className="prep-base-name">
        <strong>{factor.name}</strong>
        {info.title && <span>{info.title}</span>}
       </div>
       <em className={`prep-mini-status is-${style(factor.status)}`}>{compactCoverage(factor.detail, factor.status)}</em>
      </div>
      <p className="prep-base-desc">{info.desc}</p>
      <div className="prep-base-foot">
       {info.expr ? <code>{info.expr}</code> : <span>字段：{factor.required_fields.join('、') || '基础行情'}</span>}
      </div>
     </article>
    ))}
   </div> : <div className="factor-empty">未找到匹配的对照因子</div>}
   {hasMoreBase && <button type="button" className="prep-toggle-more" onClick={() => setShowAllBase(v => !v)}>
    {showAllBase ? '收起对照因子列表 ▴' : `展开查看全部 ${sortedBase.length} 个对照因子（剩余 ${sortedBase.length - defaultPreviewCount} 个） ▾`}
   </button>}
  </section>
 </div>;
}
