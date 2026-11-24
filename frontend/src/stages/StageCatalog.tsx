import {useEffect, useState} from 'react';
import {researchApi, type Proposal, type StageDefinition} from '../researchApi';
import {examples} from './registry';
import {stageUI} from './registry';
import {ApartmentOutlined, ExperimentOutlined, FileDoneOutlined, RightOutlined, ArrowRightOutlined} from '@ant-design/icons';
import './catalog.css';

function Sandbox({stage}: {stage: StageDefinition}) {
  const slug = stage.id.slice(6);
  const Template = stageUI[slug]?.Approval;
  const initial: Proposal = {
    id: 'preview', capability_id: stage.id, title: stage.name, research_question: stage.when,
    rationale: stage.when, status: 'pending', version: 1, digest: '', skill: stage.skill,
    parameters: examples[slug]?.parameters ?? {}, preflight: {stage_input: examples[slug]?.input ?? {}}, input_artifact_ids: [], parent_node_ids: [],
    evidence_refs: [], expected_outputs: [stage.artifact_type], limitations: [],
    preserved_settings: [], changed_conditions: [], success_criteria: [], failure_criteria: [],
  };
  const [proposal, setProposal] = useState(initial);
  const [notice, setNotice] = useState('');
  if (!Template) return <p role="alert">缺少审批模板</p>;
  return <section aria-label="审批沙盒"><h3>审批沙盒</h3><p>使用示例提案预览审批，操作仅在本页生效。</p>
    {proposal.status === 'pending' && <Template key={proposal.version} proposal={proposal} busy={false}
      onDiscuss={() => setNotice('沙盒中的提案讨论')}
      onEdit={(parameters) => {
        setProposal({...proposal, parameters, version: proposal.version + 1,
          preflight: {stage_input: {...(proposal.preflight.stage_input as object), ...parameters}}});
        setNotice('已保存示例提案的新版本');
      }} onDecide={action => {
        setProposal({...proposal, status: action}); setNotice(action === 'approve' ? '示例提案已批准' : '示例提案已拒绝');
      }} />}
    <p role="status">{notice}</p>
    <button onClick={() => {setProposal({...initial, version: proposal.version + 1}); setNotice('');}}>重置示例</button>
  </section>;
}

export default function StageCatalog() {
  const [rows, setRows] = useState<StageDefinition[]>([]);
  const [selected, select] = useState('');
  const [panel, setPanel] = useState<'overview' | 'approval' | 'contract'>('overview');
  const [error, setError] = useState('');
  useEffect(() => {
    let current = true;
    researchApi.stageCatalog().then(data => {if (current) {setRows(data); select(data[0]?.id ?? '');}})
      .catch(err => {if (current) setError(String(err.message));});
    return () => {current = false;};
  }, []);
  const stage = rows.find(entry => entry.id === selected);
  const categories = [...new Set(rows.map(row => row.category))];
  const icons = [ApartmentOutlined, ExperimentOutlined, FileDoneOutlined];
  const panels = {overview: '阶段概览', approval: '审批沙盒', contract: '接口契约'} as const;
  return <main className="stage-catalog">
    <header className="catalog-heading"><h1>阶段表</h1><p>从特征假设到模型回测，查看每个研究阶段的输入、产出与审批规则。</p></header>
    {error ? <p role="alert">{error}</p> : !rows.length && <p role="status">正在读取阶段表…</p>}
    {stage && <div className="catalog-layout"><nav aria-label="阶段分类" className="catalog-index">
      {categories.map((category, i) => {
        const Icon = icons[i] ?? ApartmentOutlined;
        return <section key={category}><h2><Icon />{category}</h2>{rows.filter(row => row.category === category).map(row =>
          <button key={row.id} aria-current={stage.id === row.id ? 'page' : undefined}
            onClick={() => {select(row.id); setPanel('overview');}}>
            {row.name}<RightOutlined /></button>)}</section>;
      })}
    </nav><article className="catalog-detail" aria-label={stage.name}>
      <header><span className="catalog-category">{stage.category}</span><h2>{stage.name}</h2><p>{stage.when}</p></header>
      <div className="catalog-tabs" aria-label="阶段详情">{(Object.keys(panels) as (keyof typeof panels)[]).map(key =>
        <button key={key} aria-pressed={panel === key} onClick={() => setPanel(key)}>{panels[key]}</button>)}</div>
      {panel === 'overview' && <section className="catalog-overview">
        <div className="catalog-flow"><div><h3>接受的输入</h3>{stage.inputs.map(value => <p key={value}>{value}</p>)}</div>
          <ArrowRightOutlined /><div><h3>输出产物</h3><code>{stage.artifact_type}</code></div></div>
        <h3>使用条件</h3><p>{stage.description}</p><h3>审批内容</h3><p>{stage.review}</p>
      </section>}
      {panel === 'approval' && <Sandbox key={stage.id} stage={stage} />}
      {panel === 'contract' && <section className="catalog-contract"><dl>
        {Object.entries({'执行函数':stage.executor, '预检函数':stage.preflight,'结果卡':stage.result_card,'审批卡':stage.approval_card}).map(([title,path]) =>
          <div key={title}><dt>{title}</dt><dd><code>{path}</code></dd></div>)}</dl>
        {Object.entries({'提案参数':stage.input_schema,'运行输入':stage.module_input_schema,'输出':stage.output_schema}).map(([title, schema]) =>
          <details key={title}><summary>{title}</summary><pre>{JSON.stringify(schema, null, 2)}</pre></details>)}</section>}
    </article></div>}
  </main>;
}
