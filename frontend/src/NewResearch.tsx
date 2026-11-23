import {useRef, useState, type FormEvent} from 'react';
import {Button, Dropdown, Input, type GetRef} from 'antd';
import {
  ArrowUpOutlined, BarChartOutlined, CheckCircleOutlined, DownOutlined, EditOutlined,
  LineChartOutlined, PlayCircleOutlined, RiseOutlined, StockOutlined, SwapOutlined,
} from '@ant-design/icons';
import type {ApprovalMode, AssetType} from './api';
import {researchApi, type ResearchSession} from './researchApi';
import './newResearch.css';

type Props = {
  apiKey: string;
  canResearch: boolean;
  onCreated: (session: ResearchSession) => void;
  onDemo: () => void;
};

const characterLimit = 4000;
const marketItems = [{key: 'stock', label: '股票'}, {key: 'future', label: '期货'}];
const approvalItems = [{key: 'manual', label: '人工审批'}, {key: 'auto', label: '自动审批'}];
export default function NewResearch({apiKey, canResearch, onCreated, onDemo}: Props) {
  const editor = useRef<GetRef<typeof Input.TextArea>>(null);
  const [hypothesis, setHypothesis] = useState('');
  const [market, setMarket] = useState<AssetType>('stock');
  const [approvalMode, setApprovalMode] = useState<ApprovalMode>('manual');
  const [maximum, setMaximum] = useState('3');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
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

  const horizon = market === 'stock' ? '未来 5 个交易日' : '未来 1 个交易日';
  const examples = [
    {title: '价格动量', Icon: RiseOutlined,
      question: `过去 10 个交易日涨幅排名前 20% 的${assetName}，${horizon}的平均收益是否高于其余${assetName}？`},
    {title: '成交量变化', Icon: BarChartOutlined,
      question: `当日成交量超过此前 20 个交易日均量两倍的${assetName}，${horizon}的平均收益是否高于其余${assetName}？`},
    {title: '波动与风险', Icon: LineChartOutlined,
      question: `按过去 20 个交易日的日收益率标准差分组，波动最低的五分之一${assetName}，在${horizon}出现亏损时，平均跌幅是否小于其余${assetName}？`},
  ];

  function fillHypothesis(question: string) {
    setHypothesis(question);
    setError('');
    editor.current?.focus();
  }

  return <main className="new-research" aria-labelledby="new-research-title">
    <div className="research-light-field" aria-hidden="true">
      <i className="research-light-strip light-upper" /><i className="research-light-strip light-echo" />
      <i className="research-light-strip light-lower" />
    </div>
    <div className="research-entry">
      <div className="research-intro">
        <div className="research-intro-row"><h1 id="new-research-title">新建研究</h1>
          <Button className="demo-entry" disabled={busy} icon={<PlayCircleOutlined aria-hidden="true" />} onClick={onDemo}>运行演示</Button></div>
        <p>写下一个市场观察，用历史数据检验你的想法。</p>
      </div>
      <form className="research-composer" onSubmit={create} aria-labelledby="new-research-title" aria-busy={busy}>
        <div className="composer-caption">
          <label htmlFor="initial-hypothesis"><EditOutlined aria-hidden="true" /> 研究假设</label>
          <span>{hypothesis.length} / {characterLimit}</span>
        </div>
        <Input.TextArea ref={editor} id="initial-hypothesis" className="hypothesis-editor"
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
                disabled={busy || !hypothesis.trim() || !validLimit}
                icon={<ArrowUpOutlined aria-hidden="true" />} iconPlacement="end">{busy ? '正在开始…' : '开始研究'}</Button>
            : hypothesis.trim() && <span className="v2-muted">请先在侧边栏设置 API Key。</span>}
        </div>
      </form>
      {error && <p className="v2-error composer-error" role="alert">{error}</p>}
      <section className="research-examples" aria-labelledby="example-title">
        <div className="research-examples-heading"><h2 id="example-title">研究假设模板</h2><span>点选填入，可继续编辑</span></div>
        <div className="research-example-list">
          {examples.map(({title, question, Icon}) => <button type="button" key={title} className="research-example"
            aria-label={`填入${title}假设`} disabled={busy} onClick={() => fillHypothesis(question)}>
            <Icon aria-hidden="true" />
            <span><strong>{title}</strong><small>{question}</small></span>
          </button>)}
        </div>
      </section>
    </div>
  </main>;
}
