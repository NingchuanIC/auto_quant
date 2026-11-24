import type {ResearchArtifact, ResearchState} from './researchApi';

type Fields = Record<string, unknown>;
export const measures = [
  {key: 'rank_ic', label: 'Rank IC', rate: false},
  {key: 'cumulative_return', label: '累计收益', rate: true},
  {key: 'max_drawdown', label: '最大回撤', rate: true},
] as const;

function fields(value: unknown): Fields {
  return value && typeof value === 'object' && !Array.isArray(value) ? value as Fields : {};
}
function string(value: unknown) { return typeof value === 'string' ? value : ''; }
export function metricValue(metrics: Fields, key: string) {
  const n = metrics[key];
  return typeof n === 'number' && Number.isFinite(n) ? n : null;
}
export function difference(a: number | null, b: number | null) {
  return a === null || b === null ? null : a - b;
}
export function formatValue(n: number | null, rate: boolean, delta = false) {
  if (n === null) return '—';
  return (delta && n > 0 ? '+' : '') + (rate ? (n * 100).toFixed(2) : n.toFixed(4)) +
    (rate ? delta ? ' 个百分点' : '%' : '');
}

export function evaluationRecord(state: ResearchState, artifact: ResearchArtifact) {
  const meta = fields(artifact.content.metadata);
  const lineage = fields(artifact.metadata.stage_lineage);
  const lookup = (id: unknown) => state.artifacts.find(item => item.id === id);
  const hypothesis = lookup(lineage.hypothesis);
  const experiment = fields(fields(artifact.metadata.stage_input).experiment);
  const training = fields(experiment.training_metadata);
  const settings = fields(training.settings);
  const groups: unknown[] = Array.isArray(artifact.content.groups) ? artifact.content.groups : [];
  const metrics = (group: string) => fields(fields(groups.find(item => fields(item).group === group)).metrics);
  const specs = hypothesis?.content.factor_specifications;
  const factors = Array.isArray(specs) ? specs.map(fields).map(f =>
    [string(f.factor_name), string(f.qlib_expression)].filter(Boolean).join(' · ')).filter(Boolean) : [];
  const previous = lookup(lineage.previous_reflection);
  const node = state.nodes.find(item => item.id === artifact.node_id);
  const number = artifact.metadata.iteration ?? node?.iteration;
  return {artifact, round: typeof number === 'number' ? number : null, meta, settings, factors,
    hypothesis: string(hypothesis?.content.hypothesis_description) || string(fields(hypothesis?.metadata.stage_input).research_request),
    parentId: string(fields(previous?.metadata.stage_lineage).evaluation),
    model: string(settings.model ?? training.model), control: metrics('control'), experiment: metrics('experiment'),
    start: string(meta.test_start ?? settings.test_start), end: string(meta.test_end ?? settings.test_end)};
}
export type EvaluationRecord = ReturnType<typeof evaluationRecord>;

function canonical(value: unknown): unknown {
  if (Array.isArray(value)) return value.map(canonical);
  if (value && typeof value === 'object') return Object.fromEntries(Object.entries(value)
    .sort(([a], [b]) => a.localeCompare(b)).map(([k,v]) => [k, canonical(v)]));
  return value;
}
export function comparisonIssues(a: EvaluationRecord, b: EvaluationRecord) {
  const dimensions = (r: EvaluationRecord): [string, unknown][] => [
    ['测试起点', r.start], ['测试终点', r.end], ['标的池', r.meta.market ?? r.settings.market],
    ['基准', r.meta.benchmark], ['预测标签', r.meta.label_expression], ['样本指纹', r.meta.sample_fingerprint],
    ['回测模式', r.meta.mode], ['回测策略', r.meta.strategy],
  ];
  const other = dimensions(b);
  return dimensions(a).flatMap(([name, x], i) => {
    const y = other[i][1];
    if (x == null || y == null || x === '' || y === '') return [name + '缺失'];
    return JSON.stringify(canonical(x)) === JSON.stringify(canonical(y)) ? [] : [name + '不同'];
  });
}

export function designChanges(r: EvaluationRecord, base: EvaluationRecord) {
  const changes: string[] = [];
  if (r.hypothesis && base.hypothesis && r.hypothesis !== base.hypothesis) changes.push('研究假设已调整');
  if (r.model && base.model && r.model !== base.model) changes.push('模型：' + base.model + ' → ' + r.model);
  if (r.factors.length && base.factors.length) {
    for (const f of r.factors.filter(f => !base.factors.includes(f))) changes.push('加入：' + f);
    for (const f of base.factors.filter(f => !r.factors.includes(f))) changes.push('移除：' + f);
  }
  const keys = new Set([...Object.keys(r.settings), ...Object.keys(base.settings)]);
  for (const key of keys) {
    if (key === 'model') continue;
    if (JSON.stringify(canonical(r.settings[key])) !== JSON.stringify(canonical(base.settings[key]))) changes.push('设置变更：' + key);
  }
  return changes;
}
