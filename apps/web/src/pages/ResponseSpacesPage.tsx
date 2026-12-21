import { useEffect, useRef, useState, type ReactNode } from 'react';
import { ArrowLeft, Bell, Check, ChevronDown, ChevronRight, Clock3, Folder, Hexagon, Pause, Play, Plus, Search, Rss, Settings, Webhook, X } from 'lucide-react';
import { ViewportPopover } from '../components/ViewportPopover';
import { useEscapeClose } from '../components/useEscapeClose';
import './response-spaces.css';
import { api } from '../api/client';
import { deploymentBasePath } from '../deploymentPath';
import { ResponseAgentConfiguration } from './ResponseAgentConfiguration';
import { ResponseIssueEvidence } from './ResponseIssueEvidence';

type Agent = { provider: string; model: string; effort: string; prompt: string; capabilities: string[] };
type Issue = { id: string; recordId?: string; bindingId?: string; title: string; status: string; severity: string; version: number; count: number; service: string; sessions: string[] };
type Trigger = { id: string; name: string; group: string; hook: string; pattern: string; enabled: boolean; webhookSecretRef?: string | null };
type Space = { id: string; name: string; description: string; paused: boolean; rowVersion?: number; issues: Issue[]; triggers: Trigger[]; triage: Agent; handler: Agent; concurrency: string };
type ServerEvent = { id: string; trigger_name: string; content: string; triage_state: string; source_message_id: string; received_at: string };
const agent = (prompt: string): Agent => ({ provider: '', model: '', effort: '', prompt, capabilities: [] });
const emptySpace: Space = { id: '', name: '', description: '', paused: true, issues: [], triggers: [], triage: agent(''), handler: agent(''), concurrency: '1' };

function Choice({ label, value, options, onChange }: { label: string; value: string; options: string[]; onChange: (value: string) => void }) {
  const [open, setOpen] = useState(false);
  const anchor = useRef<HTMLButtonElement>(null);
  const menu = useRef<HTMLDivElement>(null);
  useEscapeClose(() => { setOpen(false); anchor.current?.focus(); }, open);
  useEffect(() => {
    if (!open) return;
    menu.current?.querySelector<HTMLButtonElement>('[aria-selected="true"]')?.focus();
    const close = (e: PointerEvent) => { if (!anchor.current?.contains(e.target as Node) && !menu.current?.contains(e.target as Node)) setOpen(false); };
    document.addEventListener('pointerdown', close);
    return () => document.removeEventListener('pointerdown', close);
  }, [open]);
  return <div className="rs-choice"><button ref={anchor} type="button" aria-label={label} aria-haspopup="listbox" aria-expanded={open} onClick={() => setOpen(v => !v)}>{value}<ChevronDown size={14}/></button>{open && <ViewportPopover ref={menu} className="rs-choice-menu" anchor={() => anchor.current} matchAnchorWidth role="listbox" aria-label={label} onKeyDown={e => { if (e.key === 'ArrowDown' || e.key === 'ArrowUp') { e.preventDefault(); const buttons = [...e.currentTarget.querySelectorAll<HTMLButtonElement>('button')]; const index = buttons.indexOf(document.activeElement as HTMLButtonElement); buttons[(index + (e.key === 'ArrowDown' ? 1 : -1) + buttons.length) % buttons.length]?.focus(); } }}>{options.map(option => <button type="button" role="option" aria-selected={value === option} key={option} onClick={() => { onChange(option); setOpen(false); anchor.current?.focus(); }}>{option}{value === option && <Check size={14}/>}</button>)}</ViewportPopover>}</div>;
}
function SortHeader({ label, field, state, onSort }: { label: string; field: string; state: { sort?: string; order?: 'asc' | 'desc' }; onSort: (field: string) => void }) {
  const active = state.sort === field;
  return <span aria-sort={active ? (state.order === 'asc' ? 'ascending' : 'descending') : 'none'}><button type="button" className={`rs-sort ${active ? 'active' : ''}`} onClick={() => onSort(field)}>{label}{active && <ChevronDown size={12} style={{ transform: state.order === 'asc' ? 'rotate(180deg)' : undefined }}/>}</button></span>;
}
function Dialog({ title, children, onClose }: { title: string; children: ReactNode; onClose: () => void }) {
  const root = useRef<HTMLDivElement>(null);
  useEscapeClose(onClose);
  useEffect(() => { const previous = document.activeElement as HTMLElement; root.current?.querySelector<HTMLElement>('input,button')?.focus(); return () => previous?.focus(); }, []);
  return <div className="rs-backdrop" onMouseDown={e => { if (e.target === e.currentTarget) onClose(); }}><div ref={root} className="rs-dialog" role="dialog" aria-modal="true" aria-label={title} onKeyDown={e => { if (e.key !== 'Tab') return; const items = [...e.currentTarget.querySelectorAll<HTMLElement>('button,input,textarea,[tabindex="0"]')].filter(el => !el.hasAttribute('disabled')); const first = items[0], last = items.at(-1); if (e.shiftKey && document.activeElement === first) { e.preventDefault(); last?.focus(); } else if (!e.shiftKey && document.activeElement === last) { e.preventDefault(); first?.focus(); } }}><header><h3>{title}</h3><button type="button" className="rs-icon" aria-label="关闭" onClick={onClose}><X size={17}/></button></header>{children}</div></div>;
}

const ROW_MIN_HEIGHT = 50;
const HEAD_ROW_HEIGHT = 60;
const TABLE_CHROME_HEIGHT = 130;
const RAIL_CHROME_HEIGHT = 250;
const SPACE_CARD_MIN_HEIGHT = 56;

/** Page capacity follows the real viewport height so a full page is always visible without scrolling. */
function usePageCapacity(ref: { current: HTMLElement | null }, reservedChrome: number, rowHeight: number, includeHeader: boolean) {
  const [capacity, setCapacity] = useState(20);
  useEffect(() => {
    const element = ref.current;
    if (!element) return;
    const measure = () => {
      if (element.clientHeight === 0) return;
      const available = element.clientHeight - reservedChrome - (includeHeader ? HEAD_ROW_HEIGHT : 0);
      setCapacity(Math.max(1, Math.floor(available / rowHeight)));
    };
    measure();
    const observer = new ResizeObserver(measure);
    observer.observe(element);
    return () => observer.disconnect();
  }, [ref, reservedChrome, rowHeight, includeHeader]);
  return capacity;
}

export function ResponseSpacesPage({ onNavigate, sessionRoute }: {
  onNavigate?: (path: string, replace?: boolean) => void;
  sessionRoute?: { spaceId: string; bindingId: string };
}) {
  const [listenerOpen, setListenerOpen] = useState(false);
  const [listener, setListener] = useState<Awaited<ReturnType<typeof api.responseListenerBot>>>();
  const [listenerApp, setListenerApp] = useState('');
  const [listenerSecret, setListenerSecret] = useState('');
  const [listenerEnabled, setListenerEnabled] = useState(true);
  const [listenerSaving, setListenerSaving] = useState(false);
  const [listenerError, setListenerError] = useState('');
  const [spaces, setSpaces] = useState<Space[]>([]);
  const [visibleSpaceIds, setVisibleSpaceIds] = useState<string[]>([]);
  const [spaceId, setSpaceId] = useState('');
  const originalRequestRef = useRef(0);
  const currentSpaceRef = useRef(spaceId);
  currentSpaceRef.current = spaceId;
  const [retryingEvent, setRetryingEvent] = useState<string>();
  const [eventScope, setEventScope] = useState<{ spaceId: string; eventId: string; state: string }>();
  const [tab, setTab] = useState('事件池');
  const [settingsTab, setSettingsTab] = useState('通用配置');
  const [issueId, setIssueId] = useState<string>();
  const [issueWork, setIssueWork] = useState<Array<{ id: string; state: string; last_error_code?: string | null; target_attention_version: number }>>([]);
  const [recoveringWork, setRecoveringWork] = useState<string>();
  const [search, setSearch] = useState('');
  const [filters, setFilters] = useState<Record<string, string>>({});
  const filter = filters[spaceId] ?? '全部状态';
  const setFilter = (value: string) => setFilters(values => ({ ...values, [spaceId]: value }));
  const [listStates, setListStates] = useState<Record<string, { query: string; page: number; sort?: string; order?: 'asc' | 'desc' }>>({});
  const activeListTab = tab === '设置' ? settingsTab : tab;
  const listKey = `${spaceId}:${activeListTab}`;
  const listState = listStates[listKey] ?? { query: '', page: 1 };
  const changeList = (patch: Partial<typeof listState>) => setListStates(values => ({ ...values, [listKey]: { ...listState, ...patch } }));
  const sortList = (field: string) => changeList({ sort: field, order: listState.sort === field && listState.order === 'desc' ? 'asc' : 'desc', page: 1 });
  const [spacePage, setSpacePage] = useState(1);
  const [pageTotal, setPageTotal] = useState(0);
  const [spaceTotal, setSpaceTotal] = useState(0);
  const [linkedQuery, setLinkedQuery] = useState('');
  const [linkedPage, setLinkedPage] = useState(1);
  const [linkedTotal, setLinkedTotal] = useState(0);
  const [listLoading, setListLoading] = useState(false);
  const railRef = useRef<HTMLElement>(null);
  const listRef = useRef<HTMLDivElement>(null);
  const spaceCapacity = usePageCapacity(railRef, RAIL_CHROME_HEIGHT, SPACE_CARD_MIN_HEIGHT, false);
  const listCapacity = usePageCapacity(listRef, TABLE_CHROME_HEIGHT, ROW_MIN_HEIGHT, true);

  const [modal, setModal] = useState<'space' | 'trigger' | 'event' | 'issue-events' | 'feishu-connection'>();
  const [eventIssueId, setEventIssueId] = useState<string>();
  const [originalEventSource, setOriginalEventSource] = useState('');
  const [name, setName] = useState('');
  const [group, setGroup] = useState('');
  const [hook, setHook] = useState('');
  const [pattern, setPattern] = useState('');
  const [regexError, setRegexError] = useState('');
  useEffect(() => { try { new RegExp(pattern); setRegexError(''); } catch { setRegexError('正则表达式格式不正确'); } }, [pattern]);
  const [editingTrigger, setEditingTrigger] = useState<string>();
  const [toast, setToast] = useState('');
  const [connectionError, setConnectionError] = useState('');
  const [triggerSaving, setTriggerSaving] = useState(false);
  const [serverEvents, setServerEvents] = useState<ServerEvent[]>([]);
  const [triageSessions, setTriageSessions] = useState<Array<Record<string, unknown>>>([]);
  const [originalEvent, setOriginalEvent] = useState<Record<string, unknown> | null>(null);
  const [linkedIssueEvents, setLinkedIssueEvents] = useState<Array<Record<string, unknown>>>([]);

  const [linkedEventsLoading, setLinkedEventsLoading] = useState(false);
  const [feishuConnection, setFeishuConnection] = useState<{ configured: boolean; id?: string; app_id?: string; enabled?: boolean; row_version?: number; callback_path?: string; verification_configured?: boolean; encrypt_key_configured?: boolean }>({ configured: false });
  const [feishuAppId, setFeishuAppId] = useState('');
  const [feishuVerificationToken, setFeishuVerificationToken] = useState('');
  const [feishuEncryptKey, setFeishuEncryptKey] = useState('');
  const [feishuEnabled, setFeishuEnabled] = useState(true);
  const space = spaces.find(s => s.id === spaceId) ?? emptySpace;
  const issue = space.issues.find(i => i.id === issueId);
  const update = (patch: Partial<Space>) => setSpaces(current => current.map(s => s.id === spaceId ? { ...s, ...patch } : s));
  const notify = (text: string) => setToast(text);
  useEffect(() => {
    let active = true;
    void api.responseListPage({ resource: 'spaces', query: search, offset: (spacePage - 1) * spaceCapacity, limit: spaceCapacity }).then(page => {
      const rows = page.items;
      setSpaceTotal(page.total);
      if (!active) return;
      const mapped = rows.map(row => ({
        id: String(row.id), name: String(row.name), description: '', paused: row.status !== 'ACTIVE', rowVersion: Number(row.row_version),
        issues: [], triggers: [], triage: agent(''), handler: agent(''), concurrency: '1',
      }));
      setSpaces(current => [...current.filter(item => !mapped.some(value => value.id === item.id)), ...mapped.map(item => { const previous = current.find(value => value.id === item.id); return previous ? { ...previous, name: item.name, paused: item.paused, rowVersion: item.rowVersion } : item; })]);
      setVisibleSpaceIds(mapped.map(item => item.id));
      setSpaceId(current => current || mapped[0]?.id || '');
    }).catch(() => { if (active) setConnectionError('无法读取事件中心'); });
    return () => { active = false; };
  }, [search, spacePage, spaceCapacity]);
  const routeSpaceId = sessionRoute?.spaceId;
  useEffect(() => {
    if (routeSpaceId) setSpaceId(routeSpaceId);
  }, [routeSpaceId]);
  useEffect(() => {
    const last = Math.max(1, Math.ceil(spaceTotal / spaceCapacity));
    if (spacePage > last) setSpacePage(last);
  }, [spaceTotal, spaceCapacity, spacePage]);
  useEffect(() => {
    if (!spaceId) return;
    let active = true;
    setFeishuConnection({ configured: false });
    setConnectionError('');
    void api.responseFeishuConnection(spaceId).then(value => { if (active) setFeishuConnection(value); }).catch(() => { if (active) { setFeishuConnection({ configured: false }); setConnectionError('无法读取飞书连接'); } });
    return () => { active = false; };
  }, [spaceId]);
  useEffect(() => {
    if (tab !== '设置' || settingsTab !== '监听机器人') return;
    let active = true;
    setListener(undefined);
    void api.responseListenerBot().then(value => {
      if (!active) return;
      setListener(value);
      setListenerApp(value.app_id);
      setListenerEnabled(value.enabled || !value.configured);
    }).catch(() => { if (active) notify('无法读取监听机器人配置'); });
    return () => { active = false; };
  }, [tab, settingsTab]);
  useEffect(() => {
    if (!spaceId || !['问题库', '触发器', '事件池', '分诊记录'].includes(activeListTab)) return;
    let active = true;
    const timer = window.setTimeout(() => {
      setListLoading(true);
      const resource = tab === '问题库' ? 'issues' : activeListTab === '触发器' ? 'triggers' : tab === '事件池' ? 'events' : 'triage';
      void api.responseListPage({ resource, space_id: spaceId, query: listState.query, status: tab === '问题库' && filter !== '全部状态' ? filter : '', sort: listState.sort, order: listState.order, offset: (listState.page - 1) * listCapacity, limit: listCapacity }).then(page => {
        if (!active) return;
        setPageTotal(page.total);
        if (resource === 'issues') setSpaces(values => values.map(item => item.id !== spaceId ? item : { ...item, issues: page.items.map(raw => ({ id: `ISS-${String(raw.issue_number).padStart(3, '0')}`, recordId: String(raw.id), bindingId: typeof raw.primary_binding_id === 'string' ? raw.primary_binding_id : undefined, title: String(raw.title), status: String(raw.status), severity: String(raw.severity), version: Number(raw.evidence_version), count: Number(raw.event_count ?? 0), service: String(raw.service_key ?? ''), sessions: [] })) }));
        if (resource === 'events') setServerEvents(page.items as ServerEvent[]);
        if (resource === 'triage') setTriageSessions(page.items);
        if (resource === 'triggers') setSpaces(values => values.map(item => item.id !== spaceId ? item : { ...item, triggers: page.items.map(raw => ({ id: String(raw.id), name: String(raw.name), group: String(raw.feishu_chat_id), hook: '', pattern: String(raw.message_pattern), enabled: Boolean(raw.enabled), webhookSecretRef: raw.bot_webhook_secret_ref as string | null })) }));
        setConnectionError('');
      }).catch(() => { if (active) setConnectionError('列表读取失败，请重试'); }).finally(() => { if (active) setListLoading(false); });
    }, 250);
    return () => { active = false; window.clearTimeout(timer); };
  }, [spaceId, tab, activeListTab, listState.page, listState.query, listState.sort, listState.order, filter, listCapacity]);
  useEffect(() => {
    const recordId = issue?.recordId;
    if (!issueId || !recordId) { setIssueWork([]); return; }
    let active = true;
    void api.responseIssueWork(spaceId, recordId).then(page => {
      if (!active) return;
      setIssueWork(page.items.map(raw => ({
        id: String(raw.id),
        state: String(raw.state),
        last_error_code: typeof raw.last_error_code === 'string' ? raw.last_error_code : null,
        target_attention_version: Number(raw.target_attention_version),
      })));
    }).catch(() => { if (active) setIssueWork([]); });
    return () => { active = false; };
  }, [issueId, issue?.recordId, spaceId]);
  useEffect(() => {
    if (modal !== 'issue-events' || !eventIssueId) return;
    const selected = space.issues.find(item => item.id === eventIssueId);
    if (!selected?.recordId) return;
    let active = true;
    const timer = window.setTimeout(() => {
      setLinkedEventsLoading(true);
      void api.responseListPage({ resource: 'linked-events', space_id: spaceId, issue_id: selected.recordId, query: linkedQuery, offset: (linkedPage - 1) * 20, limit: 20 }).then(page => {
        if (!active) return;
        setLinkedIssueEvents(page.items); setLinkedTotal(page.total);
      }).catch(() => { if (active) notify('关联事件读取失败'); }).finally(() => { if (active) setLinkedEventsLoading(false); });
    }, 250);
    return () => { active = false; window.clearTimeout(timer); };
  }, [modal, eventIssueId, spaceId, linkedQuery, linkedPage, space.issues]);
  const filteredIssues = space.issues;
  const filteredTriggers = space.triggers;
  const filteredEvents = serverEvents;
  const filteredTriage = triageSessions;
  const filteredSpaces = visibleSpaceIds.map(id => spaces.find(item => item.id === id)).filter((item): item is Space => Boolean(item));
  const listCount = pageTotal;
  const currentPage = Math.min(listState.page, Math.max(1, Math.ceil(listCount / listCapacity)));
  const pageItems = <T,>(items: T[]) => items;
  const listSearch = <label className="rs-search rs-list-search"><Search size={14}/><input aria-label={`搜索${activeListTab}`} placeholder={`搜索${activeListTab}`} value={listState.query} onChange={event => changeList({ query: event.target.value, page: 1 })}/></label>;
  const pager = <div className="rs-pagination" aria-label={`${activeListTab}分页`}><span>共 {listCount} 条</span><button type="button" className="secondary" disabled={listLoading || currentPage <= 1} onClick={() => changeList({ page: currentPage - 1 })}>上一页</button><span>{currentPage} / {Math.max(1, Math.ceil(listCount / listCapacity))}</span><button type="button" className="secondary" disabled={listLoading || currentPage * listCapacity >= listCount} onClick={() => changeList({ page: currentPage + 1 })}>下一页</button></div>;
  const listPage = listState.page;
  useEffect(() => {
    const last = Math.max(1, Math.ceil(pageTotal / listCapacity));
    if (listPage <= last) return;
    setListStates(values => ({ ...values, [listKey]: { ...(values[listKey] ?? { query: '', page: 1 }), page: last } }));
  }, [pageTotal, listCapacity, listPage, listKey]);
  const apiOrigin = import.meta.env.VITE_API_BASE_URL || `${window.location.origin}${deploymentBasePath}`;
  const callbackUrl = feishuConnection.callback_path ? `${apiOrigin.replace(/\/$/, '')}${feishuConnection.callback_path}` : '';
  useEffect(() => { if (!toast) return; const id = window.setTimeout(() => setToast(''), 3500); return () => window.clearTimeout(id); }, [toast]);

  const selectSpace = (id: string) => { originalRequestRef.current += 1; setModal(undefined); setOriginalEvent(null); setEventScope(undefined); setSpaceId(id); setIssueId(undefined); setTab('事件池'); };
  const openSettings = (section = '通用配置') => { setSettingsTab(section); setTab('设置'); setIssueId(undefined); };
  const openBinding = (bindingId: string) => {
    if (!spaceId || !onNavigate) return;
    onNavigate(`/response-spaces/${encodeURIComponent(spaceId)}/conversations/${encodeURIComponent(bindingId)}`);
  };
  return <section className="rs-page">
    {listenerOpen && <Dialog title="监听机器人" onClose={() => { setListenerOpen(false); setListenerSecret(''); }}><form onSubmit={async e => { e.preventDefault(); if (!listener || listenerSaving) return; setListenerSaving(true); setListenerError(''); try { const value = await api.saveResponseListenerBot({ app_id: listenerApp.trim(), ...(listenerSecret ? { app_secret: listenerSecret } : {}), enabled: listenerEnabled, expected_row_version: listener.row_version }); setListener(value); setListenerSecret(''); setListenerOpen(false); notify('监听机器人已保存'); } catch { setListenerError('保存失败，请检查配置或重新打开后重试'); } finally { setListenerSaving(false); } }}><label>App ID<input required disabled={!listener?.can_manage} value={listenerApp} onChange={e => setListenerApp(e.target.value)}/></label><label>App Secret<input type="password" autoComplete="new-password" disabled={!listener?.can_manage} value={listenerSecret} onChange={e => setListenerSecret(e.target.value)} placeholder={listener?.secret_configured ? '已配置，留空保持不变' : '填写应用密钥'}/></label><label className="rs-inline-check"><input type="checkbox" disabled={!listener?.can_manage} checked={listenerEnabled} onChange={e => setListenerEnabled(e.target.checked)}/>启用监听</label><p className="rs-subtle">所有事件中心共用，仅用于接收群消息，不提供给 Agent。</p>{listenerError && <p role="alert" className="rs-regex-error">{listenerError}</p>}<footer><button type="button" className="secondary" onClick={() => { setListenerOpen(false); setListenerSecret(''); }}>关闭</button>{listener?.can_manage && <button className="primary" disabled={listenerSaving || !listenerApp.trim() || ((!listener.configured || listenerApp.trim() !== listener.app_id) && !listenerSecret)}>{listenerSaving ? '保存中' : '保存'}</button>}</footer></form></Dialog>}

    <aside ref={railRef} className="rs-rail"><header><b>事件中心</b><button type="button" className="rs-icon" aria-label="新建事件中心" onClick={() => { setName(''); setModal('space'); }}><Plus size={17}/></button></header><label className="rs-search"><Search size={14}/><input aria-label="搜索事件中心" placeholder="搜索事件中心" value={search} onChange={e => { setSearch(e.target.value); setSpacePage(1); }}/></label><div className="rs-tree">{filteredSpaces.map(s => <button type="button" key={s.id} className={`rs-space-card ${s.id === spaceId ? 'selected' : ''}`} onClick={() => selectSpace(s.id)}><Rss size={20}/><span><b>{s.name}</b></span><ChevronRight size={14}/></button>)}</div><footer><div className="rs-pagination" aria-label="事件空间分页"><button type="button" className="rs-icon" disabled={spacePage === 1} aria-label="上一页空间" onClick={() => setSpacePage(value => value - 1)}><ChevronDown style={{ transform: 'rotate(90deg)' }} size={14}/></button><span>{spacePage} / {Math.max(1, Math.ceil(spaceTotal / spaceCapacity))}</span><button type="button" className="rs-icon" disabled={spacePage * spaceCapacity >= spaceTotal} aria-label="下一页空间" onClick={() => setSpacePage(value => value + 1)}><ChevronRight size={14}/></button></div><button type="button" className="rs-listener-settings" aria-label="事件中心设置" onClick={() => openSettings()}><Settings size={17}/><span>设置</span></button></footer></aside>

    <main className="rs-main" aria-busy={listLoading}>{connectionError && <p role="alert" className="rs-regex-error">{connectionError}</p>}<header className="rs-head"><div><Rss size={19}/><h2>{space.name || '事件中心'}</h2><span className={`rs-badge ${space.paused ? 'muted' : 'green'}`}>{space.paused ? '已暂停' : '运行中'}</span></div><div><button type="button" className="secondary" disabled={!space.rowVersion} title={space.paused ? '激活时由服务端校验 Agent 配置' : undefined} onClick={async () => { if (!space.rowVersion) return; try { const value = await api.updateResponseSpace(space.id, { name: space.name, expected_row_version: space.rowVersion, status: space.paused ? 'ACTIVE' : 'PAUSED' }); update({ paused: value.status !== 'ACTIVE', rowVersion: value.row_version }); notify(value.status === 'ACTIVE' ? '事件中心已启用' : '已暂停新的分诊与派发，事件继续接收'); } catch { notify('空间状态更新失败；请先配置并保存分诊与处理 Agent'); } }}>{space.paused ? <Play size={14}/> : <Pause size={14}/>} {space.paused ? '启用自动处理' : '暂停自动处理'}</button></div></header>
    {issue ? <section className="rs-content"><div className="rs-detail-heading"><button type="button" className="rs-icon" aria-label="返回问题库" onClick={() => setIssueId(undefined)}><ArrowLeft size={16}/></button><div><small>{issue.id} · {issue.service}</small><h3>{issue.title}</h3></div><span className="rs-badge green">{issue.status}</span></div><div className="rs-facts"><span>严重程度 <b>{issue.severity}</b></span><span>证据版本 <b>v{issue.version}</b></span><span>关联事件 <b>{issue.count}</b></span><span><Folder size={14}/> 独立问题工作区</span></div><h4>处理会话</h4>{issue.bindingId ? <button type="button" className="secondary" onClick={() => openBinding(issue.bindingId!)}>打开处理会话</button> : <div className="rs-empty"><Clock3 size={26}/><b>等待调度</b></div>}{issueWork.some(work => work.state === 'FAILED' || work.state === 'UNKNOWN') && <div className="rs-work-list">{issueWork.filter(work => work.state === 'FAILED' || work.state === 'UNKNOWN').map(work => <div className="rs-work-row" key={work.id}><span><b>{work.state === 'UNKNOWN' ? '结果未知' : '处理失败'}</b><small>{work.last_error_code || `目标关注版本 v${work.target_attention_version}`}</small></span><button type="button" className="secondary" disabled={!issue.recordId || recoveringWork === work.id} onClick={async () => { if (!issue.recordId) return; setRecoveringWork(work.id); try { await api.recoverResponseIssueWork(space.id, issue.recordId, work.id); const page = await api.responseIssueWork(space.id, issue.recordId); setIssueWork(page.items.map(raw => ({ id: String(raw.id), state: String(raw.state), last_error_code: typeof raw.last_error_code === 'string' ? raw.last_error_code : null, target_attention_version: Number(raw.target_attention_version) }))); notify('已重新提交处理任务'); } catch { notify('任务当前不可重派，请核对提交状态或稍后再试'); } finally { setRecoveringWork(undefined); } }}>{recoveringWork === work.id ? '重派中' : '重派'}</button></div>)}</div>}<h4>关联事件</h4><button type="button" className="secondary" onClick={async () => { if (!issue.recordId) return; try { const result = await api.responseIssueEvents(space.id, issue.recordId); setLinkedIssueEvents(result.items);  setEventIssueId(issue.id); setLinkedQuery(''); setLinkedPage(1); setModal('issue-events'); } catch { notify('无法读取关联事件'); } }}>查看关联事件</button>{issue.recordId && <ResponseIssueEvidence key={`${space.id}:${issue.recordId}`} spaceId={space.id} issueId={issue.recordId}/>}</section>
    : <>{tab !== '设置' && <nav className="rs-tabs" aria-label="空间页面">{['事件池', '分诊记录', '问题库'].map(t => <button type="button" className={(tab === t || (tab === '设置' && settingsTab === t)) ? 'active' : ''} key={t} onClick={() => { setTab(t); }}>{t}{t === '问题库' && <span>{space.issues.length}</span>}</button>)}</nav>}<section className={`rs-content ${tab === '设置' ? 'rs-settings-page' : 'rs-list-page'}`}>
    {tab === '设置' && <aside className="rs-settings-sidebar"><button type="button" className="secondary" onClick={() => setTab('事件池')}><ArrowLeft size={14}/>返回事件池</button>{['通用配置', '分诊 Agent', '处理 Agent', '触发器', '监听机器人'].map(section => <button type="button" key={section} className={settingsTab === section ? 'active' : ''} onClick={() => setSettingsTab(section)}>{section}</button>)}</aside>}
    <div ref={listRef} className="rs-settings-body">
    {tab === '设置' && settingsTab === '通用配置' && <div className="rs-settings-form"><label>空间名称<input readOnly value={space.name}/></label><div className="rs-config-line"><span>自动处理</span><span>{space.paused ? '已暂停' : '已启用'}</span></div><div className="rs-config-line"><span>分诊批次</span><span>30 条或最早事件等待 5 秒；每批最多 50 条</span></div><div className="rs-config-line"><span>会话轮换</span><span>按北京时间日切；原生会话结束或配置更新后新建</span></div><div className="rs-config-line"><span>问题调度</span><span>按待评估证据派发，同一问题串行处理</span></div></div>}
    {tab === '设置' && settingsTab === '监听机器人' && <div className="rs-settings-form"><div><h3>监听机器人</h3><p className="rs-subtle">所有事件中心共用，仅用于接收群消息，不提供给 Agent。</p></div><div className="rs-config-line"><span>App ID</span><span>{listener ? listener.app_id || '未配置' : '读取中…'}</span></div><div className="rs-config-line"><span>App Secret</span><span>{listener ? (listener.secret_configured ? '已配置' : '未配置') : '读取中…'}</span></div><div className="rs-config-line"><span>启用监听</span><span>{listener ? (listener.enabled ? '已启用' : '已停用') : '读取中…'}</span></div><button type="button" className="primary" onClick={async () => { try { const value = await api.responseListenerBot(); setListener(value); setListenerApp(value.app_id); setListenerSecret(''); setListenerEnabled(value.enabled || !value.configured); setListenerError(''); setListenerOpen(true); } catch { notify('无法读取监听机器人配置'); } }}><Settings size={14}/>配置监听机器人</button></div>}
    {tab === '问题库' && <><div className="rs-toolbar">{listSearch}<Choice label="问题状态" value={filter} options={['全部状态', 'OPEN', 'INVESTIGATING', 'OBSERVING', 'RESOLVED', 'CLOSED']} onChange={value => { setFilter(value); changeList({ page: 1 }); }}/></div>{space.issues.length ? <div className="rs-table"><div className="rs-table-head"><SortHeader label="问题" field="title" state={listState} onSort={sortList}/><SortHeader label="状态" field="status" state={listState} onSort={sortList}/><SortHeader label="版本" field="evidence_version" state={listState} onSort={sortList}/><span>关联会话</span><span>关联事件</span></div>{pageItems(filteredIssues).map(i => <div role="button" tabIndex={0} className="rs-table-row" key={i.id} onKeyDown={e => { if (e.target === e.currentTarget && e.key === 'Enter') setIssueId(i.id); }} onClick={() => setIssueId(i.id)}><span><b>{i.title}</b></span><span><i className={`rs-dot ${i.status === 'INVESTIGATING' ? 'running' : ''}`}/>{i.status}</span><span className="rs-version"><button type="button" className="rs-version-link" onClick={e => { e.stopPropagation(); setIssueId(i.id); }}><b>v{i.version}</b></button></span><span><button type="button" className="rs-session-link" disabled={!i.bindingId} onClick={e => { e.stopPropagation(); if (i.bindingId) openBinding(i.bindingId); }}>{i.bindingId ? '打开处理会话' : '待调度'}</button></span><span><button type="button" className="rs-session-link" onClick={async e => { e.stopPropagation(); if (!i.recordId) return; try { const result = await api.responseIssueEvents(space.id, i.recordId); setLinkedIssueEvents(result.items);  setEventIssueId(i.id); setLinkedQuery(''); setLinkedPage(1); setModal('issue-events'); } catch { notify('无法读取关联事件'); } }}>{i.count} 条事件</button><ChevronRight size={14}/></span></div>)}{!space.issues.some(i => filter === '全部状态' || i.status === filter) && <p className="rs-subtle">没有符合筛选的问题。</p>}</div> : <div className="rs-empty"><Hexagon size={32}/><b>等待第一个问题</b><p>配置触发器和 Agent 后，群消息将自动分诊并归集到这里。</p></div>}</>}
    {tab === '设置' && settingsTab === '触发器' && <><div className="rs-toolbar">{listSearch}<Choice label="触发器排序" value={listState.sort === 'created_at' ? '创建时间' : '名称'} options={['名称', '创建时间']} onChange={value => changeList({ sort: value === '创建时间' ? 'created_at' : 'name', order: 'desc', page: 1 })}/><button type="button" className="primary" onClick={() => { setName(''); setGroup(''); setHook(''); setPattern(''); setEditingTrigger(undefined); setModal('trigger'); }}><Plus size={14}/>新建触发器</button></div>{pageItems(filteredTriggers).map(t => <div className="rs-trigger" key={t.id}><span className="rs-record-icon"><Webhook size={18}/></span><button type="button" className="rs-trigger-name" onClick={() => { setName(t.name); setGroup(t.group); setHook(t.hook); setPattern(t.pattern); setEditingTrigger(t.id); setModal('trigger'); }}><b>{t.name}</b><small>{t.group}</small><small className="rs-rule-preview">过滤：{t.pattern || '全部消息'}</small></button><span className="rs-badge green">{t.enabled ? '接收中' : '已停用'}</span><button type="button" className="secondary" onClick={async () => { const id = space.id; try { await api.setResponseTriggerEnabled(id, t.id, !t.enabled); setSpaces(current => current.map(item => item.id === id ? { ...item, triggers: item.triggers.map(v => v.id === t.id ? { ...v, enabled: !v.enabled } : v) } : item)); } catch { notify('触发器状态更新失败'); } }}>{t.enabled ? '停用' : '启用'}</button></div>)}{!space.triggers.length && <div className="rs-empty"><Webhook size={30}/><b>尚未添加触发器</b><p>一个空间可接收多个飞书群的消息。</p></div>}</>}
    {tab === '事件池' && <><div className="rs-toolbar">{listSearch}</div>{filteredEvents.length ? <div className="rs-table rs-event-table"><div className="rs-table-head"><span>事件</span><SortHeader label="状态" field="triage_state" state={listState} onSort={sortList}/><SortHeader label="接收时间" field="received_at" state={listState} onSort={sortList}/></div>{pageItems(filteredEvents).map(event => <div role="button" tabIndex={0} className="rs-table-row" key={event.id} onKeyDown={e => { if (e.target === e.currentTarget && e.key === 'Enter') e.currentTarget.click(); }} onClick={async () => { const requestId = ++originalRequestRef.current; const targetSpaceId = space.id; try { const raw = await api.responseOriginalEvent(targetSpaceId, event.id); if (requestId !== originalRequestRef.current || currentSpaceRef.current !== targetSpaceId) return; setOriginalEvent(raw); setOriginalEventSource(event.trigger_name); setEventScope({ spaceId: space.id, eventId: event.id, state: event.triage_state }); setModal('event'); } catch { notify('无法读取原始事件'); } }}><span><b>{event.content}</b><small>触发器：{event.trigger_name} · {event.id}</small></span><span><span className="rs-badge">{event.triage_state}</span></span><span className="rs-time">{event.received_at ? new Date(event.received_at).toLocaleString() : '—'}<ChevronRight size={14}/></span></div>)}</div> : <div className="rs-empty"><Bell size={30}/><b>尚未收到事件</b><p>配置飞书事件订阅和群触发器后，匹配的消息会进入事件池。</p></div>}</>}
    {tab === '分诊记录' && <><div className="rs-toolbar">{listSearch}</div>{triageSessions.length ? <div className="rs-table"><div className="rs-table-head"><SortHeader label="分诊会话" field="business_date" state={listState} onSort={sortList}/><SortHeader label="状态" field="state" state={listState} onSort={sortList}/><span>处理批次</span><span>分诊事件</span><span>关联问题</span></div>{pageItems(filteredTriage).map(record => <div className="rs-table-row" key={String(record.id)}><span><b>{String(record.business_date)} · 分诊 Agent</b><small>会话 {String(record.segment_no)}</small></span><span>{String(record.state)}</span><span>{String(record.batch_count ?? 0)}</span><span>{String(record.event_count ?? 0)}</span><span>{String(record.issue_count ?? 0)}{typeof record.binding_id === 'string' && <button type="button" className="rs-session-link" onClick={() => openBinding(String(record.binding_id))}>打开会话</button>}</span></div>)}</div> : <div className="rs-empty"><Clock3 size={28}/><b>暂无分诊记录</b></div>}</>}
    {['问题库', '触发器', '事件池', '分诊记录'].includes(activeListTab) && <>{listCount === 0 && listState.query && <p className="rs-subtle">没有符合搜索条件的记录。</p>}{pager}</>}
    {spaces.map(item => (['triage', 'handler'] as const).map(role => {
      const visible = item.id === spaceId && tab === '设置' && settingsTab === (role === 'handler' ? '处理 Agent' : '分诊 Agent');
      return <div key={`${item.id}:${role}`} hidden={!visible}><ResponseAgentConfiguration spaceId={item.id} role={role} rowVersion={item.rowVersion} onSaved={rowVersion => setSpaces(current => current.map(value => value.id === item.id ? { ...value, rowVersion } : value))}/></div>;
    }))}
    </div></section></>}
    </main>
    {toast && <div className="rs-toast" role="status"><Check size={15}/>{toast}</div>}
    {modal === 'space' && <Dialog title="新建事件中心" onClose={() => setModal(undefined)}><form onSubmit={async e => { e.preventDefault(); try { const row = await api.createResponseSpace(name.trim()); const created: Space = { id: String(row.id), name: String(row.name), description: '', paused: true, rowVersion: row.row_version, issues: [], triggers: [], triage: agent(''), handler: agent(''), concurrency: '1' }; setSpaces(current => [...current, created]); selectSpace(row.id); setModal(undefined); notify('空间已创建'); } catch { notify('空间创建失败'); } }}><label>空间名称<input required maxLength={80} value={name} onChange={e => setName(e.target.value)} placeholder="例如：基础设施告警"/></label><p className="rs-subtle">事件与问题按空间隔离，处理工作区按问题创建。</p><footer><button type="button" className="secondary" onClick={() => setModal(undefined)}>取消</button><button className="primary" disabled={!name.trim()}>创建空间</button></footer></form></Dialog>}
    {modal === 'trigger' && <Dialog title={editingTrigger ? '编辑触发器' : '新建飞书触发器'} onClose={() => setModal(undefined)}><form onSubmit={async e => { e.preventDefault(); if (regexError || triggerSaving) return; setTriggerSaving(true); try { let secretRef: string | null = space.triggers.find(t => t.id === editingTrigger)?.webhookSecretRef ?? null; if (hook.trim()) secretRef = (await api.createResponseWebhookSecret(space.id, hook.trim())).id; const body = { name: name.trim(), feishu_chat_id: group.trim(), bot_webhook_secret_ref: secretRef, message_pattern: pattern }; if (editingTrigger) await api.updateResponseTrigger(space.id, editingTrigger, body); else await api.createResponseTrigger(space.id, body); const rows = await api.responseTriggers(space.id); update({ triggers: rows.map(t => ({ id: t.id, name: t.name, group: t.feishu_chat_id, hook: '', pattern: t.message_pattern, enabled: t.enabled, webhookSecretRef: t.bot_webhook_secret_ref })) }); setModal(undefined); notify('触发器已保存'); } catch { notify('触发器保存失败；请确认 Webhook Secret 后重试'); } finally { setTriggerSaving(false); } }}><label>触发器名称<input required value={name} onChange={e => setName(e.target.value)} placeholder="例如：基础设施告警群"/></label><label>飞书群 ID<input required value={group} onChange={e => setGroup(e.target.value)} placeholder="oc_…"/></label><label>机器人 Webhook<input type="password" autoComplete="new-password" value={hook} onChange={e => setHook(e.target.value)} placeholder={space.triggers.find(t => t.id === editingTrigger)?.webhookSecretRef ? '已配置，留空保持不变' : 'https://open.feishu.cn/open-apis/bot/v2/hook/…'}/></label><label>消息规则<input spellCheck={false} aria-invalid={Boolean(regexError)} maxLength={1000} value={pattern} onChange={e => setPattern(e.target.value)} placeholder="正则表达式，例如 ERROR|异常|重启"/></label>{regexError && <p className="rs-regex-error" role="alert">{regexError}</p>}<footer><button type="button" className="secondary" onClick={() => setModal(undefined)}>取消</button><button className="primary" disabled={triggerSaving || !name.trim() || !group.trim() || Boolean(regexError)}>{triggerSaving ? '保存中…' : '保存触发器'}</button></footer></form></Dialog>}

    {modal === 'feishu-connection' && <Dialog title="飞书事件订阅" onClose={() => setModal(undefined)}><form onSubmit={async e => { e.preventDefault(); try { const value = await api.saveResponseFeishuConnection(spaceId, { app_id: feishuAppId.trim(), ...(feishuVerificationToken ? { verification_token: feishuVerificationToken } : {}), ...(feishuEncryptKey ? { encrypt_key: feishuEncryptKey } : {}), enabled: feishuEnabled, expected_row_version: feishuConnection.row_version ?? 0 }); setFeishuConnection(value); setFeishuVerificationToken(''); setFeishuEncryptKey(''); setModal(undefined); notify('飞书事件订阅配置已保存'); } catch { notify('飞书连接保存失败，请检查 App ID、凭据和版本号'); } }}><label>飞书应用 App ID<input required value={feishuAppId} onChange={e => setFeishuAppId(e.target.value)} placeholder="cli_…"/></label><label>Verification Token<input type="password" autoComplete="new-password" value={feishuVerificationToken} onChange={e => setFeishuVerificationToken(e.target.value)} placeholder={feishuConnection.verification_configured ? '已配置，留空保持不变' : '飞书事件订阅校验令牌'}/></label><label>Encrypt Key<input type="password" autoComplete="new-password" value={feishuEncryptKey} onChange={e => setFeishuEncryptKey(e.target.value)} placeholder={feishuConnection.encrypt_key_configured ? '已配置，留空保持不变' : '飞书事件加密密钥'}/></label>{callbackUrl && <label>事件回调地址<input readOnly value={callbackUrl}/></label>}<label className="rs-inline-check"><input type="checkbox" checked={feishuEnabled} onChange={e => setFeishuEnabled(e.target.checked)}/>启用事件接收</label><p className="rs-subtle">在飞书开放平台启用 im.message.receive_v1，并将回调地址配置到事件订阅。密钥仅写入，不会再次回显。</p><footer><button type="button" className="secondary" onClick={() => setModal(undefined)}>取消</button><button className="primary" disabled={!feishuAppId.trim() || (!feishuConnection.configured && (!feishuVerificationToken || !feishuEncryptKey))}>保存连接</button></footer></form></Dialog>}
    {modal === 'issue-events' && eventIssueId && <Dialog title="关联事件" onClose={() => setModal(undefined)}><label className="rs-search"><Search size={14}/><input aria-label="搜索关联事件" placeholder="搜索关联事件" value={linkedQuery} onChange={e => { setLinkedQuery(e.target.value); setLinkedPage(1); }}/></label><div className="rs-original-events">{linkedIssueEvents.map(item => <details key={String(item.id)}><summary><span>{String(item.content ?? '')}</span><small>{String(item.source_message_id ?? item.id)} · {String(item.triage_state ?? '')}</small></summary><button type="button" className="secondary" onClick={async () => { const requestId = ++originalRequestRef.current; const targetSpaceId = space.id; try { const raw = await api.responseOriginalEvent(targetSpaceId, String(item.id)); if (requestId !== originalRequestRef.current || currentSpaceRef.current !== targetSpaceId) return; setOriginalEvent(raw); setEventScope(undefined); setOriginalEventSource(space.triggers.find(trigger => trigger.id === String(item.trigger_id))?.name ?? '关联事件'); setModal('event'); } catch { notify('原始事件读取失败'); } }}>查看原始事件</button></details>)}<div className="rs-pagination"><span>共 {linkedTotal} 条</span><button type="button" className="secondary" disabled={linkedEventsLoading || linkedPage <= 1} onClick={() => setLinkedPage(value => value - 1)}>上一页</button><span>{linkedPage} / {Math.max(1, Math.ceil(linkedTotal / 20))}</span><button type="button" className="secondary" disabled={linkedEventsLoading || linkedPage * 20 >= linkedTotal} onClick={() => setLinkedPage(value => value + 1)}>下一页</button></div>{!linkedIssueEvents.length && <p className="rs-subtle">该问题还没有关联事件。</p>}</div></Dialog>}
    {modal === 'event' && originalEvent && <Dialog title="原始事件" onClose={() => { originalRequestRef.current += 1; setModal(undefined); setOriginalEvent(null); setEventScope(undefined); }}><div className="rs-event-detail"><span className="rs-badge">原始消息</span><small>来源：{originalEventSource}</small><pre className="rs-raw-event">{JSON.stringify(originalEvent?.original_payload ?? {}, null, 2)}</pre>{eventScope?.spaceId === spaceId && eventScope.state === 'REVIEW' && <footer><button type="button" className="secondary" disabled={Boolean(retryingEvent)} onClick={async () => { const target = eventScope; setRetryingEvent(target.eventId); try { await api.retryResponseEventTriage(target.spaceId, target.eventId); if (currentSpaceRef.current !== target.spaceId) return; setServerEvents(rows => rows.map(row => row.id === target.eventId ? { ...row, triage_state: 'PENDING' } : row)); setEventScope(current => current?.spaceId === target.spaceId && current.eventId === target.eventId ? { ...current, state: 'PENDING' } : current); notify('已重新排队'); } catch { if (currentSpaceRef.current === target.spaceId) notify('重新分诊失败，请刷新后重试'); } finally { setRetryingEvent(undefined); } }}>{retryingEvent ? '排队中…' : '重新分诊'}</button></footer>}</div></Dialog>}
  </section>;
}
