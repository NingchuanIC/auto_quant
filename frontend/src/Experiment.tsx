import {useState} from 'react';
import {api, type Event, type Run} from './api';

type GroupResult = {
  group: string;
  experiment_id?: string;
  recorder_id?: string;
  best_iteration: number;
  best_metrics?: Record<string, number>;
};

function formatMetricName(key: string): string {
  const map: Record<string, string> = {
    train_l2: '训练集误差 (L2)',
    valid_l2: '验证集误差 (L2)',
    l2: '均方误差 (L2)',
    train_loss: '训练集损失',
    valid_loss: '验证集损失',
    train_rmse: '训练集 RMSE',
    valid_rmse: '验证集 RMSE',
    ic: 'IC',
    rank_ic: 'Rank IC',
  };
  if (map[key]) return map[key];
  return key.replace(/^train_/, '训练集 ').replace(/^valid_/, '验证集 ');
}

function cleanLogMessage(raw: string): string {
  const stripped = raw
    .replace(/^\[\d+:[^\]]+\]\([^)]+\)\s*[A-Z]+\s*-\s*[\w.]+\s*-\s*\[[^\]]+\]\s*-\s*/, '')
    .trim();
  if (/^Time cost:\s*([\d.]+s)\s*\|\s*waiting `async_log` Done$/i.test(stripped)) {
    const cost = stripped.match(/[\d.]+s/)?.[0] ?? '';
    return `异步日志落盘完成${cost ? `（耗时 ${cost}）` : ''}`;
  }
  if (/^Time cost:\s*([\d.]+s)\s*\|\s*(.+)$/i.test(stripped)) {
    const match = stripped.match(/^Time cost:\s*([\d.]+s)\s*\|\s*(.+)$/i);
    if (match) return `${match[2]}（耗时 ${match[1]}）`;
  }
  return stripped || raw;
}

export function Experiment({run, events, onStop}: {run: Run; events: Event[]; onStop?: () => Promise<unknown>}) {
  const [stopping, setStopping] = useState(false);
  const [error, setError] = useState('');
  const iterationStart = [...events].reverse().find(e => e.event_type === 'ITERATION_STARTED' && e.payload.iteration === run.iteration_number)?.sequence ?? 0;
  const logs = events.filter(e => e.sequence >= iterationStart && (
    e.event_type === 'TRAINING_LOG' || e.event_type === 'TRAINING_PROGRESS' || e.event_type === 'TRAINING_STOP_REQUESTED' || e.event_type === 'RUN_CANCELLED'
  ));
  const progress = logs.filter(e => e.event_type === 'TRAINING_PROGRESS');
  const lastByGroup = (group: string) => [...progress].reverse().find(e => e.payload.group === group);
  const complete = !!run.module_details?.experiment && run.run_status !== 'FAILED';
  const active = run.run_status === 'RUNNING' && events.some(e => e.event_type === 'MODULE_STARTED' && e.module_name === 'experiment' && e.payload.iteration === run.iteration_number) && !complete;

  const groupResults = (run.module_details?.experiment?.output as {group_results?: GroupResult[]} | undefined)?.group_results ?? [];
  const modelName = run.preparation_settings?.model ?? 'LightGBM';

  async function stop() {
    setStopping(true);
    setError('');
    try {
      await (onStop ? onStop() : api.stop(run.run_id));
    } catch (e) {
      setError(e instanceof Error ? e.message : '无法停止训练');
      setStopping(false);
    }
  }

  return <div className="training-page exp-clean-page">
    <div className="exp-summary-bar">
      <div className="exp-summary-meta">
        <span className="exp-model-pill">训练模型 · {modelName}</span>
        <span className="exp-summary-note">
          {complete ? '实验组与对照组已在同一参数与样本切分下完成训练' : active ? '正在按相同超参数分别训练对照组与实验组模型…' : '等待启动模型训练'}
        </span>
      </div>
      {active && <button type="button" className="stop-button" disabled={stopping} onClick={stop}>
        {stopping ? '正在停止…' : '停止训练'}
      </button>}
    </div>
    {error && <p className="error" role="alert">{error}</p>}

    <div className="training-groups exp-groups-grid">
      {(['experiment', 'control'] as const).map(group => {
        const isExp = group === 'experiment';
        const event = lastByGroup(group);
        const current = Number(event?.payload.current ?? 0);
        const total = Number(event?.payload.total ?? run.preparation_settings?.num_boost_round ?? 0);
        const result = groupResults.find(x => x.group === group);
        const metrics = result?.best_metrics ?? (event?.payload.metrics ?? {}) as Record<string, number>;
        const pct = result ? 100 : total ? Math.min(100, (current / total) * 100) : 0;
        const roundText = result
          ? (modelName === 'LinearModel' ? '拟合完成' : `最佳${modelName === 'MLP' ? '步数' : '轮次'} · 第 ${result.best_iteration} 轮`)
          : event ? `训练中 · ${current} / ${total}` : '等待训练';

        return <article className={`training-card exp-group-card ${isExp ? 'is-experiment' : 'is-control'}`} key={group}>
          <div className="prep-row exp-card-head">
            <div className="exp-card-title">
              <span className={`exp-role-badge ${isExp ? 'is-experiment' : 'is-control'}`}>{isExp ? '实验组' : '对照组'}</span>
              <strong>{isExp ? '对照因子 + 本轮新因子' : '仅基准对照因子'}</strong>
            </div>
            <span className="training-round exp-round-pill">{roundText}</span>
          </div>

          <div className="progress-track exp-progress-slim"><div style={{width: `${pct}%`}} /></div>

          <div className="exp-metrics-grid">
            {Object.keys(metrics).length ? Object.entries(metrics).map(([key, value]) => (
              <div className="exp-metric-cell" key={key}>
                <span>{formatMetricName(key)}</span>
                <strong>{Number(value).toPrecision(5)}</strong>
              </div>
            )) : <span className="exp-metric-empty">模型拟合完成（无迭代损失项输出）</span>}
          </div>

          <details className="exp-run-ids">
            <summary>运行记录标识</summary>
            <div className="exp-run-ids-grid">
              <div><span>Qlib 实验 ID</span><code>{result?.experiment_id ?? '训练完成后生成'}</code></div>
              <div><span>记录器 ID</span><code>{result?.recorder_id ?? '训练完成后生成'}</code></div>
            </div>
          </details>
        </article>;
      })}
    </div>

    <p className="training-footnote exp-clean-footnote">
      注：上方指标仅为模型训练/验证阶段的拟合误差；新因子的预测能力（Rank IC）与组合净值表现，请点击实验路径中的下一步「模型回测」查看。
    </p>

    <details className="v2-disclosure exp-log-drawer" open={active || undefined}>
      <summary>
        <span>查看训练过程日志</span>
        <span className="exp-log-count">{logs.length} 条记录</span>
      </summary>
      <div className="training-log-body exp-clean-log-body">
        {logs.length ? logs.map(e => (
          <div className="training-log-line" key={e.sequence}>
            <time>{new Date(e.timestamp).toLocaleTimeString('zh-CN')}</time>
            <span className="exp-log-tag">{e.payload.group === 'control' ? '对照组' : e.payload.group === 'experiment' ? '实验组' : '系统'}</span>
            <p>{e.event_type === 'TRAINING_PROGRESS'
              ? `第 ${e.payload.current} 轮 · ${Object.entries((e.payload.metrics ?? {}) as Record<string, number>).map(([k, v]) => `${formatMetricName(k)}: ${Number(v).toPrecision(5)}`).join(' · ')}`
              : cleanLogMessage(e.message)}</p>
          </div>
        )) : <p className="training-empty">暂无训练过程日志。</p>}
      </div>
    </details>
  </div>;
}
