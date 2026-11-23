import {useCallback, useEffect, useRef, useState, type RefObject} from 'react';
import {Button} from 'antd';
import {CaretRightOutlined, PauseOutlined, ReloadOutlined, RightOutlined} from '@ant-design/icons';
import {researchApi, type WorkflowDemo} from './researchApi';

export function DemoEntrance({sourceId, restartOf, onReady, onExit}: {
  sourceId: string | null; restartOf?: string; onReady: (demo: WorkflowDemo) => void; onExit: () => void;
}) {
  const [error, setError] = useState('');
  const [attempt, setAttempt] = useState(0);
  useEffect(() => {
    let live = true;
    const route = window.location.hash;
    setError('');
    researchApi.startWorkflowDemo(sourceId, restartOf).then(demo => {
      if (!live || route !== window.location.hash) return;
      if (demo.source_id !== sourceId || !demo.session_id) throw new Error('演示记录与当前研究不匹配。');
      onReady(demo);
    }).catch(err => { if (live) setError(err instanceof Error ? err.message : String(err)); });
    return () => { live = false; };
  }, [sourceId, restartOf, attempt, onReady]);
  return <main className="route-status">
    {error ? <><p role="alert">{error}</p><Button onClick={() => setAttempt(value => value + 1)}>重试演示</Button></> :
      <p role="status">正在打开研究演示…</p>}
    <Button type="text" onClick={onExit}>返回研究</Button>
  </main>;
}

export function useDemoPlayback(id: string, demo: WorkflowDemo | null | undefined, connectionError: string,
  refresh: RefObject<() => Promise<void>>) {
  const pauseKey = 'quant-demo-paused:' + id;
  const [paused, setPaused] = useState(() => {
    try { return sessionStorage.getItem(pauseKey) === '1'; } catch { return false; }
  });
  const [advancing, setAdvancing] = useState(false);
  const [error, setError] = useState('');
  const inFlight = useRef(false);
  const mounted = useRef(false);
  useEffect(() => {
    mounted.current = true;
    return () => { mounted.current = false; };
  }, []);
  const pause = useCallback((value: boolean) => {
    setPaused(value);
    try {
      if (value) sessionStorage.setItem(pauseKey, '1');
      else sessionStorage.removeItem(pauseKey);
    } catch { /* A private tab can use in-memory playback controls. */ }
  }, [pauseKey]);
  const step = demo?.step;
  const finished = demo?.finished;
  const advance = useCallback(async () => {
    if (step === undefined || finished || inFlight.current || !mounted.current) return;
    inFlight.current = true;
    setAdvancing(true);
    setError('');
    try {
      await researchApi.advanceWorkflowDemo(id, step);
      if (mounted.current) await refresh.current?.();
    } catch (err) {
      if (mounted.current) {
        pause(true);
        setError(err instanceof Error ? err.message : String(err));
        void refresh.current?.();
      }
    } finally {
      inFlight.current = false;
      if (mounted.current) setAdvancing(false);
    }
  }, [id, step, finished, pause, refresh]);
  const playing = !!demo && !paused && !finished && !connectionError;
  const pending = demo?.phase === 'pending';
  const delay = demo?.example_id ? (pending ? 1700 : 850) : (pending ? 5000 : 2000);
  useEffect(() => {
    if (!playing || advancing) return;
    const timer = window.setTimeout(() => { void advance(); }, delay);
    return () => window.clearTimeout(timer);
  }, [advance, playing, advancing, delay]);
  return {paused, pause, playing, advancing, advance, error};
}

type Playback = ReturnType<typeof useDemoPlayback>;
export function DemoControls({demo, playback, onReplay}: {demo: WorkflowDemo; playback: Playback; onReplay: () => void}) {
  return <div className="v2-demo-controls" aria-label="演示播放控制" role="group">
    <span className="v2-demo-state" role="status" aria-atomic="true">
      {demo.finished ? '演示完成' : playback.playing ? '演示播放中' : '演示已暂停'} · 已完成 {demo.completed_stages} / 7 个阶段
    </span>
    {demo.finished ? <Button size="small" icon={<ReloadOutlined aria-hidden="true" />} onClick={onReplay}>重新演示</Button> : <div className="v2-demo-actions">
      <Button size="small" icon={playback.playing ? <PauseOutlined aria-hidden="true" /> : <CaretRightOutlined aria-hidden="true" />}
        onClick={() => playback.pause(playback.playing)}>{playback.playing ? '暂停演示' : '继续演示'}</Button>
      <Button size="small" disabled={playback.advancing} icon={<RightOutlined aria-hidden="true" />}
        onClick={() => {playback.pause(true); void playback.advance();}}>下一步</Button>
    </div>}
    {playback.error && <p role="alert" className="v2-error">{playback.error}</p>}
  </div>;
}
