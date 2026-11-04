import {useEffect,useMemo,useState} from 'react';
import {api,type LibraryFactor,type PreparationSettings} from './api';

export function BaselinePicker({value,onChange,disabled}:{value:PreparationSettings;onChange:(v:PreparationSettings)=>void;disabled:boolean}) {
 const [items,setItems]=useState<LibraryFactor[]>([]),[error,setError]=useState(''),[query,setQuery]=useState('');
 useEffect(()=>{let active=true;setError('');api.factors(value.asset_type).then(x=>{if(active)setItems(x)}).catch(e=>{if(active)setError(e.message)});return()=>{active=false}},[value.asset_type]);
 const selected=value.baseline_factor_ids ?? (disabled ? items.filter(x=>x.category==='base').map(x=>x.id) : []);
 const retained=(value.baseline_factors ?? []).filter(f=>selected.includes(f.id) && !items.some(item=>item.id===f.id));
 const shown=disabled && value.baseline_factors ? value.baseline_factors : [...items,...retained];
 const term=query.trim().toLocaleLowerCase();
 const filtered=useMemo(()=>shown.filter(f=>[f.name,f.expression,f.description,f.source,...f.required_fields].some(x=>x.toLocaleLowerCase().includes(term))),[shown,term]);
 return <section className="baseline-picker"><div className="factor-heading"><div><h2>对照组因子</h2><p>{disabled?'以下为本轮使用的对照因子。':'初始不选择因子。请至少选择一个，实验组会在此基础上加入本轮新因子。'}</p></div><span>{selected.length} 个已选</span></div>
  {error&&<p className="error">因子库读取失败：{error}</p>}
  <div className="baseline-tools"><label className="factor-search"><span className="sr-only">搜索对照组因子</span><input type="search" placeholder="搜索名称、表达式或字段" value={query} onChange={e=>setQuery(e.target.value)}/></label>{!disabled&&<div className="baseline-actions"><button type="button" onClick={()=>onChange({...value,baseline_factor_ids:Array.from(new Set([...selected,...filtered.map(f=>f.id)]))})} disabled={!filtered.length}>全选可见</button><button type="button" onClick={()=>onChange({...value,baseline_factor_ids:[]})} disabled={!selected.length}>清空选择</button></div>}</div>
  <div className="baseline-list">{filtered.map(f=><label className={`baseline-item${selected.includes(f.id)?' is-selected':''}`} key={f.id}><input type="checkbox" disabled={disabled} checked={selected.includes(f.id)} onChange={e=>onChange({...value,baseline_factor_ids:e.target.checked?[...selected,f.id]:selected.filter(id=>id!==f.id)})}/><span><strong>{f.name}</strong><small>{f.category==='base'?'基础因子':f.category==='research'?'研究因子':'手动因子'} · {f.expression}</small></span></label>)}</div>{!filtered.length&&!error&&<p className="filter-empty">没有找到符合条件的因子。</p>}
 </section>;
}
