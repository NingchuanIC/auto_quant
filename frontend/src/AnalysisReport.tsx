import {Table} from 'antd';

export type Report = {test_window: string; summary: string; limitations: string[]; evaluation_warnings: string[];
  findings: {metric: string; control: number | null; experiment: number | null; interpretation: string}[]};

const measureLabel: Record<string, string> = {ic: 'IC', icir: 'ICIR', rank_ic: 'Rank IC', rank_icir: 'Rank ICIR',
  cumulative_return: '累计收益', annualized_return: '年化收益', max_drawdown: '最大回撤',
  risk_adjusted_return: '收益风险比', excess_information_ratio: '超额信息比率',
  average_turnover: '平均换手率', total_cost: '累计成本', days: '回测交易日'};
const numberFormat = new Intl.NumberFormat('zh-CN', {maximumSignificantDigits: 6});
const percentageFormat = new Intl.NumberFormat('zh-CN', {style: 'percent', maximumFractionDigits: 3});

function reportValue(metric: string, value: number | null) {
  if (value === null) return '—';
  return (/^(cumulative_return|annualized_return|max_drawdown|average_turnover|total_cost)$/.test(metric)
    ? percentageFormat : numberFormat).format(value);
}

export default function AnalysisReport({report}: {report: Report}) {
  return <section className="v2-report-card">
    <p className="v2-muted">测试区间 {report.test_window}</p><p>{report.summary}</p>
    <div className="v2-report-table">
      <Table<Report['findings'][number]> rowKey="metric" dataSource={report.findings} pagination={false} size="small"
        columns={[
          {title: '指标', dataIndex: 'metric', rowScope: 'row', render: (metric: string) => measureLabel[metric] ?? metric},
          {title: '对照组', dataIndex: 'control', align: 'right', render: (value: number | null, row) => reportValue(row.metric, value)},
          {title: '实验组', dataIndex: 'experiment', align: 'right', render: (value: number | null, row) => reportValue(row.metric, value)},
          {title: '分析', dataIndex: 'interpretation'},
        ]} />
    </div>
    <h3>结论边界</h3><ul>{[...new Set([...report.limitations, ...report.evaluation_warnings])].map(item => <li key={item}>{item}</li>)}</ul>
  </section>;
}
