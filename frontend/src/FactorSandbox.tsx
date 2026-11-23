import {useEffect, useMemo, useState} from 'react';
import {api, type AssetType, type Feature, type LibraryFactor} from './api';
import {AssetSelector} from './AssetSelector';
import {Button, Input} from 'antd';
import {ArrowLeftOutlined, MinusOutlined, PlusOutlined, SearchOutlined} from '@ant-design/icons';

const categories = {base:'基础因子', research:'研究因子', manual:'手动因子'} as const;
type Category = keyof typeof categories;
export function FactorSandbox() {
 const [market,setMarket]=useState<AssetType>('stock');
 const [factors,setFactors]=useState<LibraryFactor[]>([]), [features,setFeatures]=useState<Feature[]>([]);
 const [name,setName]=useState(''), [expression,setExpression]=useState(''), [description,setDescription]=useState(''), [fields,setFields]=useState<string[]>([]);
 const [hypothesis,setHypothesis]=useState(''), [lookback,setLookback]=useState(10), [direction,setDirection]=useState('待验证');
 const [error,setError]=useState(''), [message,setMessage]=useState(''), [busy,setBusy]=useState(false),[loading,setLoading]=useState(true);
 const [version,setVersion]=useState(0), [query,setQuery]=useState(''), [category,setCategory]=useState<Category|'all'>('all'), [adding,setAdding]=useState(false);
 useEffect(()=>{let live=true;setLoading(true);setError('');setFactors([]);setFeatures([]);setFields([]);Promise.all([api.factors(market),api.features(market)]).then(([f,available])=>{if(live){setFactors(f);setFeatures(available)}}).catch(e=>{if(live)setError(e instanceof Error?e.message:'无法读取因子库')}).finally(()=>{if(live)setLoading(false)});return()=>{live=false}},[market,version]);
 const visible=useMemo(()=>{const term=query.trim().toLocaleLowerCase();return factors.filter(f=>(category==='all'||f.category===category)&&(!term||[f.name,f.expression,f.description,f.source,...f.required_fields].some(text=>text.toLocaleLowerCase().includes(term))))},[factors,query,category]);
 async function add(e:React.FormEvent){e.preventDefault();setBusy(true);setError('');setMessage('');try{await api.addFactor({asset_type:market,name,expression,required_fields:fields,description,hypothesis,lookback_window:lookback,frequency:'day',expected_direction:direction});setName('');setExpression('');setDescription('');setHypothesis('');setLookback(10);setDirection('待验证');setFields([]);setCategory('manual');setQuery('');setAdding(false);setVersion(x=>x+1);setMessage('因子已加入因子库。')}catch(e){setError(e instanceof Error?e.message:'保存失败')}finally{setBusy(false)}}
 async function remove(f:LibraryFactor){if(!window.confirm(`从因子库删除“${f.name}”？已确认的实验不受影响。`))return;setBusy(true);setError('');setMessage('');try{await api.deleteFactor(f.id);setVersion(x=>x+1);setMessage('因子已删除。')}catch(e){setError(e instanceof Error?e.message:'删除失败')}finally{setBusy(false)}}
 return <main className="features-page"><div className="home-content sandbox-page"><a className="features-back" href="#"><ArrowLeftOutlined aria-hidden="true" /> 返回工作台</a>
  <div className="features-page-heading sandbox-heading"><div><h1>因子库</h1><p className="subtitle">浏览、保存因子，为实验挑选对照组。</p></div><span className="sandbox-total">{factors.length} 个因子</span></div>
  <AssetSelector value={market} onChange={m=>{setMarket(m);setMessage('')}} variant="features" />
  <div className="library-toolbar">
    <Input type="search" aria-label="搜索因子库" placeholder="搜索因子名称、表达式、字段或来源" allowClear
      prefix={<SearchOutlined aria-hidden="true" />} value={query} onChange={e=>setQuery(e.target.value)} />
    <Button type="primary" icon={adding ? <MinusOutlined aria-hidden="true" /> : <PlusOutlined aria-hidden="true" />}
      onClick={()=>setAdding(v=>!v)} aria-expanded={adding} aria-controls="add-factor-form">{adding?'收起表单':'添加因子'}</Button>
  </div>
  <div className="library-filters" role="group" aria-label="按来源筛选因子">
    {(['all','base','research','manual'] as const).map(key=><Button size="small" key={key}
      type={category===key?'primary':'default'} aria-pressed={category===key} onClick={()=>setCategory(key)}>
      {key==='all'?'全部':categories[key]} <span>{key==='all'?factors.length:factors.filter(f=>f.category===key).length}</span>
    </Button>)}
  </div>
  {adding&&<form id="add-factor-form" className="sandbox-form" onSubmit={add}><div className="sandbox-form-heading"><div><h2>添加自己的因子</h2><p>填写因子信息后，可在实验准备阶段选择。表达式须使用当前市场已注册的字段。</p></div></div><div className="sandbox-form-grid"><label>因子名称<input required maxLength={120} value={name} onChange={e=>setName(e.target.value)} placeholder="例如：10 日价格动量"/></label><label>因子表达式<input required maxLength={1000} value={expression} onChange={e=>setExpression(e.target.value)} placeholder="$close / Ref($close, 10) - 1"/></label></div><label>因子描述<input required maxLength={2000} value={description} onChange={e=>setDescription(e.target.value)} placeholder="说明因子的含义与使用方式"/></label><div className="sandbox-form-grid"><label>研究假设<input required maxLength={2000} value={hypothesis} onChange={e=>setHypothesis(e.target.value)} placeholder="该因子希望检验什么"/></label><label>回看窗口（交易日）<input required type="number" min="0" max="1000" value={lookback} onChange={e=>setLookback(Number(e.target.value))}/></label></div><div className="sandbox-form-grid"><label>预期方向<input required maxLength={200} value={direction} onChange={e=>setDirection(e.target.value)}/></label><label>数据频率<input value="日频" disabled /></label></div><fieldset><legend>所需字段</legend><p className="sandbox-field-hint">勾选表达式中使用的全部字段。</p><div className="sandbox-fields">{features.map(f=><label key={f.name}><input type="checkbox" checked={fields.includes('$'+f.name)} onChange={e=>setFields(e.target.checked?[...fields,'$'+f.name]:fields.filter(x=>x!=='$'+f.name))}/>${f.name}</label>)}</div></fieldset><div className="sandbox-form-actions"><button type="button" onClick={()=>setAdding(false)}>取消</button><button className="primary sandbox-button" disabled={busy||!fields.length}>加入因子库</button></div></form>}
  {error&&<p className="error" role="alert">{error}</p>}{message&&<p className="sandbox-message" role="status">{message}</p>}
  <div className="sandbox-results-heading"><div><h2>因子列表</h2></div><span>{loading?'加载中…':`显示 ${visible.length} / ${factors.length} 个`}</span></div>
  {!loading&&!error&&visible.length===0&&<div className="sandbox-empty-state"><strong>没有找到匹配的因子</strong><p>{query?'试试其他关键词，或切换分类。':'这个分类还没有因子。'}</p>{(query||category!=='all')&&<button type="button" onClick={()=>{setQuery('');setCategory('all')}}>清除筛选</button>}</div>}
  <div className="sandbox-card-grid">{visible.map(f=><article className="sandbox-factor" key={f.id}><div className="sandbox-factor-head"><div><span className={`sandbox-kind sandbox-kind--${f.category}`}>{categories[f.category]}</span><h3>{f.name}</h3></div>{f.category!=='base'&&<button type="button" disabled={busy} onClick={()=>remove(f)} aria-label={`删除 ${f.name}`}>删除</button>}</div><code>{f.expression}</code><p>{f.description || '暂无描述'}</p><div className="sandbox-factor-meta"><span>字段 {f.required_fields.join('、')}</span><span>来源 {f.source}</span>{f.specification&&<><span>假设 {f.specification.hypothesis || '—'}</span><span>回看 {f.specification.lookback_window ?? '—'} 日 · 方向 {f.specification.expected_direction || '—'}</span></>}</div></article>)}</div>
 </div></main>;
}
