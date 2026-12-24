import { useCallback, useEffect, useRef, useState, type ReactNode } from 'react';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import {
  ArrowLeft,
  ChevronRight,
  MessagesSquare,
  Pause,
  Play,
  Plus,
  RefreshCw,
  Rss,
  Settings,
  X,
} from 'lucide-react';
import { useEscapeClose } from '../components/useEscapeClose';
import { api } from '../api/client';
import { deploymentBasePath } from '../deploymentPath';
import { ResponseAgentConfiguration } from './ResponseAgentConfiguration';
import { EventTable, Status, type Row } from './EventTable';
import './event-center.css';

const field = (row: Row, key: string) => String(row[key] ?? '');
function timestamp(row: Row, key: string) {
  const date = new Date(field(row, key));
  return isNaN(date.valueOf())
    ? '—'
    : date.toLocaleString('zh-CN', {
        month: '2-digit',
        day: '2-digit',
        hour: '2-digit',
        minute: '2-digit',
        second: '2-digit',
        hour12: false,
      });
}

type Space = Awaited<ReturnType<typeof api.responseSpace>>;
type Navigate = (path: string, replace?: boolean) => void;
const tabs = ['事件池', '问题库', '分诊记录'];
const settings = ['通用配置', '分诊 Agent', '处理 Agent', '触发器', '监听机器人'];
const issueStates = ['OPEN', 'INVESTIGATING', 'OBSERVING', 'RESOLVED', 'CLOSED', 'MERGED'];
const eventColumns: [string, string?][] = [
  ['事件内容'],
  ['触发器'],
  ['接收时间', 'received_at'],
  ['状态', 'triage_state'],
];
const errorText = (error: unknown) => (error instanceof Error ? error.message : '操作失败，请重试');

function Dialog({ title, children, onClose }: { title: string; children: ReactNode; onClose: () => void }) {
  const root = useRef<HTMLDivElement>(null);
  useEscapeClose(onClose);
  useEffect(() => {
    const previous = document.activeElement as HTMLElement;
    root.current?.querySelector<HTMLElement>('input,button')?.focus();
    return () => previous?.focus();
  }, []);
  return (
    <div
      className="rs-backdrop"
      onMouseDown={(e) => {
        if (e.target === e.currentTarget) onClose();
      }}
    >
      <div
        ref={root}
        className="rs-dialog"
        role="dialog"
        aria-modal="true"
        aria-label={title}
        onKeyDown={(e) => {
          if (e.key !== 'Tab') return;
          const items = [
            ...e.currentTarget.querySelectorAll<HTMLElement>('button,input,textarea,[tabindex="0"]'),
          ].filter((el) => !el.hasAttribute('disabled'));
          const first = items[0],
            last = items.at(-1);
          if (e.shiftKey && document.activeElement === first) {
            e.preventDefault();
            last?.focus();
          } else if (!e.shiftKey && document.activeElement === last) {
            e.preventDefault();
            first?.focus();
          }
        }}
      >
        <header>
          <h3>{title}</h3>
          <button type="button" className="rs-icon" aria-label="关闭" onClick={onClose}>
            <X size={17} />
          </button>
        </header>
        {children}
      </div>
    </div>
  );
}

export function ResponseSpacesPage({
  onNavigate,
  routeSpaceId,
}: {
  onNavigate: Navigate;
  routeSpaceId?: string;
}) {
  const cache = useQueryClient();
  const [first, setFirst] = useState<Space>();
  const [creating, setCreating] = useState(false);
  const [name, setName] = useState('');
  const [error, setError] = useState('');
  const [tab, setTab] = useState('事件池');
  const [pending, setPending] = useState(false);
  const id = routeSpaceId || first?.id;
  const selected = useQuery({
    queryKey: ['event-center', 'space', id],
    queryFn: () => api.responseSpace(id!),
    enabled: !!id && first?.id !== id,
    retry: false,
  });
  const space = id === first?.id ? first : selected.data;
  const loaded = useCallback((rows: Row[]) => {
    setFirst((prev) =>
      prev
        ? ((rows.find((item) => item.id === prev.id) as Space | undefined) ?? prev)
        : (rows[0] as Space | undefined),
    );
  }, []);
  function select(item: Space) {
    cache.setQueryData(['event-center', 'space', item.id], item);
    setTab('事件池');
    onNavigate('/event-center/' + encodeURIComponent(item.id));
  }
  function update(item: Space) {
    if (first?.id === item.id) setFirst(item);
    cache.setQueryData(['event-center', 'space', item.id], item);
    void cache.invalidateQueries({ queryKey: ['event-center', { resource: 'spaces' }] });
  }
  return (
    <section className="rs-page">
      <aside className="rs-rail">
        <header>
          事件中心
          <button
            className="rs-icon"
            aria-label="新建事件中心"
            onClick={() => {
              setCreating(true);
              setName('');
              setError('');
            }}
          >
            <Plus size={18} />
          </button>
        </header>
        <EventTable
          resource="spaces"
          name="事件中心"
          onLoaded={loaded}
          render={(item) => (
            <button aria-current={id === item.id} onClick={() => select(item as Space)}>
              <i data-active={item.status === 'ACTIVE'} />
              <span>{field(item, 'name')}</span>
              {id === item.id && <ChevronRight size={14} />}
            </button>
          )}
        />
        <footer>
          <button
            aria-label="事件中心设置"
            aria-pressed={settings.includes(tab)}
            disabled={!space}
            onClick={() => setTab('通用配置')}
          >
            <Settings size={16} />
            设置
          </button>
        </footer>
      </aside>
      {space ? (
        <Center
          key={space.id}
          space={space}
          update={update}
          tab={tab}
          choose={setTab}
          navigate={onNavigate}
        />
      ) : (
        <div className="rs-empty">
          <Rss size={24} />
          {selected.error ? '无法打开事件中心' : id ? '加载中…' : '选择或新建事件中心'}
          <button
            className="secondary"
            onClick={() => {
              setCreating(true);
              setName('');
              setError('');
            }}
          >
            新建事件中心
          </button>
        </div>
      )}
      {creating && (
        <Dialog title="新建事件中心" onClose={() => setCreating(false)}>
          <form
            onSubmit={async (e) => {
              e.preventDefault();
              setPending(true);
              try {
                const item = (await api.createResponseSpace(name.trim())) as Space;
                update(item);
                select(item);
                setTab('通用配置');
                setCreating(false);
              } catch (error) {
                setError(errorText(error));
              } finally {
                setPending(false);
              }
            }}
          >
            <label>
              名称
              <input
                required
                maxLength={120}
                value={name}
                onChange={(e) => setName(e.target.value)}
                placeholder="例如 基础设施告警"
              />
            </label>
            {error && <p role="alert">{error}</p>}
            <footer>
              <button type="button" className="secondary" onClick={() => setCreating(false)}>
                取消
              </button>
              <button className="primary" disabled={pending || !name.trim()}>
                创建
              </button>
            </footer>
          </form>
        </Dialog>
      )}
    </section>
  );
}

function Center({
  space,
  update,
  tab,
  choose,
  navigate,
}: {
  space: Space;
  update: (space: Space) => void;
  tab: string;
  choose: (tab: string) => void;
  navigate: Navigate;
}) {
  const spaceId = space.id;
  const cache = useQueryClient();
  const isSettings = settings.includes(tab);
  const active = space.status === 'ACTIVE';
  const [issue, setIssue] = useState<Row>();
  const [linked, setLinked] = useState<Row>();
  const [evidence, setEvidence] = useState<Row>();
  const [original, setOriginal] = useState<{ event: Row; data: Row }>();
  const [detail, setDetail] = useState('证据链');
  const [visited, setVisited] = useState<string[]>([]);
  const [title, setTitle] = useState(space.name);
  const request = useRef(0);
  const [toast, notify] = useState('');
  const [busy, setBusy] = useState(false);
  const [editing, setEditing] = useState<Row>();
  const [modal, setModal] = useState<'trigger' | 'feishu-connection'>();
  const [name, setName] = useState('');
  const [group, setGroup] = useState('');
  const [hook, setHook] = useState('');
  const [pattern, setPattern] = useState('');
  const [triggerSaving, setTriggerSaving] = useState(false);
  const [regexError, setRegexError] = useState('');
  const editingTrigger = editing && field(editing, 'id');
  const [listenerOpen, setListenerOpen] = useState(false);
  const [listener, setListener] = useState<Awaited<ReturnType<typeof api.responseListenerBot>>>();
  const [listenerApp, setListenerApp] = useState('');
  const [listenerSecret, setListenerSecret] = useState('');
  const [listenerEnabled, setListenerEnabled] = useState(true);
  const [listenerSaving, setListenerSaving] = useState(false);
  const [listenerError, setListenerError] = useState('');

  const [feishuConnection, setFeishuConnection] = useState<{
    configured: boolean;
    id?: string;
    app_id?: string;
    enabled?: boolean;
    row_version?: number;
    callback_path?: string;
    verification_configured?: boolean;
    encrypt_key_configured?: boolean;
  }>({ configured: false });
  const [feishuAppId, setFeishuAppId] = useState('');
  const [feishuVerificationToken, setFeishuVerificationToken] = useState('');
  const [feishuEncryptKey, setFeishuEncryptKey] = useState('');
  const [feishuEnabled, setFeishuEnabled] = useState(true);

  const apiOrigin = import.meta.env.VITE_API_BASE_URL || `${window.location.origin}${deploymentBasePath}`;
  const callbackUrl = feishuConnection.callback_path
    ? `${apiOrigin.replace(/\/$/, '')}${feishuConnection.callback_path}`
    : '';
  useEffect(() => {
    if (!toast) return;
    const id = window.setTimeout(() => notify(''), 3500);
    return () => window.clearTimeout(id);
  }, [toast]);

  useEffect(() => {
    setVisited((old) => (old.includes(tab) ? old : [...old, tab]));
    request.current++;
  }, [tab]);
  useEffect(() => {
    try {
      new RegExp(pattern);
      setRegexError('');
    } catch {
      setRegexError('正则表达式格式不正确');
    }
  }, [pattern]);
  useEffect(() => {
    if (tab !== '监听机器人') return;
    let live = true;
    void api
      .responseListenerBot()
      .then((value) => {
        if (live) {
          setListener(value);
          setListenerApp(value.app_id);
          setListenerEnabled(value.enabled || !value.configured);
        }
      })
      .catch(() => {
        if (live) notify('无法读取监听机器人');
      });
    return () => {
      live = false;
    };
  }, [tab]);
  const refresh = () => void cache.invalidateQueries({ queryKey: ['event-center'] });
  async function run(action: () => Promise<void>) {
    if (busy) return;
    setBusy(true);
    try {
      await action();
      refresh();
    } catch (error) {
      notify(errorText(error));
    } finally {
      setBusy(false);
    }
  }
  const openBinding = (binding: string) =>
    navigate(
      '/event-center/' + encodeURIComponent(spaceId) + '/conversations/' + encodeURIComponent(binding),
    );
  function openIssue(row: Row) {
    setDetail('证据链');
    setIssue(row);
    setOriginal(undefined);
    setLinked(undefined);
    setEvidence(undefined);
    choose('问题库');
  }
  async function showEvent(event: Row) {
    const seq = ++request.current;
    try {
      const data = await api.responseOriginalEvent(spaceId, field(event, 'id'));
      if (request.current === seq) setOriginal({ event, data });
    } catch (error) {
      if (request.current === seq) notify(errorText(error));
    }
  }
  const eventRow = (row: Row) => (
    <button className="rs-row" onClick={() => void showEvent(row)}>
      <strong title={field(row, 'content')}>
        {field(row, 'content') || field(row, 'source_message_id')}
      </strong>
      <span>{field(row, 'trigger_name') || '—'}</span>
      <time>{timestamp(row, 'received_at')}</time>
      <Status value={field(row, 'triage_state')} />
    </button>
  );
  const decision = original?.event.triage_decision_json as Row | undefined;
  const changeSpace = (name: string, status: Space['status']) =>
    run(async () => {
      const next = await api.updateResponseSpace(spaceId, {
        name,
        status,
        expected_row_version: space.row_version,
      });
      update(next);
      setTitle(next.name);
      notify('已保存');
    });
  function editTrigger(row?: Row) {
    setEditing(row);
    setName(String(row?.name ?? ''));
    setGroup(String(row?.feishu_chat_id ?? ''));
    setHook('');
    setPattern(String(row?.message_pattern ?? ''));
    setModal('trigger');
  }
  const visibleIssue = issue && tab === '问题库' ? issue : undefined;
  const keep = (key: string) => tab === key || visited.includes(key);
  const panels = visibleIssue ? ['证据链', '处理记录'] : isSettings ? settings : tabs;
  const current = visibleIssue ? detail : tab;
  return (
    <main className="rs-main">
      <header className="rs-head">
        {visibleIssue || isSettings ? (
          <button className="rs-back" onClick={() => (visibleIssue ? setIssue(undefined) : choose('事件池'))}>
            <ArrowLeft size={15} />
            {visibleIssue ? '返回问题库' : '返回事件池'}
          </button>
        ) : (
          <Rss size={17} />
        )}
        <h2>{visibleIssue ? field(visibleIssue, 'title') : space.name}</h2>
        {visibleIssue ? (
          <>
            <Status value={field(visibleIssue, 'status')} />
            <span className="rs-flex" />
            <button className="secondary" onClick={() => setLinked(visibleIssue)}>
              关联事件
            </button>
            {Boolean(visibleIssue.primary_binding_id) && (
              <button
                className="primary"
                onClick={() => openBinding(field(visibleIssue, 'primary_binding_id'))}
              >
                处理会话
              </button>
            )}
          </>
        ) : (
          <>
            <span className="rs-status" data-state={space.status}>
              {active ? '运行中' : space.status === 'PAUSED' ? '已暂停' : '已归档'}
            </span>
            <span className="rs-flex" />
            <button className="rs-icon" aria-label="刷新" onClick={refresh}>
              <RefreshCw size={15} />
            </button>
            <button
              className="secondary"
              disabled={busy || space.status === 'ARCHIVED'}
              onClick={() => void changeSpace(space.name, active ? 'PAUSED' : 'ACTIVE')}
            >
              {active ? <Pause size={13} /> : <Play size={13} />}
              {active ? '暂停自动处理' : '启用自动处理'}
            </button>
          </>
        )}
      </header>
      <nav className="rs-tabs">
        {panels.map((key) => (
          <button
            key={key}
            aria-pressed={key === current}
            onClick={() => (visibleIssue ? setDetail(key) : choose(key))}
          >
            {key}
          </button>
        ))}
      </nav>
      {keep('事件池') && (
        <div className="rs-panel" hidden={current !== '事件池'}>
          <EventTable
            resource="events"
            name="事件池"
            spaceId={spaceId}
            columns={eventColumns}
            defaultSort="received_at"
            statuses={['PENDING', 'CLAIMED', 'REVIEW', 'DECIDED', 'RETRY']}
            render={eventRow}
          />
        </div>
      )}
      {keep('问题库') && (
        <div className="rs-panel" hidden={current !== '问题库'}>
          <EventTable
            resource="issues"
            name="问题库"
            spaceId={spaceId}
            columns={[
              ['编号', 'issue_number'],
              ['问题', 'title'],
              ['服务'],
              ['状态', 'status'],
              ['关联事件'],
              ['会话'],
            ]}
            statuses={issueStates}
            defaultSort="issue_number"
            render={(row) => (
              <>
                <button className="rs-row" onClick={() => openIssue(row)}>
                  <span>#{field(row, 'issue_number')}</span>
                  <strong>{field(row, 'title')}</strong>
                  <span>{field(row, 'service_key') || '—'}</span>
                  <Status value={field(row, 'status')} />
                </button>
                <button className="rs-link" onClick={() => setLinked(row)}>
                  {Number(row.event_count ?? 0)} 条事件
                </button>
                {row.primary_binding_id ? (
                  <button
                    className="rs-link"
                    aria-label="处理会话"
                    onClick={() => openBinding(field(row, 'primary_binding_id'))}
                  >
                    <MessagesSquare size={16} />
                  </button>
                ) : (
                  <span>—</span>
                )}
              </>
            )}
          />
        </div>
      )}
      {keep('分诊记录') && (
        <div className="rs-panel" hidden={current !== '分诊记录'}>
          <EventTable
            resource="triage"
            name="分诊记录"
            spaceId={spaceId}
            columns={[
              ['分诊日期', 'business_date'],
              ['会话', 'segment_no'],
              ['批次'],
              ['事件'],
              ['问题'],
              ['状态', 'state'],
              ['操作'],
            ]}
            render={(row) => (
              <button
                className="rs-row"
                disabled={!row.binding_id}
                onClick={() => openBinding(field(row, 'binding_id'))}
              >
                <strong>{field(row, 'business_date')}</strong>
                <span>第 {field(row, 'segment_no')} 段</span>
                <span>{Number(row.batch_count ?? 0)}</span>
                <span>{Number(row.event_count ?? 0)}</span>
                <span>{Number(row.issue_count ?? 0)}</span>
                <Status value={field(row, 'state')} />
                <span className="rs-link">{row.binding_id ? '打开会话' : '—'}</span>
              </button>
            )}
          />
        </div>
      )}
      {visibleIssue && (
        <>
          <div className="rs-panel" hidden={detail !== '证据链'}>
            <EventTable
              resource="evidence"
              name="证据链"
              spaceId={spaceId}
              issueId={field(visibleIssue, 'id')}
              columns={[['版本', 'version'], ['证据'], ['变更'], ['时间', 'created_at']]}
              defaultSort="version"
              render={(row) => (
                <button className="rs-row" onClick={() => setEvidence(row)}>
                  <span>v{field(row, 'version')}</span>
                  <strong>{field(row, 'title')}</strong>
                  <span>{field(row, 'change_kind')}</span>
                  <time>{timestamp(row, 'created_at')}</time>
                </button>
              )}
            />
          </div>
          <div className="rs-panel" hidden={detail !== '处理记录'}>
            <EventTable
              resource="work"
              name="处理记录"
              spaceId={spaceId}
              issueId={field(visibleIssue, 'id')}
              columns={[
                ['派发时间', 'created_at'],
                ['目标版本', 'target_attention_version'],
                ['状态', 'state'],
                ['异常'],
                ['操作'],
              ]}
              render={(row) => (
                <>
                  <time>{timestamp(row, 'created_at')}</time>
                  <span>v{field(row, 'target_attention_version')}</span>
                  <Status value={field(row, 'state')} />
                  <span>{field(row, 'last_error_code') || '—'}</span>
                  {['FAILED', 'UNKNOWN'].includes(field(row, 'state')) && (
                    <button
                      className="rs-link"
                      disabled={busy}
                      onClick={() =>
                        void run(async () => {
                          await api.recoverResponseIssueWork(
                            spaceId,
                            field(visibleIssue, 'id'),
                            field(row, 'id'),
                          );
                          notify('已重派');
                        })
                      }
                    >
                      重派
                    </button>
                  )}
                </>
              )}
            />
          </div>
        </>
      )}

      {current === '通用配置' && (
        <div className="rs-settings">
          <form
            className="rs-settings-form"
            onSubmit={(e) => {
              e.preventDefault();
              void changeSpace(title.trim(), space.status);
            }}
          >
            <label>
              事件中心名称
              <input value={title} maxLength={120} required onChange={(e) => setTitle(e.target.value)} />
            </label>
            <footer>
              <button className="primary" disabled={busy || !title.trim() || title.trim() === space.name}>
                保存
              </button>
            </footer>
            <div className="rs-summary">
              <span>分诊批次</span>满 30 条或等待 5 秒，每批最多 50 条
            </div>
            <div className="rs-summary">
              <span>会话轮换</span>北京时间每日切换
            </div>
            <div className="rs-summary">
              <span>处理顺序</span>同一问题按顺序处理
            </div>
          </form>
        </div>
      )}
      {(['triage', 'handler'] as const).map((role) => {
        const key = role === 'triage' ? '分诊 Agent' : '处理 Agent';
        return (
          keep(key) && (
            <div key={role} className="rs-settings" hidden={current !== key}>
              <ResponseAgentConfiguration
                spaceId={spaceId}
                role={role}
                rowVersion={space.row_version}
                onSaved={(row_version) => update({ ...space, row_version })}
              />
            </div>
          )
        );
      })}
      {current === '监听机器人' && (
        <div className="rs-settings">
          <div className="rs-settings-form">
            <div className="rs-summary">
              <span>飞书应用</span>
              {listener?.app_id || '未配置'}
            </div>
            <div className="rs-summary">
              <span>监听状态</span>
              {listener?.enabled ? '已启用' : '未启用'}
            </div>
            <footer>
              <button
                className="secondary"
                disabled={!listener}
                onClick={() => {
                  if (listener) {
                    setListenerApp(listener.app_id);
                    setListenerEnabled(listener.enabled || !listener.configured);
                  }
                  setListenerError('');
                  setListenerSecret('');
                  setListenerOpen(true);
                }}
              >
                配置监听机器人
              </button>
            </footer>
          </div>
        </div>
      )}
      {keep('触发器') && (
        <div className="rs-panel" hidden={current !== '触发器'}>
          <EventTable
            resource="triggers"
            name="触发器"
            spaceId={spaceId}
            columns={[['触发器', 'name'], ['飞书群 ID'], ['消息规则'], ['状态', 'enabled'], ['操作']]}
            controls={
              <>
                <button className="primary" onClick={() => editTrigger()}>
                  <Plus size={14} />
                  新建触发器
                </button>
                <button
                  className="secondary"
                  disabled={busy}
                  onClick={() =>
                    void run(async () => {
                      const info = await api.responseFeishuConnection(spaceId);
                      setFeishuConnection(info);
                      setFeishuAppId(info.app_id ?? '');
                      setFeishuVerificationToken('');
                      setFeishuEncryptKey('');
                      setFeishuEnabled(info.enabled ?? true);
                      setModal('feishu-connection');
                    })
                  }
                >
                  飞书事件订阅
                </button>
                <span className="rs-flex" />
              </>
            }
            render={(row) => (
              <>
                <button className="rs-row" onClick={() => editTrigger(row)}>
                  <strong>{field(row, 'name')}</strong>
                  <span>{field(row, 'feishu_chat_id')}</span>
                  <span>{field(row, 'message_pattern') || '全部消息'}</span>
                  <span>{row.enabled ? '已启用' : '已停用'}</span>
                </button>
                <button
                  disabled={busy}
                  className="rs-link"
                  onClick={() =>
                    void run(async () => {
                      await api.setResponseTriggerEnabled(spaceId, field(row, 'id'), !row.enabled);
                    })
                  }
                >
                  {row.enabled ? '停用' : '启用'}
                </button>
              </>
            )}
          />
        </div>
      )}
      {linked && !original && (
        <Dialog
          title="关联事件"
          onClose={() => {
            request.current++;
            setLinked(undefined);
          }}
        >
          <EventTable
            resource="linked-events"
            name="关联事件"
            issueId={field(linked, 'id')}
            spaceId={spaceId}
            columns={eventColumns}
            defaultSort="received_at"
            render={eventRow}
          />
        </Dialog>
      )}
      {evidence && !original && (
        <Dialog
          title={field(evidence, 'title')}
          onClose={() => {
            request.current++;
            setEvidence(undefined);
          }}
        >
          <pre className="rs-raw-event">{JSON.stringify(evidence.detail_json, null, 2)}</pre>
          {Boolean(evidence.source_event_id) && (
            <footer>
              <button className="secondary" onClick={() => void showEvent({ id: evidence.source_event_id })}>
                查看原始事件
              </button>
            </footer>
          )}
        </Dialog>
      )}
      {original && (
        <Dialog
          title="原始事件"
          onClose={() => {
            request.current++;
            setOriginal(undefined);
          }}
        >
          <div className="rs-event-detail">
            <div className="rs-meta">
              {field(original.event, 'trigger_name')} {timestamp(original.event, 'received_at')}
              {!!original.event.triage_state && <Status value={field(original.event, 'triage_state')} />}
            </div>
            <p>{field(original.event, 'content')}</p>
            {Boolean(decision?.reason) && <p className="rs-current">{String(decision?.reason)}</p>}
            <pre className="rs-raw-event">
              {JSON.stringify(original.data.original_payload ?? {}, null, 2)}
            </pre>
            <footer>
              {Boolean(decision?.binding_id) && (
                <button className="secondary" onClick={() => openBinding(String(decision?.binding_id))}>
                  分诊会话
                </button>
              )}
              {Boolean(decision?.issue_id) && (
                <button
                  className="secondary"
                  onClick={() =>
                    void run(async () =>
                      openIssue(await api.responseIssue(spaceId, String(decision?.issue_id))),
                    )
                  }
                >
                  关联问题
                </button>
              )}
              {original.event.triage_state === 'REVIEW' && (
                <button
                  className="primary"
                  disabled={busy}
                  onClick={() =>
                    void run(async () => {
                      await api.retryResponseEventTriage(spaceId, field(original.event, 'id'));
                      setOriginal((prev) =>
                        prev === original
                          ? { ...original, event: { ...original.event, triage_state: 'PENDING' } }
                          : prev,
                      );
                      notify('已重新排队');
                    })
                  }
                >
                  重新分诊
                </button>
              )}
            </footer>
          </div>
        </Dialog>
      )}

      {listenerOpen && (
        <Dialog
          title="监听机器人"
          onClose={() => {
            setListenerOpen(false);
            setListenerSecret('');
          }}
        >
          <form
            onSubmit={async (e) => {
              e.preventDefault();
              if (!listener || listenerSaving) return;
              setListenerSaving(true);
              setListenerError('');
              try {
                const value = await api.saveResponseListenerBot({
                  app_id: listenerApp.trim(),
                  ...(listenerSecret ? { app_secret: listenerSecret } : {}),
                  enabled: listenerEnabled,
                  expected_row_version: listener.row_version,
                });
                setListener(value);
                setListenerSecret('');
                setListenerOpen(false);
                notify('监听机器人已保存');
              } catch {
                setListenerError('保存失败，请检查配置或重新打开后重试');
              } finally {
                setListenerSaving(false);
              }
            }}
          >
            <label>
              App ID
              <input
                required
                disabled={!listener?.can_manage}
                value={listenerApp}
                onChange={(e) => setListenerApp(e.target.value)}
              />
            </label>
            <label>
              App Secret
              <input
                type="password"
                autoComplete="new-password"
                disabled={!listener?.can_manage}
                value={listenerSecret}
                onChange={(e) => setListenerSecret(e.target.value)}
                placeholder={listener?.secret_configured ? '已配置，留空保持不变' : '填写应用密钥'}
              />
            </label>
            <label className="rs-inline-check">
              <input
                type="checkbox"
                disabled={!listener?.can_manage}
                checked={listenerEnabled}
                onChange={(e) => setListenerEnabled(e.target.checked)}
              />
              启用监听
            </label>
            {listenerError && (
              <p role="alert" className="rs-regex-error">
                {listenerError}
              </p>
            )}
            <footer>
              <button
                type="button"
                className="secondary"
                onClick={() => {
                  setListenerOpen(false);
                  setListenerSecret('');
                }}
              >
                关闭
              </button>
              {listener?.can_manage && (
                <button
                  className="primary"
                  disabled={
                    listenerSaving ||
                    !listenerApp.trim() ||
                    ((!listener.configured || listenerApp.trim() !== listener.app_id) && !listenerSecret)
                  }
                >
                  {listenerSaving ? '保存中' : '保存'}
                </button>
              )}
            </footer>
          </form>
        </Dialog>
      )}
      {modal === 'trigger' && (
        <Dialog title={editingTrigger ? '编辑触发器' : '新建飞书触发器'} onClose={() => setModal(undefined)}>
          <form
            onSubmit={async (e) => {
              e.preventDefault();
              if (regexError || triggerSaving) return;
              setTriggerSaving(true);
              try {
                let secretRef: string | null =
                  (editing?.bot_webhook_secret_ref as string | undefined) ?? null;
                if (hook.trim())
                  secretRef = (await api.createResponseWebhookSecret(space.id, hook.trim())).id;
                const body = {
                  name: name.trim(),
                  feishu_chat_id: group.trim(),
                  bot_webhook_secret_ref: secretRef,
                  message_pattern: pattern,
                };
                if (editingTrigger) await api.updateResponseTrigger(space.id, editingTrigger, body);
                else await api.createResponseTrigger(space.id, body);
                refresh();
                setHook('');
                setModal(undefined);
                notify('触发器已保存');
              } catch {
                notify('触发器保存失败，请检查群 ID 和 Webhook');
              } finally {
                setTriggerSaving(false);
              }
            }}
          >
            <label>
              触发器名称
              <input
                required
                value={name}
                onChange={(e) => setName(e.target.value)}
                placeholder="例如：基础设施告警群"
              />
            </label>
            <label>
              飞书群 ID
              <input required value={group} onChange={(e) => setGroup(e.target.value)} placeholder="oc_…" />
            </label>
            <label>
              机器人 Webhook
              <input
                type="password"
                autoComplete="new-password"
                value={hook}
                onChange={(e) => setHook(e.target.value)}
                placeholder={
                  (editing?.bot_webhook_secret_ref as string | undefined)
                    ? '已配置，留空保持不变'
                    : 'https://open.feishu.cn/open-apis/bot/v2/hook/…'
                }
              />
            </label>
            <label>
              消息规则
              <input
                spellCheck={false}
                aria-invalid={Boolean(regexError)}
                maxLength={1000}
                value={pattern}
                onChange={(e) => setPattern(e.target.value)}
                placeholder="正则表达式，例如 ERROR|异常|重启"
              />
            </label>
            {regexError && (
              <p className="rs-regex-error" role="alert">
                {regexError}
              </p>
            )}
            <footer>
              <button type="button" className="secondary" onClick={() => setModal(undefined)}>
                取消
              </button>
              <button
                className="primary"
                disabled={triggerSaving || !name.trim() || !group.trim() || Boolean(regexError)}
              >
                {triggerSaving ? '保存中…' : '保存触发器'}
              </button>
            </footer>
          </form>
        </Dialog>
      )}
      {modal === 'feishu-connection' && (
        <Dialog title="飞书事件订阅" onClose={() => setModal(undefined)}>
          <form
            onSubmit={async (e) => {
              e.preventDefault();
              try {
                const value = await api.saveResponseFeishuConnection(spaceId, {
                  app_id: feishuAppId.trim(),
                  ...(feishuVerificationToken ? { verification_token: feishuVerificationToken } : {}),
                  ...(feishuEncryptKey ? { encrypt_key: feishuEncryptKey } : {}),
                  enabled: feishuEnabled,
                  expected_row_version: feishuConnection.row_version ?? 0,
                });
                setFeishuConnection(value);
                setFeishuVerificationToken('');
                setFeishuEncryptKey('');
                setModal(undefined);
                notify('飞书事件订阅配置已保存');
              } catch {
                notify('飞书连接保存失败，请检查 App ID、凭据和版本号');
              }
            }}
          >
            <label>
              飞书应用 App ID
              <input
                required
                value={feishuAppId}
                onChange={(e) => setFeishuAppId(e.target.value)}
                placeholder="cli_…"
              />
            </label>
            <label>
              Verification Token
              <input
                type="password"
                autoComplete="new-password"
                value={feishuVerificationToken}
                onChange={(e) => setFeishuVerificationToken(e.target.value)}
                placeholder={
                  feishuConnection.verification_configured ? '已配置，留空保持不变' : '飞书事件订阅校验令牌'
                }
              />
            </label>
            <label>
              Encrypt Key
              <input
                type="password"
                autoComplete="new-password"
                value={feishuEncryptKey}
                onChange={(e) => setFeishuEncryptKey(e.target.value)}
                placeholder={
                  feishuConnection.encrypt_key_configured ? '已配置，留空保持不变' : '飞书事件加密密钥'
                }
              />
            </label>
            {callbackUrl && (
              <label>
                事件回调地址
                <input readOnly value={callbackUrl} />
              </label>
            )}
            <label className="rs-inline-check">
              <input
                type="checkbox"
                checked={feishuEnabled}
                onChange={(e) => setFeishuEnabled(e.target.checked)}
              />
              启用事件接收
            </label>
            <footer>
              <button type="button" className="secondary" onClick={() => setModal(undefined)}>
                取消
              </button>
              <button
                className="primary"
                disabled={
                  !feishuAppId.trim() ||
                  (!feishuConnection.configured &&
                    Boolean(feishuVerificationToken) !== Boolean(feishuEncryptKey))
                }
              >
                保存连接
              </button>
            </footer>
          </form>
        </Dialog>
      )}
      {toast && (
        <div className="rs-toast" role="status">
          {toast}
        </div>
      )}
    </main>
  );
}
