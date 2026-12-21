import React, { useEffect, useRef, useState } from 'react';
import { App, Button } from 'antd';
import { InboxOutlined, PaperClipOutlined, PlusOutlined, SearchOutlined } from '@ant-design/icons';
import PageHead from '../components/PageHead.jsx';
import SearchInput from '../components/SearchInput.jsx';
import RecordWorkspace, {
  WorkspaceDetailPane, WorkspaceError, WorkspaceFilters, WorkspaceList, WorkspaceRow, WorkspaceState,
} from '../components/RecordWorkspace.jsx';
import InboxDetail, { InboxDraftDialog, inboxSource, TARGETS } from '../features/inbox/InboxDetail.jsx';
import useWorkspaceQuery from '../hooks/useWorkspaceQuery.js';
import { api } from '../lib/api.js';
import { fmtTime } from '../lib/util.js';
import '../styles/inbox.css';

const BASE_ROUTE = '#/inbox';
const ENDPOINT = '/api/inbox';
const VIEWS = [{ label: '待整理', value: 'pending' }, { label: '已转存', value: 'processed' }, { label: '已归档', value: 'archived' }];
const EMPTY = { pending: '暂无待整理内容', processed: '暂无已转存记录', archived: '暂无归档记录' };

function InboxRows({ snapshot, selected, onSelect, onReload, view, query }) {
  if (!snapshot) return <WorkspaceState loading />;
  if (snapshot.error) return <WorkspaceError message={snapshot.error} onRetry={onReload} />;
  const { items } = snapshot.result;
  if (!items.length) return <WorkspaceState icon={query ? <SearchOutlined /> : <InboxOutlined />}
    title={query ? '没有找到匹配的收件' : EMPTY[view]} />;
  return <div className="rw-rows">
    {items.map((item) => {
      const source = inboxSource(item);
      const preview = item.preview !== item.title ? item.preview : '';
      return <WorkspaceRow key={item.id} className="inbox-row" tone={source.tone} icon={source.icon}
        current={item.id === selected} onClick={() => onSelect(item.id)}>
        <strong className="rw-row-title">{item.title}</strong>
        {preview && <span className="rw-row-copy">{preview}</span>}
        <span className="rw-row-meta">
          <span>{source.label}</span><span>{fmtTime(item.created_at)}</span>
          {item.asset_count > 0 && <span className="ib-image-count"><PaperClipOutlined />{item.asset_count} 张</span>}
        </span>
      </WorkspaceRow>;
    })}
  </div>;
}

function useInboxActions({ onCreated, onDeleted, onRefresh }) {
  const { message, modal } = App.useApp();
  const [draftOpen, setDraftOpen] = useState(false);
  const [draft, setDraft] = useState('');
  const [working, setWorking] = useState('');
  const actionRef = useRef(false);
  const run = async (action, work) => {
    if (actionRef.current) return;
    actionRef.current = true;
    setWorking(action);
    try { await work(); }
    catch (error) { message.error(error.message); }
    finally { actionRef.current = false; setWorking(''); }
  };
  const create = () => {
    if (!draft.trim()) return;
    run('create', async () => {
      const { item } = await api('POST', ENDPOINT, { source: 'quick', text: draft });
      setDraft('');
      setDraftOpen(false);
      onCreated(item.id);
      onRefresh();
      message.success('已存入收件箱');
    });
  };
  const organize = (id, target) => run(target, async () => {
    const archive = target === 'archive';
    await api('POST', `${ENDPOINT}/${id}/${archive ? 'archive' : 'convert'}`, archive ? {} : { target });
    message.success(archive ? '已归档' : `已转为${TARGETS[target]}`);
    onRefresh();
  });
  const remove = (item) => modal.confirm({
    title: '删除收件记录',
    content: item.state === 'processed' ? '已转存的笔记、待办或日报会保留。' : `删除「${item.title}」吗？操作无法撤销。`,
    okText: '删除',
    okButtonProps: { danger: true },
    onOk: () => run('delete', async () => {
      await api('DELETE', `${ENDPOINT}/${item.id}`);
      onDeleted(item.id);
      onRefresh();
      message.success('已删除收件记录');
    }),
  });
  return { working, draft, setDraft, create, organize, remove, draftOpen, setDraftOpen };
}

export default function InboxPage({ itemId, go }) {
  const [view, setView] = useState('pending');
  const [search, setSearch] = useState('');
  const [query, setQuery] = useState('');
  const [page, setPage] = useState(1);
  const [revision, setRevision] = useState(0);
  const params = new URLSearchParams({ state: view, q: query, page: String(page) });
  const list = useWorkspaceQuery(`${ENDPOINT}?${params}`, revision);
  const selected = itemId || list?.result?.items[0]?.id;
  const detail = useWorkspaceQuery(selected ? `${ENDPOINT}/${selected}` : null, revision);
  const reload = () => setRevision((count) => count + 1);
  const select = (id) => go(`${BASE_ROUTE}/${id}`);
  const actions = useInboxActions({
    onRefresh: reload,
    onCreated: (id) => { setView('pending'); setSearch(''); setQuery(''); setPage(1); select(id); },
    onDeleted: (id) => {
      if (list?.result?.items.length === 1 && list.result.items[0].id === id) {
        setPage((current) => Math.max(1, current - 1));
      }
      go(BASE_ROUTE);
    },
  });
  const changeView = (next) => { setView(next); setPage(1); go(BASE_ROUTE); };
  const searchInbox = (value) => {
    const trimmed = String(value || '').trim();
    setQuery(trimmed);
    setPage(1);
    go(BASE_ROUTE);
  };
  useEffect(() => {
    const trimmed = search.trim();
    if (trimmed === query) return undefined;
    const timer = setTimeout(() => {
      setQuery(trimmed);
      setPage(1);
      go(BASE_ROUTE);
    }, 240);
    return () => clearTimeout(timer);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [search]);
  const detailPending = selected ? !detail : !list;

  return <div className="page record-workspace inbox-page">
    <PageHead icon={<InboxOutlined />} title="统一收件箱" sub="截图识字、剪贴板和速记"
      acts={<Button type="primary" icon={<PlusOutlined />} onClick={() => actions.setDraftOpen(true)}>新建速记</Button>} />
    <RecordWorkspace listLabel="收件列表" detailLabel="收件详情" hasRouteSelection={!!itemId}
      onBack={() => go(BASE_ROUTE)}
      list={<WorkspaceList header={<>
        <WorkspaceFilters label="收件状态" value={view} options={VIEWS} onChange={changeView} />
        <SearchInput
          aria-label="搜索收件"
          placeholder="搜索标题和正文…"
          value={search}
          onChange={(event) => {
            const v = event.target.value;
            setSearch(v);
            if (!v.trim()) searchInbox('');
          }}
          onPressEnter={() => searchInbox(search)}
          onKeyDown={(event) => {
            if (event.key === 'Escape' && search) {
              event.preventDefault();
              setSearch('');
              searchInbox('');
            }
          }}
        />
      </>} total={list?.result?.total} page={page} onPage={(next) => { setPage(next); go(BASE_ROUTE); }} noun="条收件">
        <InboxRows snapshot={list} selected={selected} onSelect={select} onReload={reload} view={view} query={query} />
      </WorkspaceList>}
      detail={<WorkspaceDetailPane selected={selected} snapshot={detail?.error ? { error: detail.error } : detail}
        pending={detailPending} onRetry={reload}
        empty={<WorkspaceState icon={<InboxOutlined />} title="收件详情会显示在这里" />}>
        {({ item }) => <InboxDetail item={item} working={actions.working} go={go} onDelete={() => actions.remove(item)}
          onOrganize={(target) => {
            // 转存后记录会从当前列表移走，保留详情链接用于查看结果。
            select(item.id);
            actions.organize(item.id, target);
          }} />}
      </WorkspaceDetailPane>} />
    <InboxDraftDialog open={actions.draftOpen} working={actions.working === 'create'} draft={actions.draft}
      onDraft={actions.setDraft} onClose={() => actions.setDraftOpen(false)} onCreate={actions.create} />
  </div>;
}
