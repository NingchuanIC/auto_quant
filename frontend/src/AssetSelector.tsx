import {StockOutlined, SwapOutlined} from '@ant-design/icons';
import {Radio} from 'antd';
import type {AssetType} from './api';

type Props = {
  value: AssetType;
  onChange: (value: AssetType) => void;
  variant?: 'research' | 'features';
};

const markets = [
  {value: 'stock', name: '股票', description: '股票字段与股票池', Icon: StockOutlined},
  {value: 'future', name: '期货', description: '期货字段与主力开发池', Icon: SwapOutlined},
] as const;

export function AssetSelector({value, onChange, variant = 'research'}: Props) {
  const compact = variant === 'features';
  const label = compact ? '数据类型' : '研究类型';
  return <fieldset className={compact ? 'market-field market-compact' : 'market-field'}>
    <legend>{label}</legend>
    <Radio.Group name={`asset-type-${variant}`} aria-label={label} value={value}
      buttonStyle="solid" onChange={event => onChange(event.target.value)}>
      {markets.map(({value: market, name, description, Icon}) => compact
        ? <Radio.Button key={market} value={market}><Icon aria-hidden="true" /> {name}字段</Radio.Button>
        : <Radio key={market} value={market} className="market-choice">
            <span className="market-copy"><Icon aria-hidden="true" />
              <span><strong>{name}因子研究</strong><small>{description}</small></span>
            </span>
          </Radio>)}
    </Radio.Group>
  </fieldset>;
}
