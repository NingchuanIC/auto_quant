import {useRef, useState, type FormEvent} from 'react';
import {Button, Dropdown, Input} from 'antd';
import {
  ArrowUpOutlined, BarChartOutlined, CheckCircleOutlined, DownOutlined, EditOutlined,
  LineChartOutlined, LoadingOutlined, PlayCircleOutlined, RiseOutlined, StockOutlined, SwapOutlined,
} from '@ant-design/icons';
import type {ApprovalMode, AssetType} from './api';
import {researchApi, type ResearchExampleId, type ResearchSession} from './researchApi';
import './newResearch.css';

type Props = {
  apiKey: string;
  canResearch: boolean;
  onCreated: (session: ResearchSession) => void;
  onOpenExample: (example: ResearchExampleId) => Promise<void>;
  onDemo: () => void;
};

const characterLimit = 4000;
const marketItems = [{key: 'stock', label: '股票'}, {key: 'future', label: '期货'}];
const approvalItems = [{key: 'manual', label: '人工审批'}, {key: 'auto', label: '自动审批'}];
const examples = [
  {
    id: 'momentum', title: '价格动量', caption: '涨幅靠前的股票，下周还会领涨吗？', Icon: RiseOutlined,
  },
  {
    id: 'volume', title: '成交量变化', caption: '成交突然放大，下周涨得更多吗？', Icon: BarChartOutlined,
  },
  {
    id: 'stability', title: '波动与风险', caption: '过去波动小的股票，下周跌得更浅吗？', Icon: LineChartOutlined,
  },
] as const;

export default function NewResearch({apiKey, canResearch, onCreated, onDemo, onOpenExample}: Props) {
  const [hypothesis, setHypothesis] = useState('');
  const [market, setMarket] = useState<AssetType>('stock');
  const [approvalMode, setApprovalMode] = useState<ApprovalMode>('manual');
  const [maximum, setMaximum] = useState('3');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [openingExample, setOpeningExample] = useState<ResearchExampleId | null>(null);
  const submitting = useRef(false);
  const attempt = useRef<{settings: string; id?: string}>();
  const limit = approvalMode === 'auto' ? Number(maximum) : undefined;
  const validLimit = limit === undefined || (Number.isInteger(limit) && limit >= 1 && limit <= 100);
  const marketName = market === 'stock' ? '股票' : '期货';
  const assetName = market === 'stock' ? '股票' : '期货品种';
  const approvalName = approvalMode === 'manual' ? '人工审批' : '自动审批';

  async function create(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!canResearch || submitting.current || !hypothesis.trim() || !validLimit) return;
    submitting.current = true;
    setBusy(true);
    setError('');
    try {
      const settings = JSON.stringify([hypothesis, market, approvalMode, limit]);
      if (attempt.current?.settings !== settings) attempt.current = {settings, id: crypto.randomUUID?.()};
      const session = await researchApi.create(hypothesis, market, apiKey, approvalMode, limit, attempt.current.id);
      onCreated(session);
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      submitting.current = false;
      setBusy(false);
    }
  }

  async function openExample(id: ResearchExampleId) {
    if (submitting.current) return;
    submitting.current = true;
    setOpeningExample(id);
    setError('');
    try {
      await onOpenExample(id);
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      submitting.current = false;
      setOpeningExample(null);
    }
  }

  return <main className="new-research" aria-labelledby="new-research-title">
    <div className="research-light-field" aria-hidden="true">
      <i className="research-light-strip light-upper" /><i className="research-light-strip light-echo" />
      <i className="research-light-strip light-lower" />
    </div>
    <div className="research-entry">
      <div className="research-intro">
        <div className="research-intro-row"><h1 id="new-research-title">新建研究</h1>
          <Button className="demo-entry" disabled={busy || !!openingExample} icon={<PlayCircleOutlined aria-hidden="true" />} onClick={onDemo}>运行演示</Button></div>
        <p>写下一个市场观察，用历史数据检验你的想法。</p>
      </div>
      <form className="research-composer" onSubmit={create} aria-labelledby="new-research-title" aria-busy={busy}>
        <div className="composer-caption">
          <label htmlFor="initial-hypothesis"><EditOutlined aria-hidden="true" /> 研究假设</label>
          <span>{hypothesis.length} / {characterLimit}</span>
        </div>
        <Input.TextArea id="initial-hypothesis" className="hypothesis-editor"
          variant="borderless" rows={4}
          required maxLength={characterLimit} readOnly={busy} value={hypothesis}
          onChange={event => setHypothesis(event.target.value)}
          onKeyDown={event => {
            if (event.key === 'Enter' && (event.ctrlKey || event.metaKey) && !event.nativeEvent.isComposing) {
              event.preventDefault();
              event.currentTarget.form?.requestSubmit();
            }
          }}
          placeholder={`例如，最近成交量明显增加的${assetName}，之后一周的表现会更好吗？`} />
        <div className="composer-toolbar">
          <div className="composer-settings">
            <Dropdown trigger={['click']} disabled={busy} menu={{items: marketItems, selectable: true,
              selectedKeys: [market], onClick: ({key}) => setMarket(key === 'future' ? 'future' : 'stock')}}>
              <Button className="composer-option" aria-label={`研究市场：${marketName}`} aria-haspopup="menu"
                disabled={busy} icon={market === 'stock' ? <StockOutlined aria-hidden="true" /> : <SwapOutlined aria-hidden="true" />}>
                {marketName}<DownOutlined className="option-chevron" aria-hidden="true" />
              </Button>
            </Dropdown>
            <Dropdown trigger={['click']} disabled={busy} menu={{items: approvalItems, selectable: true,
              selectedKeys: [approvalMode], onClick: ({key}) => setApprovalMode(key === 'auto' ? 'auto' : 'manual')}}>
              <Button className="composer-option" aria-label={`审批方式：${approvalName}`} aria-haspopup="menu"
                disabled={busy} icon={<CheckCircleOutlined aria-hidden="true" />}>
                {approvalName}<DownOutlined className="option-chevron" aria-hidden="true" />
              </Button>
            </Dropdown>
            {approvalMode === 'auto' && <label className="composer-limit">最多
              <Input type="number" min={1} max={100} step={1} required aria-label="最大迭代轮次"
                disabled={busy} value={maximum} onChange={event => setMaximum(event.target.value)} />轮
            </label>}
          </div>
          {canResearch
            ? <Button type="primary" htmlType="submit" className="composer-submit" loading={busy}
                disabled={busy || !!openingExample || !hypothesis.trim() || !validLimit}
                icon={<ArrowUpOutlined aria-hidden="true" />} iconPlacement="end">{busy ? '正在开始…' : '开始研究'}</Button>
            : hypothesis.trim() && <span className="v2-muted">请先在侧边栏设置 API Key。</span>}
        </div>
      </form>
      {error && <p className="v2-error composer-error" role="alert">{error}</p>}
      <section className="research-examples" aria-labelledby="example-title">
        <div className="research-examples-heading"><h2 id="example-title">运行股票示例</h2><span>教学模拟数据</span></div>
        <div className="research-example-list">
          {examples.map(({id, title, caption, Icon}) => <button type="button" key={id} className="research-example"
            aria-label={`运行${title}示例`} aria-busy={openingExample === id} disabled={busy || !!openingExample}
            onClick={() => void openExample(id)}>
            {openingExample === id ? <LoadingOutlined aria-hidden="true" spin /> : <Icon aria-hidden="true" />}
            <span><strong>{title}</strong><small>{caption}</small></span>
          </button>)}
        </div>
      </section>
    </div>
  </main>;
}
