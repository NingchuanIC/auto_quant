import { useEffect, useState } from 'react';

export function ApiKeyDialog({open,value,onSave,onClear,onClose}:{open:boolean;value:string;onSave:(key:string)=>void;onClear:()=>void;onClose:()=>void}) {
  const [draft,setDraft]=useState('');
  useEffect(()=>{if(open)setDraft(value)},[open,value]);
  useEffect(()=>{
    if(!open)return;
    const escape=(event:KeyboardEvent)=>{if(event.key==='Escape')onClose()};
    window.addEventListener('keydown',escape);
    return()=>window.removeEventListener('keydown',escape);
  },[open,onClose]);
  if(!open)return null;
  return <div className="modal-backdrop" onMouseDown={event=>{if(event.target===event.currentTarget)onClose()}}>
    <section className="modal-panel api-key-dialog" role="dialog" aria-modal="true" aria-labelledby="api-key-dialog-title">
      <div className="modal-heading"><div><span className="eyebrow">连接设置</span><h2 id="api-key-dialog-title">DeepSeek API Key</h2></div><button type="button" className="modal-close" aria-label="关闭 API 设置" onClick={onClose}>×</button></div>
      <p>仅缓存在当前浏览器标签页中，切换页面和刷新后仍可使用。关闭标签页后会清除；也可以随时更改或手动清除。</p>
      <label htmlFor="api-key-dialog-input">API Key</label>
      <input id="api-key-dialog-input" autoFocus type="password" autoComplete="off" value={draft} onChange={event=>setDraft(event.target.value)} placeholder="输入 DeepSeek API Key" />
      <div className="modal-actions"><button type="button" className="quiet-button" onClick={()=>{onClear();setDraft('')}} disabled={!value}>清除已缓存 Key</button><button type="button" className="primary" disabled={!draft.trim()} onClick={()=>{onSave(draft.trim());onClose()}}>保存到当前标签页</button></div>
    </section>
  </div>;
}
