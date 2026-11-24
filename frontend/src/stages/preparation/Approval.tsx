import {ParameterApproval} from '../ParameterApproval';
import {ApprovalFrame, type ApprovalProps} from '../ApprovalFrame';
import {useState} from 'react';
import {Button} from 'antd';
import type {PreparationSettings} from '../../api';
import {BaselinePicker} from '../../BaselinePicker';
import {PreparationSettingsForm} from '../../Preparation';

export default function Approval(props: ApprovalProps) {
  const {proposal, busy} = props;
  const preparation = (proposal.preflight.stage_input as {settings?: PreparationSettings} | undefined)?.settings;
  const [settings, setSettings] = useState(preparation);
  if (!preparation || !settings) return <ParameterApproval {...props} />;
  return <ApprovalFrame {...props} reset={() => setSettings(preparation)} editLabel="编辑实验设置"
    summary={openEditor => <div className="prep-settings-summary">
        <div><span>模型</span><strong>{preparation.model}</strong></div>
        <div><span>标的池</span><strong>{preparation.market}</strong></div>
        <div><span>对照因子</span><strong>{preparation.baseline_factor_ids?.length ?? 0} 个已选</strong>
          <Button className="v2-baseline-choose" size="small" disabled={busy} onClick={() => openEditor('baseline')}>选择对照因子</Button></div>
        <div><span>训练区间</span><strong>{preparation.train_start} 至 {preparation.train_end}</strong></div>
        <div><span>验证区间</span><strong>{preparation.valid_start} 至 {preparation.valid_end}</strong></div>
        <div><span>测试区间</span><strong>{preparation.test_start} 至 {preparation.test_end}</strong></div>
      </div>}
    fields={section => section === 'baseline' ? <BaselinePicker value={settings} onChange={setSettings} disabled={busy} /> :
      <fieldset disabled={busy}><PreparationSettingsForm value={settings} onChange={setSettings} /></fieldset>}
    save={() => {
      if (!settings.baseline_factor_ids?.length) throw new Error('请为对照组选择至少一个因子。');
      const {baseline_factors, ...selected} = settings;
      return {settings: selected};
    }} />;
}
