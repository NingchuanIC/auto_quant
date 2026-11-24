import {useState} from 'react';
import {AppstoreOutlined, ArrowRightOutlined, AuditOutlined, ClusterOutlined, ExperimentOutlined, ThunderboltOutlined} from '@ant-design/icons';
import {Button} from 'antd';
import {sessionTitle} from './researchTitle';
import type {ActivityStatus, ResearchSession} from './researchApi';

type Props = {sessions: ResearchSession[]; loading: boolean; error: string};

export function ResearchTotals({sessions, loading, error, computeSlots}: Props & {computeSlots?: number}) {
  const count = (value: number) => loading || error ? '—' : value;
  const items = [
    {name: '实验总数', value: count(sessions.length), Icon: AppstoreOutlined, color: 'teal'},
    {name: '自主审批实验', value: count(sessions.filter(session => session.approval_mode === 'auto').length), Icon: ThunderboltOutlined, color: 'blue'},
    {name: '人工审批实验', value: count(sessions.filter(session => session.approval_mode !== 'auto').length), Icon: AuditOutlined, color: 'amber'},
    {name: '并行计算槽位', value: computeSlots ?? '—', Icon: ClusterOutlined, color: 'violet'},
  ];
  return <dl className="lab-totals" aria-label="实验室概况">
    {items.map(({name, value, Icon, color}) => <div key={name} data-color={color}>
      <dt><Icon aria-hidden="true" />{name}</dt><dd>{value}</dd>
    </div>)}
  </dl>;
}

const stateLabels: Record<ActivityStatus | 'active', string> = {
  planning: '规划中', pending_review: '待审批', queued: '排队中', running: '执行中',
  blocked: '受阻', idle: '空闲', concluded: '已收尾', archived: '已归档', active: '未归档',
};
function activity(session: ResearchSession) {
  if (session.status === 'archived') return 'archived';
  return session.activity_status ?? (session.active_turn ? 'planning' : 'active');
}
const pageSize = 6;
const dateFormat = new Intl.DateTimeFormat('zh-CN', {month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit', hour12: false});

export function ExperimentRegister({sessions, loading, error, onRefresh}: Props & {onRefresh: () => void}) {
  const [page, setPage] = useState(0);
  const [filter, setFilter] = useState('all');
  const rows = sessions.filter(session => filter === 'all' || session.status === filter || activity(session) === filter)
    .sort((a, b) => b.updated_at.localeCompare(a.updated_at));
  const lastPage = Math.max(0, Math.ceil(rows.length / pageSize) - 1);
  const actualPage = Math.min(lastPage, page);
  return <section className="lab-register" aria-labelledby="register-title">
    <div className="lab-section-heading"><h2 id="register-title">实验台账</h2>
      <select aria-label="筛选实验台账" value={filter} onChange={event => {setFilter(event.target.value); setPage(0);}}>
        <option value="all">全部实验</option>
        {Object.entries(stateLabels).map(([value, label]) => <option value={value} key={value}>{label}</option>)}
      </select>
    </div>
    {error && <div className="lab-register-notice">实验列表读取失败。<Button size="small" onClick={onRefresh}>重新读取</Button></div>}
    <div className="lab-table-scroll"><table className="lab-table">
      <thead><tr><th scope="col">研究课题</th><th scope="col">最新阶段</th><th scope="col">市场</th><th scope="col">审批方式</th><th scope="col">状态</th><th scope="col">最近更新</th></tr></thead>
      <tbody>{rows.slice(actualPage * pageSize, (actualPage + 1) * pageSize).map(item => {
        const date = new Date(item.updated_at);
        return <tr key={item.id}>
          <td><a href={'#research/' + item.id} aria-label={'查看实验：' + sessionTitle(item)}>
            <ExperimentOutlined aria-hidden="true"/><span>{sessionTitle(item)}</span><ArrowRightOutlined aria-hidden="true"/>
          </a></td>
          <td className='lab-stage-title'>{item.latest_stage_title || '—'}</td>
          <td>{item.market === 'future' ? '普通期货' : 'A 股'}</td>
          <td>{item.approval_mode === 'auto' ? '自主' : '人工'}</td>
          <td><span className="lab-table-status" data-status={activity(item)}>
            {stateLabels[activity(item)]}</span></td>
          <td><time dateTime={item.updated_at}>{Number.isNaN(date.valueOf()) ? '—' : dateFormat.format(date)}</time></td>
        </tr>;
      })}</tbody>
    </table></div>
    {!rows.length && !error && <p className="lab-register-empty">{loading ? '正在读取实验记录…' :
      filter !== 'all' ? '当前筛选下暂无实验。' : '尚无实验。提交第一条研究假设后，可在这里查看进展。'}</p>}
    {lastPage > 0 && <div className="lab-register-pages"><span>共 {rows.length} 项</span>
      <Button size="small" disabled={!actualPage} onClick={() => setPage(actualPage - 1)}>上一页</Button>
      <span>{actualPage + 1} / {lastPage + 1}</span>
      <Button size="small" disabled={actualPage === lastPage} onClick={() => setPage(actualPage + 1)}>下一页</Button>
    </div>}
  </section>;
}
