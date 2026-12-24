import { useEffect, useLayoutEffect, useRef, useState, type ReactNode } from 'react';
import { useQuery } from '@tanstack/react-query';
import { ArrowDown, ArrowUp, ChevronLeft, ChevronRight, Inbox, Search } from 'lucide-react';
import { LaunchOptionMenu } from '../components/LaunchOptionMenu';
import { api } from '../api/client';

export type Row = Record<string, unknown>;
const states: Record<string, string> = {
  PENDING: '待分诊',
  CLAIMED: '分诊中',
  REVIEW: '待复核',
  DECIDED: '已分诊',
  IGNORED: '已忽略',
  RETRY: '待重试',
  OPEN: '待处理',
  INVESTIGATING: '排查中',
  OBSERVING: '观察中',
  RESOLVED: '已解决',
  CLOSED: '已关闭',
  MERGED: '已合并',
  ACTIVE: '进行中',
  WAITING: '等待中',
  SEALED: '已结束',
  DISPATCHING: '派发中',
  RUNNING: '处理中',
  FAILED: '失败',
  UNKNOWN: '待确认',
  SUCCEEDED: '已完成',
  CANCELLED: '已取消',
  PAUSED: '已暂停',
  ARCHIVED: '已归档',
};
export function Status({ value }: { value: string }) {
  return (
    <span className="rs-status" data-state={value}>
      {states[value] ?? value}
    </span>
  );
}
type Page = { page: number; query: string; status: string; sort: string; order: 'asc' | 'desc' };
type ListProps = {
  resource: string;
  name: string;
  spaceId?: string;
  issueId?: string;
  controls?: ReactNode;
  columns?: [string, string?][];
  statuses?: string[];
  onLoaded?: (rows: Row[]) => void;
  render: (row: Row) => ReactNode;
  defaultSort?: string;
};

export function EventTable({
  resource,
  name,
  spaceId,
  issueId,
  controls,
  columns,
  statuses,
  onLoaded,
  render,
  defaultSort = '',
}: ListProps) {
  const rail = resource === 'spaces';
  const viewport = useRef<HTMLDivElement>(null);
  const [limit, setLimit] = useState(0);
  const [view, setView] = useState<Page>({
    page: 1,
    query: '',
    status: '',
    sort: defaultSort,
    order: 'desc',
  });
  const [search, setSearch] = useState('');
  useEffect(() => {
    if (search === view.query) return;
    const timer = window.setTimeout(() => setView((old) => ({ ...old, query: search, page: 1 })), 200);
    return () => window.clearTimeout(timer);
  }, [search, view.query]);
  useLayoutEffect(() => {
    const element = viewport.current!;
    const measure = () => {
      if (element.clientHeight)
        setLimit(Math.min(100, Math.max(1, Math.floor(element.clientHeight / (rail ? 42 : 48)))));
    };
    measure();
    const observer = new ResizeObserver(measure);
    observer.observe(element);
    return () => observer.disconnect();
  }, [rail]);
  const params = {
    resource,
    space_id: spaceId,
    issue_id: issueId,
    query: view.query,
    status: view.status,
    order: view.order,
    sort: view.sort,
    offset: (view.page - 1) * limit,
    limit,
  };
  const list = useQuery({
    queryKey: ['event-center', params],
    queryFn: () => api.responseListPage(params),
    enabled: limit > 0,
    retry: false,
  });
  useEffect(() => {
    if (list.data) onLoaded?.(list.data.items);
  }, [list.data, onLoaded]);
  const total = list.data?.total ?? 0;
  const pages = Math.max(1, Math.ceil(total / (limit || 1)));
  useEffect(() => {
    if (list.data && view.page > pages) setView((old) => ({ ...old, page: pages }));
  }, [list.data, pages, view.page]);
  return (
    <section className="rs-list" data-resource={resource}>
      <div className="rs-controls">
        {controls}
        {statuses && (
          <LaunchOptionMenu
            label={name + '状态'}
            value={view.status}
            options={['', ...statuses].map((value) => ({ value, label: states[value] ?? '全部状态' }))}
            onChange={(status) => setView({ ...view, status, page: 1 })}
          />
        )}
        <label className="rs-search">
          <Search size={14} />
          <input
            type="text"
            aria-label={'搜索' + name}
            placeholder={'搜索' + name}
            value={search}
            maxLength={200}
            onChange={(e) => setSearch(e.target.value)}
          />
        </label>
      </div>
      {columns && (
        <div className="rs-columns">
          {columns.map(([title, key]) =>
            key ? (
              <button
                key={key}
                onClick={() =>
                  setView({
                    ...view,
                    page: 1,
                    sort: key,
                    order: view.sort === key && view.order === 'desc' ? 'asc' : 'desc',
                  })
                }
              >
                {title}
                {key === view.sort &&
                  (view.order === 'asc' ? <ArrowUp size={12} /> : <ArrowDown size={12} />)}
              </button>
            ) : (
              <span key={title}>{title}</span>
            ),
          )}
        </div>
      )}
      <div ref={viewport} className="rs-rows" aria-busy={list.isFetching}>
        {list.error ? (
          <div className="rs-empty">
            读取失败
            <button className="secondary" onClick={() => void list.refetch()}>
              重试
            </button>
          </div>
        ) : list.data?.items.length ? (
          list.data.items.map((row) => (
            <div className={rail ? 'rs-entry' : 'rs-table-row'} key={String(row.id)}>
              {render(row)}
            </div>
          ))
        ) : (
          <div className="rs-empty">
            <Inbox size={24} />
            {list.isPending
              ? '加载中…'
              : search || view.status
                ? '没有匹配的记录'
                : '暂无' + name.replace('池', '').replace('库', '')}
          </div>
        )}
      </div>
      <div className="rs-pagination" aria-label={name + '分页'}>
        {!rail && <span>共 {total} 条</span>}
        <button
          className="rs-icon"
          aria-label="上一页"
          disabled={list.isFetching || view.page <= 1}
          onClick={() => setView({ ...view, page: view.page - 1 })}
        >
          <ChevronLeft size={15} />
        </button>
        {view.page} / {pages}
        <button
          className="rs-icon"
          aria-label="下一页"
          disabled={list.isFetching || view.page >= pages}
          onClick={() => setView({ ...view, page: view.page + 1 })}
        >
          <ChevronRight size={15} />
        </button>
      </div>
    </section>
  );
}
