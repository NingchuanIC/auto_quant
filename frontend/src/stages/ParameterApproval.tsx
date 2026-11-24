import {ApprovalFrame, type ApprovalProps} from './ApprovalFrame';
import {useState} from 'react';
import {Input} from 'antd';

export function ParameterApproval(props: ApprovalProps) {
  const initial = JSON.stringify(props.proposal.parameters, null, 2);
  const [text, setText] = useState(initial);
  return <ApprovalFrame {...props} reset={() => setText(initial)}
    fields={() => <label>编辑参数<Input.TextArea value={text} rows={10} onChange={e => setText(e.target.value)} /></label>}
    save={() => {
      const value = JSON.parse(text);
      if (!value || typeof value !== 'object' || Array.isArray(value)) throw new Error('参数须为 JSON 对象');
      return value;
    }} />;
}
