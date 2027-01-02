import React, { useEffect, useMemo, useRef, useState } from 'react';
import { App, Button, Checkbox, Space } from 'antd';
import {
  CheckOutlined, CheckSquareOutlined, DeleteOutlined, FileTextOutlined, InboxOutlined,
  PaperClipOutlined, PictureOutlined, PlusOutlined, SearchOutlined, SnippetsOutlined,
  ThunderboltOutlined,
} from '@ant-design/icons';
import dayjs from 'dayjs';
import PageHead from '../components/PageHead.jsx';
import AiModelControl from '../components/AiModelControl.jsx';
import SearchInput from '../components/SearchInput.jsx';
import RecordWorkspace, {
  WorkspaceDetailPane, WorkspaceError, WorkspaceFilters, WorkspaceList, WorkspaceRow, WorkspaceState,
} from '../components/RecordWorkspace.jsx';
import InboxDetail, { InboxDraftDialog, inboxSource, TARGETS } from '../features/inbox/InboxDetail.jsx';
import useWorkspaceQuery from '../hooks/useWorkspaceQuery.js';
import { api } from '../lib/api.js';
import '../styles/inbox.css';

const BASE_ROUTE = '#/inbox';
const ENDPOINT = '/api/inbox';
const VIEWS = [{ label: '待整理', value: 'pending' }, { label: '已转存', value: 'processed' }, { label: '已归档', value: 'archived' }];
const EMPTY = { pending: '暂无待整理内容', processed: '暂无已转存记录', archived: '暂无归档记录' };

function fmtListTime(ts) {
  if (!ts) return '';
  const d = dayjs(ts);
  if (!d.isValid()) return '';
  return d.isSame(dayjs(), 'day') ? d.format('HH:mm') : d.format('MM-DD HH:mm');
}

function stripMdInline(text) {
  return String(text || '')
    .replace(/```[\s\S]*?```/g, ' [代码] ')
    .replace(/\[([^\]]+)\]\([^)\s]+\)/g, '$1')
    .replace(/[*_~`#>]+/g, '')
    .replace(/\s+/g, ' ')
    .trim();
}

function cleanPreview(item) {
  const raw = String(item.preview || '').trim();
  if ((item.source === 'mshare' || item.source === 'lan') && /^(?:[A-Za-z]:[\\/]|\/|目标工作台[：:])/.test(raw)) {
    const names = raw
      .split(/\r?\n/)
      .map((l) => l.replace(/^文件路径[：:]\s*/, '').trim())
      .filter((l) => /^(?:[A-Za-z]:[\\/]|\/)/.test(l))
      .map((p) => p.split(/[\\/]/).pop())
      .filter(Boolean);
    if (names.length) {
      return names.length === 1 ? `文件：${names[0]}` : `${names.slice(0, 2).join('、')} 等 ${names.length} 个文件`;
    }
  }
  const preview = stripMdInline(raw);
  const title = stripMdInline(item.title);
  if (!preview || preview === title) return '';
  if (title && preview.startsWith(title)) {
    return preview.slice(title.length).replace(/^[\s\-—·:：]+/, '').trim();
  }
  return preview;
}

function InboxEmptyStage({ view, onNewDraft, onGoPending, go }) {
  if (view !== 'pending') {
    const isDone = view === 'processed';
    return (
      <div className="ib-zero-stage">
        <div className="ib-zero-hero">
          <span className="ib-zero-ico is-neutral"><InboxOutlined /></span>
          <h3>{isDone ? '还没有已转存的记录' : '归档箱还是空的'}</h3>
          <p>{isDone ? '在「待整理」中一键转为笔记、待办或日报的条目会留档在此。' : '不需要转存、仅作留痕处理的收件可以移入归档。'}</p>
          <Button onClick={onGoPending}>回到待整理</Button>
        </div>
      </div>
    );
  }

  const sources = [
    { key: 'quick', icon: <PlusOutlined />, tone: 'blue', title: '随手速记', desc: '写下想法、链接或片段', onClick: onNewDraft },
    { key: 'ocr', icon: <PictureOutlined />, tone: 'purple', title: '截图识字', desc: '框选屏幕文字或报错', onClick: () => go('#/screenshot') },
    { key: 'clip', icon: <SnippetsOutlined />, tone: 'cyan', title: '剪贴板历史', desc: '回溯复制过的文本', onClick: () => go('#/clipboard') },
    { key: 'auto', icon: <ThunderboltOutlined />, tone: 'orange', title: '自动化流转', desc: '定时抓取结果自动入箱', onClick: () => go('#/auto') },
  ];

  return (
    <div className="ib-zero-stage">
      <div className="ib-zero-hero">
        <span className="ib-zero-ico is-clear"><CheckOutlined /></span>
        <h3>收件箱已清零</h3>
        <p>所有待整理内容都已处理完毕。你可以直接记一笔，或从以下入口收集素材：</p>
        <div className="ib-zero-cta">
          <Button type="primary" icon={<PlusOutlined />} onClick={onNewDraft}>新建速记</Button>
        </div>
      </div>
      <div className="ib-zero-grid">
        {sources.map((s) => (
          <button key={s.key} type="button" className="ib-zero-card" onClick={s.onClick}>
            <span className={`ib-zero-cico is-${s.tone}`}>{s.icon}</span>
            <span className="ib-zero-cmeta">
              <b>{s.title}</b>
              <span>{s.desc}</span>
            </span>
          </button>
        ))}
      </div>
    </div>
  );
}

function InboxRows({
  snapshot, items, selected, onSelect, onReload, view, query, sourceFilter,
  batchMode, pickedIds, onTogglePick,
}) {
  if (!snapshot) return <WorkspaceState loading />;
  if (snapshot.error) return <WorkspaceError message={snapshot.error} onRetry={onReload} />;
  if (!items.length) {
    return (
      <WorkspaceState
        icon={query || sourceFilter !== 'all' ? <SearchOutlined /> : <InboxOutlined />}
        title={query || sourceFilter !== 'all' ? '没有找到匹配的收件' : EMPTY[view]}
      />
    );
  }
  return (
    <div className="rw-rows ib-rows">
      {items.map((item) => {
        const source = inboxSource(item);
        const preview = cleanPreview(item);
        const checked = pickedIds.includes(item.id);
        return (
          <WorkspaceRow
            key={item.id}
            className={`inbox-row${checked ? ' is-checked' : ''}`}
            tone={source.tone}
            icon={batchMode
              ? <Checkbox checked={checked} onClick={(e) => e.stopPropagation()} onChange={() => onTogglePick(item.id)} />
              : source.icon}
            current={!batchMode && item.id === selected}
            onClick={() => (batchMode ? onTogglePick(item.id) : onSelect(item.id))}
          >
            <span className="ib-row-top">
              <strong className="rw-row-title">{item.title}</strong>
              <span className="ib-row-time">{fmtListTime(item.created_at)}</span>
            </span>
            {preview && <span className="rw-row-copy">{preview}</span>}
            <span className="rw-row-meta ib-row-meta">
              <span className="ib-row-src" data-tone={source.tone}>{source.label}</span>
              {item.asset_count > 0 && (
                <span className="ib-image-count"><PaperClipOutlined />{item.asset_count} 张</span>
              )}
              {item.state === 'processed' && item.target_kind && TARGETS[item.target_kind] && (
                <span className="ib-row-target">→ {TARGETS[item.target_kind]}</span>
              )}
            </span>
          </WorkspaceRow>
        );
      })}
    </div>
  );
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
  const organize = (id, target, title = '') => run(target, async () => {
    const archive = target === 'archive';
    const payload = archive ? {} : (title ? { target, title } : { target });
    await api('POST', `${ENDPOINT}/${id}/${archive ? 'archive' : 'convert'}`, payload);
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
  const { message, modal } = App.useApp();
  const [view, setView] = useState('pending');
  const [search, setSearch] = useState('');
  const [query, setQuery] = useState('');
  const [sourceFilter, setSourceFilter] = useState('all');
  const [page, setPage] = useState(1);
  const [revision, setRevision] = useState(0);
  const [batchMode, setBatchMode] = useState(false);
  const [pickedIds, setPickedIds] = useState([]);
  const [batchBusy, setBatchBusy] = useState(false);

  const params = new URLSearchParams({ state: view, q: query, page: String(page) });
  const list = useWorkspaceQuery(`${ENDPOINT}?${params}`, revision);
  const rawItems = useMemo(() => list?.result?.items || [], [list?.result?.items]);

  const sourceOptions = useMemo(() => {
    const map = new Map();
    for (const it of rawItems) {
      const key = it.source || 'quick';
      const meta = inboxSource(it);
      map.set(key, { key, label: meta.label, count: (map.get(key)?.count || 0) + 1 });
    }
    return Array.from(map.values());
  }, [rawItems]);

  const visibleItems = useMemo(() => (
    sourceFilter === 'all' ? rawItems : rawItems.filter((it) => (it.source || 'quick') === sourceFilter)
  ), [rawItems, sourceFilter]);

  useEffect(() => {
    if (sourceFilter !== 'all' && !sourceOptions.some((s) => s.key === sourceFilter)) {
      setSourceFilter('all');
    }
  }, [sourceFilter, sourceOptions]);

  const selected = itemId || visibleItems[0]?.id;
  const detail = useWorkspaceQuery(selected ? `${ENDPOINT}/${selected}` : null, revision);

  const reload = () => {
    setRevision((count) => count + 1);
    window.dispatchEvent(new Event('vigil-badges-refresh'));
  };
  const select = (id) => go(`${BASE_ROUTE}/${id}`);
  const togglePick = (id) => setPickedIds((prev) => (prev.includes(id) ? prev.filter((x) => x !== id) : [...prev, id]));
  const visibleIds = visibleItems.map((x) => x.id);

  const runBatch = async (action) => {
    if (!pickedIds.length || batchBusy) return;
    const execute = async () => {
      setBatchBusy(true);
      try {
        const res = await api('POST', `${ENDPOINT}/batch`, { ids: pickedIds, action });
        setPickedIds([]);
        setBatchMode(false);
        reload();
        if (action === 'merge-note' && res.note_uid) {
          message.success(`已合并 ${res.count} 条为新笔记`);
          go(`#/notes/${res.note_uid}`);
        } else if (action === 'todo') {
          message.success(`已批量转为 ${res.count} 条待办`);
        } else if (action === 'archive') {
          message.success(`已批量归档 ${res.count} 条`);
        } else {
          message.success(`已删除 ${res.count} 条收件`);
          go(BASE_ROUTE);
        }
      } catch (e) {
        message.error(e.message || '批量操作失败');
      } finally {
        setBatchBusy(false);
      }
    };
    if (action === 'delete') {
      modal.confirm({
        title: `删除已选的 ${pickedIds.length} 条收件？`,
        content: '删除后无法恢复（已转存生成的笔记或待办会保留）。',
        okText: '确认删除',
        okButtonProps: { danger: true },
        onOk: execute,
      });
    } else {
      await execute();
    }
  };

  const actions = useInboxActions({
    onRefresh: reload,
    onCreated: (id) => { setView('pending'); setSearch(''); setQuery(''); setSourceFilter('all'); setPage(1); select(id); },
    onDeleted: (id) => {
      if (rawItems.length === 1 && rawItems[0].id === id) {
        setPage((current) => Math.max(1, current - 1));
      }
      go(BASE_ROUTE);
    },
  });

  const changeView = (next) => {
    setView(next);
    setSourceFilter('all');
    setPage(1);
    setPickedIds([]);
    setBatchMode(false);
    go(BASE_ROUTE);
  };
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

  return (
    <div className="page record-workspace inbox-page">
      <PageHead
        icon={<InboxOutlined />}
        title="统一收件箱"
        sub="截图识字、剪贴板、速记与跨模块收集统一在此整理分流"
        acts={(
          <Space size={8}>
            <AiModelControl scene="inbox" />
            <Button
              disabled={!batchMode && !visibleItems.length}
              onClick={() => { setBatchMode((v) => !v); setPickedIds([]); }}
            >
              {batchMode ? '退出批量' : '批量整理'}
            </Button>
            <Button type="primary" icon={<PlusOutlined />} onClick={() => actions.setDraftOpen(true)}>
              新建速记
            </Button>
          </Space>
        )}
      />

      {batchMode && (
        <div className="ib-batch-bar">
          <Space size={8} wrap>
            <Checkbox
              checked={visibleIds.length > 0 && visibleIds.every((id) => pickedIds.includes(id))}
              indeterminate={pickedIds.length > 0 && !visibleIds.every((id) => pickedIds.includes(id))}
              onChange={(e) => setPickedIds(e.target.checked ? visibleIds : [])}
            >
              全选本页（已选 <b>{pickedIds.length}</b> 条）
            </Checkbox>
          </Space>
          <Space size={6} wrap>
            {view === 'pending' && (
              <>
                <Button size="small" type="primary" icon={<FileTextOutlined />} loading={batchBusy}
                  disabled={!pickedIds.length} onClick={() => runBatch('merge-note')}>合并为笔记</Button>
                <Button size="small" icon={<CheckSquareOutlined />} loading={batchBusy}
                  disabled={!pickedIds.length} onClick={() => runBatch('todo')}>批量转待办</Button>
                <Button size="small" loading={batchBusy}
                  disabled={!pickedIds.length} onClick={() => runBatch('archive')}>批量归档</Button>
              </>
            )}
            <Button size="small" danger icon={<DeleteOutlined />} loading={batchBusy}
              disabled={!pickedIds.length} onClick={() => runBatch('delete')}>删除</Button>
          </Space>
        </div>
      )}

      <RecordWorkspace
        listLabel="收件列表"
        detailLabel="收件详情"
        hasRouteSelection={!!itemId}
        onBack={() => go(BASE_ROUTE)}
        list={(
          <WorkspaceList
            header={(
              <>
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
                {sourceOptions.length > 1 && (
                  <div className="ib-source-chips" role="tablist" aria-label="按来源筛选">
                    <button
                      type="button"
                      className={`ib-src-chip${sourceFilter === 'all' ? ' on' : ''}`}
                      onClick={() => setSourceFilter('all')}
                    >
                      全部 <em>{rawItems.length}</em>
                    </button>
                    {sourceOptions.map((s) => (
                      <button
                        type="button"
                        key={s.key}
                        className={`ib-src-chip${sourceFilter === s.key ? ' on' : ''}`}
                        onClick={() => setSourceFilter(s.key)}
                      >
                        {s.label} <em>{s.count}</em>
                      </button>
                    ))}
                  </div>
                )}
              </>
            )}
            total={list?.result?.total}
            page={page}
            onPage={(next) => { setPage(next); go(BASE_ROUTE); }}
            noun="条收件"
          >
            <InboxRows
              snapshot={list}
              items={visibleItems}
              selected={selected}
              onSelect={select}
              onReload={reload}
              view={view}
              query={query}
              sourceFilter={sourceFilter}
              batchMode={batchMode}
              pickedIds={pickedIds}
              onTogglePick={togglePick}
            />
          </WorkspaceList>
        )}
        detail={(
          <WorkspaceDetailPane
            selected={selected}
            snapshot={detail?.error ? { error: detail.error } : detail}
            pending={detailPending}
            onRetry={reload}
            empty={(
              <InboxEmptyStage
                view={view}
                onNewDraft={() => actions.setDraftOpen(true)}
                onGoPending={() => changeView('pending')}
                go={go}
              />
            )}
          >
            {({ item }) => (
              <InboxDetail
                item={item}
                working={actions.working}
                go={go}
                onDelete={() => actions.remove(item)}
                onOrganize={(target, title) => {
                  // 转存后记录会从当前列表移走，保留详情链接用于查看结果。
                  select(item.id);
                  actions.organize(item.id, target, title);
                }}
              />
            )}
          </WorkspaceDetailPane>
        )}
      />

      <InboxDraftDialog
        open={actions.draftOpen}
        working={actions.working === 'create'}
        draft={actions.draft}
        onDraft={actions.setDraft}
        onClose={() => actions.setDraftOpen(false)}
        onCreate={actions.create}
      />
    </div>
  );
}
