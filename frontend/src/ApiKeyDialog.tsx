import {useEffect, useState} from 'react';
import {Button, Input, Modal} from 'antd';
import {KeyOutlined} from '@ant-design/icons';

type Props = {
  open: boolean;
  value: string;
  onSave: (key: string) => void;
  onClear: () => void;
  onClose: () => void;
};

export function ApiKeyDialog({open, value, onSave, onClear, onClose}: Props) {
  const [draft, setDraft] = useState('');
  useEffect(() => { if (open) setDraft(value); }, [open, value]);

  function save() {
    if (!draft.trim()) return;
    onSave(draft.trim());
    onClose();
  }

  return <Modal open={open} centered width={450} destroyOnHidden onCancel={onClose}
    title={<span className="key-dialog-title"><KeyOutlined /> DeepSeek API Key</span>}
    footer={<div className="key-dialog-actions">
      <Button disabled={!value} onClick={() => { onClear(); setDraft(''); }}>清除已缓存 Key</Button>
      <Button type="primary" disabled={!draft.trim()} onClick={save}>保存到当前标签页</Button>
    </div>}>
    <p className="key-dialog-help">密钥保存在当前标签页，刷新后仍可使用。关闭标签页或手动清除后，需要重新配置。</p>
    <label className="key-dialog-label" htmlFor="api-key-dialog-input">API Key</label>
    <Input id="api-key-dialog-input" autoFocus type="password" autoComplete="off" value={draft}
      placeholder="输入 DeepSeek API Key" onPressEnter={save} onChange={event => setDraft(event.target.value)} />
  </Modal>;
}
