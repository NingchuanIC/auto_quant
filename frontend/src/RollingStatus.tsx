export type RollingCheck = {
  status: 'queued' | 'running' | 'passed' | 'stopped' | 'insufficient' | 'failed' | 'canceled';
  reason?: string; current: number; attempt: number;
};

export function RollingStatus({check, onAction, busy}: {
  check: RollingCheck; onAction?: (command: 'retry' | 'cancel') => void; busy?: boolean;
}) {
  const titles = {queued: '滚动验证排队中', running: '正在进行滚动验证', passed: '滚动验证未命中停止规则',
    stopped: '研究已停止', insufficient: '数据不足，无法判定', failed: '执行失败，可重试', canceled: '滚动验证已取消'};
  return <section className="evaluation-card" aria-label="滚动验证" aria-live="polite">
    <strong>{titles[check.status]}{check.status === 'running' && check.current > 0 && `（第 ${check.current}/3 个窗口）`}</strong>
    {check.reason && <p>{check.reason}</p>}
    {onAction && (check.status === 'failed' ? <button disabled={busy} onClick={() => onAction('retry')}>重试滚动验证</button> :
      ['queued','running'].includes(check.status) && <button disabled={busy} onClick={() => onAction('cancel')}>取消滚动验证</button>)}
  </section>;
}

