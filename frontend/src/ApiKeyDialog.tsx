import {useEffect, useState} from 'react';
import {Button, Input, Modal} from 'antd';
import {KeyOutlined} from '@ant-design/icons';
import {defaultModelConfig, providers, type ModelAccess, type ModelConfig, type Provider} from './modelAccess';

type Props = {
  open: boolean;
  value: ModelAccess;
  onSave: (config: ModelConfig) => void;
  onClear: () => void;
  onClose: () => void;
};

const selectStyle = {width: '100%', minHeight: 32, padding: '4px 8px', borderRadius: 6,
  border: '1px solid var(--aq-line, #d9d9d9)', background: 'var(--aq-surface, #fff)', color: 'inherit'};

export function ApiKeyDialog({open, value, onSave, onClear, onClose}: Props) {
  const [draft, setDraft] = useState(() => defaultModelConfig());
  const saved = typeof value === 'string' ? defaultModelConfig('deepseek', value) : value;
  const options = providers[draft.provider];
  useEffect(() => {
    if (open) setDraft(typeof value === 'string' ? defaultModelConfig('deepseek', value) : value);
  }, [open, value]);

  function save() {
    if (!draft.api_key.trim()) return;
    onSave({...draft, api_key: draft.api_key.trim()});
    onClose();
  }

  function clear() {
    onClear();
    setDraft(defaultModelConfig());
  }

  return <Modal open={open} centered width={450} destroyOnHidden onCancel={onClose}
    title={<span className="key-dialog-title"><KeyOutlined /> API Key 设置</span>}
    footer={<>
      <Button disabled={!saved.api_key} onClick={clear}>清除已缓存 Key</Button>
      <Button type="primary" disabled={!draft.api_key.trim()} onClick={save}>保存到当前标签页</Button>
    </>}>
    <p className="key-dialog-help">配置保存在当前标签页，刷新后仍可使用。后续请求将使用选定的提供商、模型和推理强度。</p>
    <div style={{display: 'grid', gap: 12}}>
      <label className="key-dialog-label">提供商
        <select style={selectStyle} value={draft.provider} onChange={event => {
          const next = event.target.value as Provider;
          setDraft(next === saved.provider ? saved : defaultModelConfig(next));
        }}>
          {Object.entries(providers).map(([id, {label}]) => <option key={id} value={id}>{label}</option>)}
        </select>
      </label>
      <div style={{display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 12}}>
        <label className="key-dialog-label">模型
          <select style={selectStyle} value={draft.model}
            onChange={event => setDraft({...draft, model: event.target.value})}>
            {options.models.map(model => <option key={model}>{model}</option>)}
          </select>
        </label>
        <label className="key-dialog-label">推理强度
          <select style={selectStyle} value={draft.reasoning_effort}
            onChange={event => setDraft({...draft, reasoning_effort: event.target.value})}>
            {options.efforts.map(effort => <option key={effort}>{effort}</option>)}
          </select>
        </label>
      </div>
      <div>
        <label className="key-dialog-label" htmlFor="api-key-dialog-input">API Key</label>
        <Input id="api-key-dialog-input" autoFocus type="password" autoComplete="off" value={draft.api_key}
          placeholder={`输入 ${options.label} API Key`} onPressEnter={save}
          onChange={event => setDraft({...draft, api_key: event.target.value})} />
      </div>
    </div>
  </Modal>;
}
