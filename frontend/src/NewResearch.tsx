import {useEffect, useRef, useState, type FormEvent} from 'react';
import {Button, Dropdown, Input, type GetRef} from 'antd';
import {
  ArrowRightOutlined, BarChartOutlined, CheckCircleOutlined, DownOutlined, ExperimentOutlined,
  LineChartOutlined, PlayCircleOutlined, RiseOutlined, SettingOutlined, StockOutlined, SwapOutlined,
} from '@ant-design/icons';
import type {ApprovalMode, AssetType} from './api';
import {researchApi, type ResearchSession} from './researchApi';
import {ExperimentRegister, ResearchTotals} from './ExperimentRegister';
import './newResearch.css';

type Props = {
  apiKey: string; canResearch: boolean; owner: string; trialMode?: boolean; computeSlots?: number;
  sessions: ResearchSession[]; loading: boolean; historyError: string;
  onCreated: (session: ResearchSession) => void;
  onRefresh: () => void;
  onDemo: () => void;
};

const characterLimit = 4000;
const batchLimit = 100;
const marketItems = [{key: 'stock', label: '股票'}, {key: 'future', label: '期货'}];
const approvalItems = [{key: 'auto', label: '自动审批'}, {key: 'manual', label: '人工审批'}];
type Launch = {hypothesis: string; id: string};
type FailedLaunch = {launch: Launch; reason: string};

function launchId() {
  if (crypto.randomUUID) return crypto.randomUUID();
  // HTTP LAN deployments still expose getRandomValues, even without randomUUID.
  const bytes = crypto.getRandomValues(new Uint8Array(16));
  bytes[6] = (bytes[6] & 15) | 64;
  bytes[8] = (bytes[8] & 63) | 128;
  const hex = Array.from(bytes, value => value.toString(16).padStart(2, '0')).join('');
  return [hex.slice(0, 8), hex.slice(8, 12), hex.slice(12, 16), hex.slice(16, 20), hex.slice(20)].join('-');
}

export default function NewResearch({apiKey, canResearch, owner, trialMode, computeSlots, sessions, loading, historyError, onCreated, onRefresh, onDemo}: Props) {
  const editor = useRef<GetRef<typeof Input.TextArea>>(null);
  const [hypothesis, setHypothesis] = useState('');
  const [batchText, setBatchText] = useState('');
  const [batch, setBatch] = useState(false);
  const [market, setMarket] = useState<AssetType>('stock');
  const [approvalMode, setApprovalMode] = useState<ApprovalMode>('auto');
  const [maximum, setMaximum] = useState('3');
  const [openEnded, setOpenEnded] = useState(false);
  const [profile, setProfile] = useState({owner: '', text: ''});
  const preferenceKey = 'autoquant.research-preferences:' + owner;
  const preference = profile.owner === owner ? profile.text : '';
  useEffect(() => {
    let text = '';
    try { text = localStorage.getItem(preferenceKey) ?? ''; } catch { /* Storage can be disabled. */ }
    setProfile({owner, text});
  }, [owner, preferenceKey]);
  function savePreference(text: string) {
    setProfile({owner, text});
    try {
      if (text) localStorage.setItem(preferenceKey, text);
      else localStorage.removeItem(preferenceKey);
    } catch { /* The preference still applies in this tab. */ }
  }
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  const submitting = useRef(false);
  const attempt = useRef<{signature: string; launches: Launch[]}>();
  const isOpenEnded = openEnded && trialMode === false;
  const limit = approvalMode === 'auto' && !isOpenEnded ? Number(maximum) : undefined;
  const validLimit = limit === undefined || (Number.isInteger(limit) && limit >= 1 && limit <= (trialMode ? 5 : 100));
  const marketName = market === 'stock' ? '股票' : '期货';
  const assetName = market === 'stock' ? '股票' : '期货品种';
  const approvalName = approvalMode === 'manual' ? '人工审批' : '自动审批';
  const hypotheses = batch ? batchText.split(/\r?\n/).map(line => line.trim()).filter(Boolean) : hypothesis.trim() ? [hypothesis] : [];
  const inputError = hypotheses.length > batchLimit ? '每批最多 100 条假设。' :
    hypotheses.some(line => line.length > characterLimit) ? '每条假设最多 4000 字，请缩短后提交。' : '';
  const canSubmit = canResearch && !busy && validLimit && !!hypotheses.length && !inputError;
  const research = sessions.filter(item => !item.workflow_demo);
  const signature = (texts: string[]) => JSON.stringify([batch, market, approvalMode, limit, preference.trim(), texts]);

  async function create(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!canSubmit || submitting.current) return;
    submitting.current = true;
    setBusy(true);
    setError('');
    setNotice('');
    try {
      const settings = signature(hypotheses);
      if (attempt.current?.signature !== settings) {
        attempt.current = {signature: settings, launches: hypotheses.map(text => ({hypothesis: text, id: launchId()}))};
      }
      const launches = attempt.current.launches;
      const start = (item: Launch) => researchApi.create(item.hypothesis, market, apiKey, approvalMode, limit, item.id, preference.trim() || undefined);
      if (!batch) {
        onCreated(await start(launches[0]));
        return;
      }
      const failed: FailedLaunch[] = [];
      let created = 0;
      // Limit concurrent HTTP submissions. Each accepted experiment then runs independently on the server.
      for (let from = 0; from < launches.length; from += 4) {
        const group = launches.slice(from, from + 4);
        const results = await Promise.allSettled(group.map(start));
        results.forEach((result, index) => {
          if (result.status === 'fulfilled') created++;
          else failed.push({launch: group[index], reason: result.reason instanceof Error ? result.reason.message : String(result.reason)});
        });
        setNotice('已提交 ' + (from + group.length) + ' / ' + launches.length + ' 条，已建立 ' + created + ' 项实验。');
        if (results.some(result => result.status === 'fulfilled')) onRefresh();
      }
      const pending = failed.map(item => item.launch);
      const remainingText = pending.map(item => item.hypothesis);
      setBatchText(remainingText.join('\n'));
      attempt.current = pending.length ? {signature: signature(remainingText), launches: pending} : undefined;
      if (failed.length) {
        const reasons = [...new Set(failed.map(item => item.reason))].join('；');
        setError(failed.length + ' 条未确认建立，已保留在输入框，可重试。' + reasons);
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      submitting.current = false;
      setBusy(false);
    }
  }

  const horizon = market === 'stock' ? '未来 5 个交易日' : '未来 1 个交易日';
  const examples = [
    {title: '价格动量', Icon: RiseOutlined,
      question: '过去 10 个交易日涨幅排名前 20% 的' + assetName + '，' + horizon + '的平均收益是否高于其余' + assetName + '？'},
    {title: '成交量变化', Icon: BarChartOutlined,
      question: '当日成交量超过此前 20 个交易日均量两倍的' + assetName + '，' + horizon + '的平均收益是否高于其余' + assetName + '？'},
    {title: '波动与风险', Icon: LineChartOutlined,
      question: '按过去 20 个交易日的日收益率标准差分组，波动最低的五分之一' + assetName + '，在' + horizon + '出现亏损时，平均跌幅是否小于其余' + assetName + '？'},
  ];

  function selectMode(next: boolean) {
    setBatch(next);
    setNotice('');
    setError('');
  }
  function fillHypothesis(question: string) {
    if (batch) setBatchText(text => [text.trimEnd(), question].filter(Boolean).join('\n'));
    else setHypothesis(question);
    setError('');
    setNotice('');
    editor.current?.focus();
  }

  return <main className="new-research" aria-labelledby="lab-title">
    <div className="research-entry">
      <div className="research-intro">
        <div><h1 id="lab-title">量化实验室</h1><p>从一句假设开始，追踪每个实验的指标、证据与决策。</p></div>
        <Button className="demo-entry" disabled={busy} icon={<PlayCircleOutlined aria-hidden="true" />} onClick={onDemo}>运行演示</Button>
      </div>
      <ResearchTotals sessions={research} loading={loading} error={historyError} computeSlots={computeSlots}/>
      <div className="lab-launch-grid">
        <form className="research-composer" onSubmit={create} aria-label="新建研究" aria-busy={busy}>
          <div className="lab-section-heading"><h2><ExperimentOutlined aria-hidden="true"/> 新建实验</h2>
            <div className="lab-mode-switch" role="group" aria-label="假设输入模式">
              <button type="button" disabled={busy} aria-pressed={!batch} onClick={() => selectMode(false)}>单项</button>
              <button type="button" disabled={busy} aria-pressed={batch} onClick={() => selectMode(true)}>批量</button>
            </div>
          </div>
          <div className="lab-editor-box">
            <div className="composer-caption"><label htmlFor="initial-hypothesis">{batch ? '批量研究假设' : '研究假设'}</label>
              <span>{batch ? hypotheses.length + ' / 100 条' : hypothesis.length + ' / 4000'}</span>
            </div>
            <Input.TextArea ref={editor} id="initial-hypothesis" className="hypothesis-editor" variant="borderless" rows={3}
              required maxLength={batch ? undefined : characterLimit} readOnly={busy} value={batch ? batchText : hypothesis}
              onChange={event => { (batch ? setBatchText : setHypothesis)(event.target.value); setError(''); setNotice(''); }}
              onKeyDown={event => {
                if (event.key === 'Enter' && (event.ctrlKey || event.metaKey) && !event.nativeEvent.isComposing) {
                  event.preventDefault();
                  event.currentTarget.form?.requestSubmit();
                }
              }}
              placeholder={batch ? '每行输入一条假设，每条将建立一个独立实验。' : '例如，最近成交量明显增加的' + assetName + '，之后一周的表现会更好吗？'} />
          </div>
          <div className="composer-toolbar">
            <div className="composer-settings">
              <Dropdown trigger={['click']} disabled={busy} menu={{items: marketItems, selectable: true, selectedKeys: [market],
                onClick: ({key}) => setMarket(key === 'future' ? 'future' : 'stock')}}>
                <Button className="composer-option" aria-label={'研究市场：' + marketName} aria-haspopup="menu" disabled={busy}
                  icon={market === 'stock' ? <StockOutlined aria-hidden="true" /> : <SwapOutlined aria-hidden="true" />}>
                  {marketName}<DownOutlined className="option-chevron" aria-hidden="true" />
                </Button>
              </Dropdown>
              <Dropdown trigger={['click']} disabled={busy} menu={{items: approvalItems, selectable: true, selectedKeys: [approvalMode],
                onClick: ({key}) => setApprovalMode(key === 'auto' ? 'auto' : 'manual')}}>
                <Button className="composer-option" aria-label={'审批方式：' + approvalName} aria-haspopup="menu" disabled={busy}
                  icon={<CheckCircleOutlined aria-hidden="true" />}>{approvalMode === 'auto' ? '自主推进' : approvalName}
                  <DownOutlined className="option-chevron" aria-hidden="true" />
                </Button>
              </Dropdown>
            </div>
            {canResearch && <Button type="primary" htmlType="submit" className="composer-submit" loading={busy}
              disabled={!canSubmit} icon={<ArrowRightOutlined aria-hidden="true" />} iconPlacement="end">
              {busy ? '正在提交' : batch ? '建立批量实验' : '开始研究'}
            </Button>}
          </div>
          <details className="composer-policy"><summary>
            <SettingOutlined aria-hidden="true"/>实验设置<span>{approvalMode === 'manual' ? '逐项审批' : isOpenEnded ? '按证据收敛' : '最多 ' + maximum + ' 轮'}{preference.trim() && ' · 已应用偏好'}</span></summary>
            {approvalMode === 'auto' && <div>{trialMode === false && <label><input type="checkbox" disabled={busy}
              checked={openEnded} onChange={event => setOpenEnded(event.target.checked)} /> 按证据收敛，无固定轮次上限</label>}
              {!isOpenEnded && <label className="composer-limit">最大迭代轮次
                <Input type="number" min={1} max={trialMode ? 5 : 100} step={1} required aria-label="最大迭代轮次"
                  disabled={busy} value={maximum} onChange={event => setMaximum(event.target.value)} />轮
              </label>}
            </div>}
            <label className="lab-preferences" htmlFor="research-preferences">我的研究偏好
              <Input.TextArea id="research-preferences" rows={2} maxLength={2000} value={preference} disabled={busy}
                placeholder="例如，优先采用线性模型，并比较不同时间区间的 Rank IC。"
                onChange={event => savePreference(event.target.value)}/>
              <small>当前浏览器会记住偏好，并用于以后提交的实验。清空可移除。</small>
            </label>
          </details>
          {!canResearch && <p className="composer-help">请先在侧边栏设置 API Key，即可建立实验。</p>}
          {(error || inputError) && <p className="v2-error composer-error" role="alert">{error || inputError}</p>}
          {notice && <p className="composer-notice" role="status">{notice}</p>}
        </form>
        <section className="research-examples" aria-labelledby="example-title">
          <div className="lab-section-heading"><h2 id="example-title">假设模板</h2><small>{batch ? '点选追加' : '点选填入'}</small></div>
          <div className="research-example-list">{examples.map(({title, question, Icon}) =>
            <button type="button" key={title} className="research-example" aria-label={'填入' + title + '假设'}
              disabled={busy} onClick={() => fillHypothesis(question)} title={question}>
              <span className="lab-example-icon"><Icon aria-hidden="true"/></span>
              <span><strong>{title}</strong><small>{question}</small></span><ArrowRightOutlined aria-hidden="true"/>
            </button>)}</div>
        </section>
      </div>
      <ExperimentRegister sessions={research} loading={loading} error={historyError} onRefresh={onRefresh}/>
    </div>
  </main>;
}
