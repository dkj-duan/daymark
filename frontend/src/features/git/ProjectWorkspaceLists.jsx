import React, { useRef, useState } from 'react';
import { Button, Checkbox, Popconfirm, Skeleton } from 'antd';
import { CheckSquareOutlined, DisconnectOutlined, FileTextOutlined, PlusOutlined } from '@ant-design/icons';
import dayjs from 'dayjs';
import SearchInput from '../../components/SearchInput.jsx';
import ProjectListTail from './ProjectListTail.jsx';
import { useProjectPages, workspaceApi } from './projectWorkspace.js';

const titles = { commits: '提交', todos: '关联待办', notes: '关联笔记' };

export function WorkspaceCard({ title, action, tools, scrollRef, children }) {
  return <section className={`pw-card${scrollRef ? ' pw-full-list' : ''}`} aria-label={title}>
    <header className="pw-card-top">
      <div className="pw-card-head"><h3>{title}</h3>{action}</div>
      {tools && <div className="pw-list-tools">{tools}</div>}
    </header>
    {scrollRef ? <div className="pw-list-body" ref={scrollRef} role="region" aria-label={`${title}列表`}
      tabIndex={0}>{children}</div> : children}
  </section>;
}

export function ProjectItemActions({ kind, onAssociate, onCreate }) {
  const title = kind === 'todo' ? '关联待办' : '关联笔记';
  const createTitle = kind === 'todo' ? '新建待办' : '新建笔记';
  return <div className="pw-card-actions">
    <Button type="link" size="small" aria-label={title} onClick={() => onAssociate(kind)}>关联</Button>
    <Button type="link" size="small" icon={<PlusOutlined />} aria-label={createTitle} onClick={() => onCreate(kind)}>新建</Button>
  </div>;
}

function EmptyList({ text, icon }) {
  return <p className="pw-empty-line">{icon}{text}</p>;
}

export function CommitTimeline({ items, onCommit }) {
  if (!items.length) return <EmptyList text="暂无已同步的提交" />;
  const groups = [];
  for (const item of items) {
    const last = groups.at(-1);
    if (last?.day === item.day) last.items.push(item);
    else groups.push({ day: item.day, items: [item] });
  }

  return <div className="pw-commits">
    {groups.map(({ day, items: entries }) => (
      <section key={day} className="pw-commit-group" aria-label={day}>
        <time dateTime={day}>{dayjs(day).format('M 月 D 日')}</time>
        <ul>{entries.map((entry) => (
          <li key={entry.id}>
            <button type="button" className="pw-commit" title={entry.content || entry.title} onClick={() => onCommit(entry)}>
              <strong>{entry.content || entry.title || '查看提交'}</strong>
              <small>
                {!!(entry.committed_at || entry.created_at) && <span>{dayjs(entry.committed_at || entry.created_at).format('HH:mm')}</span>}
                {entry.ref && <code>{entry.ref.slice(0, 7)}</code>}
                {entry.author && <span>{entry.author}</span>}
              </small>
            </button>
          </li>
        ))}</ul>
      </section>
    ))}
  </div>;
}

function dueLabel(value) {
  if (!value) return '';
  const due = dayjs(value);
  return due.isSame(dayjs(), 'day') ? '今天' : due.format('M 月 D 日');
}

export function ProjectItems({ kind, items, expanded = false, busy, go, onToggle, onUnlink }) {
  const isTodo = kind === 'todo';
  const label = isTodo ? '待办' : '笔记';
  if (!items.length) return <EmptyList text={`暂无关联${label}`}
    icon={isTodo ? <CheckSquareOutlined /> : <FileTextOutlined />} />;
  return <ul className="pw-items">{items.map((item) => {
    const id = isTodo ? item.id : item.uid;
    const title = item.title || '无标题笔记';
    const href = isTodo ? `#/todo?focus=${id}` : `#/notes/${encodeURIComponent(id)}`;
    return <li key={id} className={isTodo && item.done ? 'is-done' : ''}>
      {isTodo ? <Checkbox aria-label={`切换完成状态：${title}`} checked={!!item.done} disabled={!!busy}
        onChange={() => onToggle(item)} /> : <FileTextOutlined className="pw-note-icon" />}
      <a className="pw-item-name" href={href} onClick={(event) => { event.preventDefault(); go(href); }}>{title}</a>
      {isTodo && !item.done && item.due_at && <small className="pw-item-meta">{dueLabel(item.due_at)}</small>}
      {!isTodo && item.folder && <small className="pw-item-meta" title={item.folder}>{item.folder}</small>}
      {expanded && <Popconfirm title={`解除与这条${label}的关联？`} description={`原${label}仍会保留。`}
        okText="解除关联" cancelText="取消" onConfirm={() => onUnlink(kind, id)}>
        <Button size="small" type="text" disabled={!!busy} loading={busy === `${kind}:${id}`}
          icon={<DisconnectOutlined />} aria-label={`解除关联：${title}`} title="解除关联" />
      </Popconfirm>}
    </li>;
  })}</ul>;
}

export function ProjectListTab({ projectId, section, revision, ...actions }) {
  const [q, setQ] = useState('');
  const scrollRef = useRef(null);
  const params = new URLSearchParams({ section, q: q.trim() });
  const list = useProjectPages(`${workspaceApi(projectId)}?${params}`, revision, q.trim() ? 180 : 0);
  const { items, loaded, loading, error } = list;
  const isCommit = section === 'commits';
  const kind = section === 'todos' ? 'todo' : 'note';

  return <WorkspaceCard title={titles[section]} scrollRef={scrollRef}
    action={!isCommit && <ProjectItemActions kind={kind} onAssociate={actions.onAssociate} onCreate={actions.onCreate} />}
    tools={<SearchInput aria-label={`搜索${titles[section]}`} placeholder={`搜索${titles[section]}`} value={q} maxLength={160}
      onChange={(e) => {
        if (e.target.value.trim() !== q.trim() && scrollRef.current) scrollRef.current.scrollTop = 0;
        setQ(e.target.value);
      }} />}>
    {loading && !loaded && <Skeleton active title={false} paragraph={{ rows: 5 }} />}
    {loaded && !error && !items.length && q.trim() ? <EmptyList text="没有匹配的条目" />
      : loaded && (isCommit ? <CommitTimeline items={items} onCommit={actions.onCommit} />
      : <ProjectItems expanded kind={kind} items={items} {...actions} busy={actions.busy || (list.refreshing ? 'refresh' : null)} />)}
    <ProjectListTail rootRef={scrollRef} list={list} paused={!!actions.busy} />
  </WorkspaceCard>;
}
