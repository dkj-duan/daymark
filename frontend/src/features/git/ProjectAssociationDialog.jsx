import React, { useRef, useState } from 'react';
import { App, Checkbox, Empty, Modal, Skeleton } from 'antd';
import SearchInput from '../../components/SearchInput.jsx';
import { api } from '../../lib/api.js';
import ProjectListTail from './ProjectListTail.jsx';
import { useProjectPages, workspaceApi } from './projectWorkspace.js';

const KIND_LABELS = {
  todo: '待办',
  note: '笔记',
  devlog: '开发日志',
  monitor: '监控站点',
  ssh: 'SSH 主机',
};

function itemKey(kind, item) {
  if (kind === 'note') return item.uid;
  if (kind === 'devlog') return item.day;
  return item.id;
}

function itemTitle(kind, item) {
  if (kind === 'note') return item.title || '无标题笔记';
  if (kind === 'devlog') return item.title ? `${item.day} · ${item.title}` : `${item.day} 开发日志`;
  if (kind === 'monitor') return item.name || item.target;
  if (kind === 'ssh') return item.name || item.host;
  return item.title || '未命名待办';
}

function itemMeta(kind, item) {
  if (kind === 'todo') return item.done ? '已完成' : '';
  if (kind === 'note') return item.folder || '';
  if (kind === 'devlog') return item.word_count ? `${item.word_count} 字` : '';
  if (kind === 'monitor') return item.target || '';
  if (kind === 'ssh') return `${item.username}@${item.host}:${item.port}`;
  return '';
}

export default function ProjectAssociationDialog({ project, kind, onClose, onLinked }) {
  const { message } = App.useApp();
  const [q, setQ] = useState('');
  const [revision, setRevision] = useState(0);
  const [selected, setSelected] = useState(new Set());
  const [saving, setSaving] = useState(false);
  const submitLock = useRef(false);
  const scrollRef = useRef(null);
  const label = KIND_LABELS[kind] || '条目';
  const endpoint = workspaceApi(project.id);
  const params = new URLSearchParams({ kind, size: 20, q: q.trim() });
  const list = useProjectPages(`${endpoint}/candidates?${params}`, revision, q.trim() ? 180 : 0);
  const { items, error, loaded, loading } = list;

  const select = (id, checked) => {
    setSelected((previous) => {
      const next = new Set(previous);
      if (!checked) next.delete(id);
      else if (next.size < 100) next.add(id);
      return next;
    });
  };

  const submit = async () => {
    if (!selected.size || submitLock.current) return;
    submitLock.current = true;
    setSaving(true);
    try {
      await api('POST', `${endpoint}/links`, { kind, ids: [...selected] });
      message.success(`已关联 ${selected.size} 项${label}`);
      onLinked();
    } catch (e) {
      message.error(e.message || '关联失败');
      if (e.status === 404) {
        setSelected(new Set());
        if (scrollRef.current) scrollRef.current.scrollTop = 0;
        setRevision((n) => n + 1);
      }
    } finally {
      submitLock.current = false;
      setSaving(false);
    }
  };

  return <Modal open centered width={540} title={`关联${label}到「${project.name}」`} onCancel={saving ? undefined : onClose}
    maskClosable={false} keyboard={!saving} closable={!saving} cancelButtonProps={{ disabled: saving }}
    okText={selected.size ? `关联 ${selected.size} 项` : '关联'} okButtonProps={{ disabled: !selected.size }}
    onOk={submit} confirmLoading={saving}>
    <div className="pw-association">
      <SearchInput aria-label={`搜索可关联${label}`} value={q} disabled={saving} maxLength={160}
        placeholder={`搜索未关联的${label}`} onChange={(e) => {
          if (e.target.value.trim() !== q.trim() && scrollRef.current) scrollRef.current.scrollTop = 0;
          setQ(e.target.value);
        }} />
      <div className="pw-association-scroll" ref={scrollRef}>
        {loading && !loaded && <Skeleton active title={false} paragraph={{ rows: 4 }} />}
        {!items.length && loaded && !error && <Empty image={Empty.PRESENTED_IMAGE_SIMPLE}
          description={q.trim() ? '没有匹配的条目' : `没有可关联的${label}`} />}
        {!!items.length && <div className="pw-choice-list" role="group" aria-label={`可关联${label}`}>
          {items.map((item) => {
            const id = itemKey(kind, item);
            const meta = itemMeta(kind, item);
            return <Checkbox key={id} checked={selected.has(id)} disabled={saving || (selected.size >= 100 && !selected.has(id))}
              onChange={(e) => select(id, e.target.checked)}>
              <span className="pw-choice-title">{itemTitle(kind, item)}</span>
              {meta && <small title={meta}>{meta}</small>}
            </Checkbox>;
          })}
        </div>}
        <ProjectListTail rootRef={scrollRef} list={list} paused={saving} />
      </div>
    </div>
  </Modal>;
}
