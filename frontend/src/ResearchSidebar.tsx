import {useEffect, useRef, useState, type MouseEvent, type PointerEvent as ReactPointerEvent} from 'react';
import {Drawer, Dropdown, Input, Modal, type InputRef} from 'antd';
import {
  CloseOutlined, DatabaseOutlined, DeleteOutlined, EllipsisOutlined, FileTextOutlined, FilterOutlined, FormOutlined, HistoryOutlined,
  KeyOutlined, LogoutOutlined, MenuFoldOutlined, MenuOutlined, MenuUnfoldOutlined,
  RightOutlined, SearchOutlined, SlidersOutlined,
} from '@ant-design/icons';
import type {ResearchSession} from './researchApi';
import {sessionTitle} from './researchTitle';
import './researchSidebar.css';

const mobileQuery = '(max-width: 940px)';
const pages = [
  {href: '#', label: '新建研究', Icon: FormOutlined},
  {href: '#factors', label: '因子库', Icon: SlidersOutlined},
  {href: '#stages', label: '阶段表', Icon: FileTextOutlined},
  {href: '#features', label: '可用字段', Icon: DatabaseOutlined},
] as const;
const filterLabels = {all: '全部状态', active: '进行中', concluded: '已收尾', archived: '已归档'} as const;
type Status = keyof typeof filterLabels;

function sessionState(session: ResearchSession) {
  return session.status === 'stopped' || (session.status === 'active' && session.activity_status === 'concluded')
    ? 'concluded' : session.status;
}

type Props = {
  hash: string;
  sessions: ResearchSession[];
  loading: boolean;
  error: string;
  onRetry: () => void;
  onDelete: (id: string) => Promise<void>;
  onConfigure: () => void;
  onNew: () => void;
  owner: string;
  onLogout: () => void;
};

function Brand() {
  return <>
    <span className="rs-brand-mark" aria-hidden="true">
      <img src="/logo.png" alt="" width="32" height="32" decoding="async" />
    </span>
    <strong>AutoQuant</strong>
  </>;
}

function dateLabel(value: string) {
  const date = new Date(value);
  if (Number.isNaN(date.valueOf())) return '';
  const today = new Date();
  if (today.toDateString() === date.toDateString()) return '今天';
  return date.toLocaleDateString('zh-CN', {
    year: date.getFullYear() === today.getFullYear() ? undefined : 'numeric', month: 'numeric', day: 'numeric',
  });
}

export default function ResearchSidebar({hash, sessions, loading, error, onRetry, onDelete, onConfigure, onNew, owner, onLogout}: Props) {
  const [mobile, setMobile] = useState(() => window.matchMedia?.(mobileQuery).matches ?? false);
  const [drawerOpen, setDrawerOpen] = useState(false);
  const [collapsed, setCollapsed] = useState(false);
  const [sidebarWidth, setSidebarWidth] = useState(() => {
    try {
      const saved = Number(localStorage.getItem('autoquant-sidebar-width'));
      return Number.isFinite(saved) && saved >= 180 && saved <= 380 ? saved : 228;
    } catch {
      return 228;
    }
  });
  const [resizing, setResizing] = useState(false);
  const [query, setQuery] = useState('');
  const [status, setStatus] = useState<Status>('all');
  const [menuSession, setMenuSession] = useState<string | null>(null);
  const [deleteTarget, setDeleteTarget] = useState<ResearchSession | null>(null);
  const [deleteError, setDeleteError] = useState('');
  const [deleting, setDeleting] = useState(false);
  const deletionInFlight = useRef(false);
  const focusRecord = useRef<string | null>(null);
  const sidebar = useRef<HTMLElement>(null);
  const input = useRef<InputRef>(null);
  const menuButton = useRef<HTMLButtonElement>(null);
  const entered = useRef(false);
  const restoreFocus = useRef(false);
  const afterClose = useRef<(() => void) | undefined>();
  const rail = collapsed && !mobile;
  useEffect(() => { setMenuSession(null); }, [hash, query, status, rail, mobile]);

  useEffect(() => {
    const media = window.matchMedia?.(mobileQuery);
    if (!media) return;
    function update(event: MediaQueryListEvent) {
      setMobile(event.matches);
      if (!event.matches) setDrawerOpen(false);
    }
    media.addEventListener('change', update);
    return () => media.removeEventListener('change', update);
  }, []);
  useEffect(() => {
    afterClose.current = undefined;
    setDrawerOpen(false);
  }, [hash]);
  useEffect(() => {
    if (drawerOpen || !restoreFocus.current) return;
    menuButton.current?.focus({preventScroll: true});
    // A resize or Escape during entry can unmount the drawer without an exit animation.
    if (!entered.current || !mobile) finishDrawerClose();
  }, [drawerOpen, mobile]);

  function finishDrawerClose() {
    if (!restoreFocus.current) return;
    restoreFocus.current = false;
    entered.current = false;
    menuButton.current?.focus({preventScroll: true});
    const action = afterClose.current;
    afterClose.current = undefined;
    action?.();
  }
  function openDrawer() {
    entered.current = false;
    restoreFocus.current = true;
    setDrawerOpen(true);
  }
  function navigate(action?: () => void) {
    if (mobile && drawerOpen) {
      afterClose.current = action;
      setDrawerOpen(false);
    } else {
      action?.();
    }
  }
  function follow(event: MouseEvent<HTMLAnchorElement>, action?: () => void) {
    if (event.ctrlKey || event.metaKey || event.shiftKey || event.altKey || event.button !== 0) return;
    if (action) event.preventDefault();
    navigate(action);
  }
  function askToDelete(session: ResearchSession) {
    setMenuSession(null);
    navigate(() => {
      setDeleteError('');
      setDeleteTarget(session);
    });
  }
  function cancelDelete() {
    if (deletionInFlight.current || !deleteTarget) return;
    focusRecord.current = deleteTarget.id;
    setDeleteTarget(null);
  }
  function restoreRecordFocus() {
    const id = focusRecord.current;
    if (!id) return;
    focusRecord.current = null;
    const buttons = sidebar.current?.querySelectorAll<HTMLButtonElement>('.rs-record-more');
    const trigger = Array.from(buttons ?? []).find(item => item.dataset.record === id);
    if (trigger) trigger.focus({preventScroll: true});
    else input.current?.focus();
  }
  async function confirmDelete() {
    if (!deleteTarget || deletionInFlight.current) return;
    deletionInFlight.current = true;
    setDeleting(true);
    setDeleteError('');
    try {
      await onDelete(deleteTarget.id);
      setDeleteTarget(null);
    } catch (err) {
      setDeleteError(err instanceof Error ? err.message : String(err));
    } finally {
      deletionInFlight.current = false;
      setDeleting(false);
    }
  }

  function updateSidebarWidth(next: number) {
    const clamped = Math.min(380, Math.max(180, Math.round(next)));
    setSidebarWidth(clamped);
    try { localStorage.setItem('autoquant-sidebar-width', String(clamped)); } catch { /* ignore storage restrictions */ }
  }
  function startSidebarResize(event: ReactPointerEvent<HTMLDivElement>) {
    if (event.button !== 0 || mobile || rail) return;
    event.preventDefault();
    setResizing(true);
    const move = (next: PointerEvent) => {
      const box = sidebar.current?.getBoundingClientRect();
      if (!box) return;
      updateSidebarWidth(next.clientX - box.left);
    };
    const stop = () => {
      setResizing(false);
      window.removeEventListener('pointermove', move);
      window.removeEventListener('pointerup', stop);
      window.removeEventListener('pointercancel', stop);
    };
    window.addEventListener('pointermove', move);
    window.addEventListener('pointerup', stop);
    window.addEventListener('pointercancel', stop);
  }

  const words = query.trim().toLocaleLowerCase().split(/\s+/).filter(Boolean);
  const visible = sessions.filter(session =>
    (status === 'all' || sessionState(session) === status) &&
    words.every(word => [session.title, session.brief].some(text => text?.toLocaleLowerCase().includes(word))));
  const panel = <aside className="research-sidebar" data-collapsed={rail} data-resizing={resizing ? 'true' : undefined}
    style={!mobile && !rail ? {width: `${sidebarWidth}px`} : undefined} aria-label="侧边栏" ref={sidebar}>
    <div className="rs-brand-row">
      {!rail && <a className="rs-brand" href="#" aria-label="AutoQuant 首页" onClick={e => follow(e)}><Brand /></a>}
      {mobile
        ? <button type="button" className="rs-icon-button" aria-label="关闭侧边栏" onClick={() => setDrawerOpen(false)}>
            <CloseOutlined aria-hidden="true" /></button>
        : <button type="button" ref={menuButton} className="rs-icon-button" aria-label={rail ? '展开侧边栏' : '收起侧边栏'}
            aria-expanded={!rail} title={rail ? '展开侧边栏' : '收起侧边栏'} onClick={() => setCollapsed(!collapsed)}>
            {rail ? <MenuUnfoldOutlined aria-hidden="true" /> : <MenuFoldOutlined aria-hidden="true" />}
          </button>}
    </div>

    <nav className="rs-nav" aria-label="研究导航">
      {pages.map(({href, label, Icon}) => {
        const selected = href === '#' ? !hash || hash === '#' : hash === href;
        return <a key={href} href={href} aria-label={label} title={rail ? label : undefined}
          aria-current={selected ? 'page' : undefined} onClick={e => follow(e, href === '#' ? onNew : undefined)}>
          <Icon aria-hidden="true" /><span className="rs-item-label">{label}</span>
        </a>;
      })}
    </nav>

    {rail ? <div className="rs-history-shortcut">
      <button type="button" className="rs-icon-button" aria-label="展开研究记录" title="展开研究记录"
        onClick={() => { setCollapsed(false); window.requestAnimationFrame(() => input.current?.focus()); }}>
        <HistoryOutlined aria-hidden="true" />
      </button>
    </div> : <section className="rs-history" aria-label="研究记录">
      <div className="rs-history-heading">
        <h2>研究记录</h2>
        <label className="rs-filter" data-filtered={status !== 'all'} title={`按状态筛选 · ${filterLabels[status]}`}>
          {status !== 'all' && <span aria-hidden="true">{filterLabels[status]}</span>}
          <FilterOutlined aria-hidden="true" />
          <select aria-label="按状态筛选" value={status} onChange={event => setStatus(event.target.value as Status)}>
            {Object.entries(filterLabels).map(([value, label]) => <option key={value} value={value}>{label}</option>)}
          </select>
        </label>
      </div>
      <Input ref={input} className="rs-search" type="search" size="small" allowClear prefix={<SearchOutlined aria-hidden="true" />}
        aria-label="搜索研究标题或假设" placeholder="搜索研究记录" value={query} onChange={event => setQuery(event.target.value)} />
      <div className="rs-history-scroll" aria-busy={loading}>
        {error && <div className="rs-list-error"><span role="alert">研究记录加载失败</span>
          <button type="button" onClick={onRetry}>重试</button></div>}
        {visible.length ? <ul>
          {visible.map(session => {
            const href = `#research/${session.id}`;
            const title = sessionTitle(session);
            return <li key={session.id} className="rs-record-row" data-menu-open={menuSession === session.id}
              onContextMenu={event => { event.preventDefault(); setMenuSession(session.id); }}
              onKeyDown={event => {
                if (event.key === 'ContextMenu' || (event.shiftKey && event.key === 'F10')) {
                  event.preventDefault();
                  setMenuSession(session.id);
                }
              }}>
              <a className="rs-record" href={href} aria-label={title} title={title}
              aria-current={hash === href ? 'page' : undefined} onClick={e => follow(e)}>
              <FileTextOutlined className="rs-record-icon" aria-hidden="true" />
              <span className="rs-record-info"><strong>{title}</strong>
                <span className="rs-record-meta">{session.market === 'future' ? '期货' : 'A 股'} · {filterLabels[sessionState(session)]}
                  <time dateTime={session.updated_at}>{dateLabel(session.updated_at)}</time></span>
              </span>
              </a>
              <Dropdown trigger={['click']} placement="bottomRight" autoFocus destroyOnHidden open={menuSession === session.id}
                onOpenChange={open => setMenuSession(current => open ? session.id : current === session.id ? null : current)}
                menu={{items: [{key: 'delete', label: '删除研究', danger: true, icon: <DeleteOutlined aria-hidden="true" />}],
                  onClick: () => askToDelete(session)}}>
                <button type="button" className="rs-record-more rs-icon-button" data-record={session.id}
                  aria-label={`更多操作：${title}`} aria-haspopup="menu" aria-expanded={menuSession === session.id}
                  title="更多操作" onKeyDown={event => {
                    if (event.key === 'ArrowDown') { event.preventDefault(); setMenuSession(session.id); }
                  }}><EllipsisOutlined aria-hidden="true" /></button>
              </Dropdown>
            </li>;
          })}
        </ul> : !error && <p className="rs-empty">{loading ? '正在读取研究记录…'
          : words.length || status !== 'all' ? '没有匹配的研究。' : '还没有研究记录。'}</p>}
      </div>
    </section>}

    <div className="rs-account">
      <button type="button" aria-label="API Key" title="API Key" onClick={() => navigate(onConfigure)}>
        <KeyOutlined aria-hidden="true" /><span className="rs-item-label">API Key</span>
        {!rail && <RightOutlined className="rs-trailing" aria-hidden="true" />}
      </button>
      {owner !== 'local' && <button type="button" aria-label="退出" title={`退出 ${owner}`} onClick={() => navigate(onLogout)}>
        <LogoutOutlined aria-hidden="true" /><span className="rs-item-label">退出 {owner}</span>
      </button>}
    </div>
    {!mobile && !rail && <div className="rs-sidebar-resizer" role="separator" aria-orientation="vertical"
      aria-label="拖动调整左侧导航栏宽度" title="左右拖动调整侧边栏宽度（双击恢复默认）"
      onPointerDown={startSidebarResize} onDoubleClick={() => updateSidebarWidth(228)} />}
  </aside>;

  return <>
    {mobile ? <>
    <div className="research-mobile-bar">
      <button ref={menuButton} className="rs-icon-button" aria-label="打开侧边栏" aria-haspopup="dialog" aria-expanded={drawerOpen}
        onClick={openDrawer} type="button"><MenuOutlined aria-hidden="true" /></button>
      <a className="rs-brand" href="#" aria-label="AutoQuant 首页"><Brand /></a>
    </div>
    <Drawer placement="left" size="min(290px, 87vw)" open={drawerOpen} onClose={() => setDrawerOpen(false)}
      aria-label="研究侧边栏" closable={false} destroyOnHidden focusable={{trap: true, focusTriggerAfterClose: false}}
      rootClassName="rs-drawer" styles={{body: {padding: 0}}}
      afterOpenChange={opened => { if (opened) { entered.current = true; restoreRecordFocus(); } else finishDrawerClose(); }}>
      {panel}
    </Drawer>
    </> : panel}
    <Modal open={!!deleteTarget} centered title="删除研究记录" width={400}
      okText="删除" cancelText="取消" okButtonProps={{danger: true}} confirmLoading={deleting}
      cancelButtonProps={{disabled: deleting}} closable={!deleting} keyboard={!deleting} mask={{closable: !deleting}}
      onOk={() => void confirmDelete()} onCancel={cancelDelete} afterClose={() => {
        if (focusRecord.current && mobile) openDrawer();
        else restoreRecordFocus();
      }}>
      <p className="rs-delete-name">{deleteTarget && sessionTitle(deleteTarget)}</p>
      <p>本研究的对话、流程记录和关联演示将永久删除。</p>
      {deleteError && <p className="rs-delete-error" role="alert">{deleteError}</p>}
    </Modal>
  </>;
}
