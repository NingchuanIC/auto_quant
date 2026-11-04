import type { AssetType } from './api';

type Props = {
  value: AssetType;
  onChange: (value: AssetType) => void;
  variant?: 'research' | 'features';
};

export function AssetSelector({ value, onChange, variant = 'research' }: Props) {
  const features = variant === 'features';
  return <fieldset className={`asset-selector asset-selector--${variant}`}>
    <legend>{features ? '数据类型' : '研究类型'}</legend>
    <div className="asset-selector-options">
      {(['stock', 'future'] as const).map(type => {
        const stock = type === 'stock';
        return <label className={`asset-option${value === type ? ' is-selected' : ''}`} key={type}>
          <input type="radio" name={`asset-type-${variant}`} value={type} checked={value === type} onChange={() => onChange(type)} />
          <span className="asset-option-icon" aria-hidden="true">
            {stock
              ? <svg viewBox="0 0 24 24" fill="none"><path d="M4 18.5h16M6 15l4-4 3 2.5 5-6"/><path d="M15 7.5h3v3"/></svg>
              : <svg viewBox="0 0 24 24" fill="none"><path d="M5 8h12m0 0-2.5-2.5M17 8l-2.5 2.5M19 16H7m0 0 2.5-2.5M7 16l2.5 2.5"/></svg>}
          </span>
          <span className="asset-option-copy"><strong>{stock ? '股票' : '期货'}{features ? ' Feature' : '因子研究'}</strong>{!features && <small>{stock ? '使用股票字段与股票池' : '使用期货字段与主力开发池'}</small>}</span>
          {!features && <span className="asset-option-check" aria-hidden="true">✓</span>}
        </label>;
      })}
    </div>
  </fieldset>;
}
