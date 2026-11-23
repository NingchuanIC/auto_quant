import { useEffect, useState } from 'react';
import { api, type AssetType, type Feature } from './api';
import { AssetSelector } from './AssetSelector';
import {ArrowLeftOutlined} from '@ant-design/icons';

export function AvailableFeatures() {
  const [assetType, setAssetType] = useState<AssetType>('stock');
  const [features, setFeatures] = useState<Feature[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');

  useEffect(() => {
    let active = true;
    setLoading(true); setError('');
    (async () => {
      if (assetType === 'future') {
        const response = await fetch('/api/health');
        const health = await response.json();
        if (!response.ok || !health.asset_types?.includes('future')) throw new Error('后端尚未加载期货适配，请在研究结束后重启后端。');
      }
      return api.features(assetType);
    })().then(data => { if (active) setFeatures(data); })
      .catch((err: unknown) => { if (active) setError(err instanceof Error ? err.message : '无法获取可用 Feature，请检查后端服务。'); })
      .finally(() => { if (active) setLoading(false); });
    return () => { active = false; };
  }, [assetType]);

  return <main className="features-page"><div className="home-content">
    <a className="features-back" href="#"><ArrowLeftOutlined aria-hidden="true" /> 返回工作台</a>
    <div className="features-page-heading"><div><h1>可用字段</h1><p className="subtitle">可用于构建研究因子的基础数据字段。</p></div>{!loading && !error && <span>{features.length} 个字段</span>}</div>
      <AssetSelector value={assetType} onChange={setAssetType} variant="features" />
      {loading ? <p className="features-message">正在加载…</p> : error ? <p className="error" role="alert">{error}</p> : features.length === 0 ? <p className="features-message">暂无可用字段</p> :
        <div className="features-grid">{features.map(feature => <article className="feature-card" key={feature.name}>
          <div className="feature-card-heading"><h3>{feature.label}</h3><span>${feature.name}</span></div>
          <p>{feature.description}</p><div className="feature-source">来源 <strong>{feature.source}</strong></div>
        </article>)}</div>}
  </div></main>;
}
