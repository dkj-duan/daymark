import React, { useRef, useState } from 'react';
import { App, Checkbox, Empty, Modal, Skeleton } from 'antd';
import SearchInput from '../../components/SearchInput.jsx';
import { api } from '../../lib/api.js';
import ProjectListTail from './ProjectListTail.jsx';
import { useProjectPages, workspaceApi } from './projectWorkspace.js';

export default function ProjectAssociationDialog({ project, kind, onClose, onLinked }) {
  const { message } = App.useApp();
  const [q, setQ] = useState('');
  const [revision, setRevision] = useState(0);
  const [selected, setSelected] = useState(new Set());
  const [saving, setSaving] = useState(false);
  const submitLock = useRef(false);
  const scrollRef = useRef(null);
  const label = kind === 'todo' ? '待办' : '笔记';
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

  return <Modal open centered width={520} title={`关联${label}`} onCancel={saving ? undefined : onClose}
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
            const id = kind === 'todo' ? item.id : item.uid;
            return <Checkbox key={id} checked={selected.has(id)} disabled={saving || (selected.size >= 100 && !selected.has(id))}
              onChange={(e) => select(id, e.target.checked)}>
              <span className="pw-choice-title">{item.title || '无标题笔记'}</span>
              {kind === 'todo' && item.done ? <small>已完成</small> : item.folder && <small>{item.folder}</small>}
            </Checkbox>;
          })}
        </div>}
        <ProjectListTail rootRef={scrollRef} list={list} paused={saving} />
      </div>
    </div>
  </Modal>;
}
