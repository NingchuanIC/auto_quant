import { useEffect, useState } from 'react';
import { api, type Feature } from './api';

export function AvailableFeatures() {
  const [features, setFeatures] = useState<Feature[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');

  useEffect(() => {
    let active = true;
    api.features().then(data => { if (active) setFeatures(data); })
      .catch(() => { if (active) setError('无法获取可用 Feature，请检查后端服务。'); })
      .finally(() => { if (active) setLoading(false); });
    return () => { active = false; };
  }, []);

  return <main className="features-page"><div className="home-content">
    <a className="features-back" href="#">← 返回主页</a>
    <div className="features-page-heading"><div><span className="eyebrow">基础数据</span><h1>可用 Feature</h1><p className="subtitle">可用于构建研究因子的基础数据字段。</p></div>{!loading && !error && <span>{features.length} 个字段</span>}</div>
      {loading ? <p className="features-message">正在加载…</p> : error ? <p className="error" role="alert">{error}</p> : features.length === 0 ? <p className="features-message">暂无可用 Feature</p> :
        <div className="features-grid">{features.map(feature => <article className="feature-card" key={feature.name}>
          <div className="feature-card-heading"><h3>{feature.label}</h3><span>${feature.name}</span></div>
          <p>{feature.description}</p><div className="feature-source">来源 <strong>{feature.source}</strong></div>
        </article>)}</div>}
  </div></main>;
}
