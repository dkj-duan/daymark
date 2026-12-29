/* 笔记模板库弹窗：内置排障复盘/周会纪要/需求评审/ADR + 自定义模板 CRUD，支持一键新建与插入。 */
import React, { useCallback, useEffect, useMemo, useState } from 'react';
import { App as AntApp, Button, Empty, Input, Modal, Popconfirm, Segmented, Space, Spin, Tag } from 'antd';
import {
  CopyOutlined, DeleteOutlined, EditOutlined, FileAddOutlined,
  PlusOutlined, SaveOutlined, SnippetsOutlined,
} from '@ant-design/icons';
import dayjs from 'dayjs';
import { api } from '../../lib/api.js';

function expandTemplateText(text) {
  const now = dayjs();
  const weekNum = Math.ceil((now.dayOfYear ? now.dayOfYear() : Math.floor((now.valueOf() - now.startOf('year').valueOf()) / 86400000) + 1) / 7);
  return String(text || '')
    .replace(/\{\{date\}\}/g, now.format('YYYY-MM-DD'))
    .replace(/\{\{datetime\}\}/g, now.format('YYYY-MM-DD HH:mm'))
    .replace(/\{\{week\}\}/g, `第 ${weekNum} 周`);
}

export default function NoteTemplateModal({
  open,
  onClose,
  currentNote = null,
  onCreateFromTemplate,
  onInsertTemplate,
}) {
  const { message } = AntApp.useApp();
  const [items, setItems] = useState([]);
  const [loading, setLoading] = useState(false);
  const [category, setCategory] = useState('全部');
  const [activeId, setActiveId] = useState('');
  const [editing, setEditing] = useState(null); // null | { id?, name, category, description, folder, tags, body }
  const [saving, setSaving] = useState(false);

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const res = await api('GET', '/api/notes/templates');
      const list = res?.items || [];
      setItems(list);
      setActiveId((prev) => (list.some((x) => String(x.id) === String(prev)) ? prev : String(list[0]?.id || '')));
    } catch (e) {
      message.error(e.message || '加载模板库失败');
    } finally {
      setLoading(false);
    }
  }, [message]);

  useEffect(() => {
    if (open) { setEditing(null); load(); }
  }, [open, load]);

  const categories = useMemo(() => {
    const set = new Set(['全部']);
    for (const it of items) set.add(it.category || '自定义');
    return Array.from(set);
  }, [items]);

  const visible = useMemo(() => (
    category === '全部' ? items : items.filter((it) => (it.category || '自定义') === category)
  ), [items, category]);

  const active = useMemo(
    () => visible.find((x) => String(x.id) === String(activeId)) || visible[0] || null,
    [visible, activeId],
  );

  const startNew = () => setEditing({
    name: '',
    category: '自定义',
    description: '',
    folder: '',
    tags: '',
    body: '## 主题\n\n- **日期**：{{date}}\n\n## 正文\n\n',
  });

  const startFromCurrent = () => {
    if (!currentNote) return;
    setEditing({
      name: `${(currentNote.title || '当前笔记').slice(0, 30)} 模板`,
      category: '自定义',
      description: '从当前笔记另存的个人模板',
      folder: currentNote.folder || '',
      tags: currentNote.tags || '',
      body: currentNote.body || '',
    });
  };

  const saveEdit = async () => {
    if (!editing?.name?.trim()) {
      message.warning('请填写模板名称');
      return;
    }
    setSaving(true);
    try {
      const payload = {
        name: editing.name.trim(),
        category: editing.category?.trim() || '自定义',
        description: editing.description?.trim() || '',
        folder: editing.folder?.trim() || '',
        tags: editing.tags?.trim() || '',
        body: editing.body || '',
      };
      const res = editing.id && !String(editing.id).startsWith('builtin-')
        ? await api('PUT', `/api/notes/templates/${editing.id}`, payload)
        : await api('POST', '/api/notes/templates', payload);
      message.success(editing.id ? '模板已更新' : '自定义模板已保存');
      setEditing(null);
      await load();
      if (res?.item?.id) setActiveId(String(res.item.id));
    } catch (e) {
      message.error(e.message || '保存模板失败');
    } finally {
      setSaving(false);
    }
  };

  const removeCustom = async (tpl) => {
    try {
      await api('DELETE', `/api/notes/templates/${tpl.id}`);
      message.success('模板已删除');
      await load();
    } catch (e) {
      message.error(e.message || '删除模板失败');
    }
  };

  const applyNewNote = () => {
    if (!active) return;
    onCreateFromTemplate?.({
      title: expandTemplateText(active.title_pattern || active.name),
      body: expandTemplateText(active.body),
      folder: active.folder || '',
      tags: active.tags || '',
    });
    onClose();
  };

  const applyInsert = () => {
    if (!active) return;
    onInsertTemplate?.(expandTemplateText(active.body));
    onClose();
  };

  return (
    <Modal
      open={open}
      onCancel={onClose}
      footer={null}
      width={860}
      className="note-tpl-modal"
      title={
        <div className="note-tpl-head">
          <span><SnippetsOutlined /> 笔记模板库</span>
          <Space size={6}>
            {currentNote && !editing && (
              <Button size="small" icon={<SaveOutlined />} onClick={startFromCurrent}>
                当前笔记存为模板
              </Button>
            )}
            {!editing && (
              <Button size="small" type="primary" ghost icon={<PlusOutlined />} onClick={startNew}>
                新建模板
              </Button>
            )}
          </Space>
        </div>
      }
    >
      {editing ? (
        <div className="note-tpl-form">
          <div className="note-tpl-form-row">
            <Input
              placeholder="模板名称（必填，如：上线前检查清单）"
              value={editing.name}
              maxLength={80}
              onChange={(e) => setEditing({ ...editing, name: e.target.value })}
            />
            <Input
              style={{ width: 160 }}
              placeholder="分类（默认自定义）"
              value={editing.category}
              maxLength={40}
              onChange={(e) => setEditing({ ...editing, category: e.target.value })}
            />
          </div>
          <div className="note-tpl-form-row">
            <Input
              placeholder="简短用途说明（选填）"
              value={editing.description}
              maxLength={200}
              onChange={(e) => setEditing({ ...editing, description: e.target.value })}
            />
            <Input
              style={{ width: 150 }}
              placeholder="默认分组"
              value={editing.folder}
              maxLength={80}
              onChange={(e) => setEditing({ ...editing, folder: e.target.value })}
            />
            <Input
              style={{ width: 180 }}
              placeholder="默认标签（逗号分隔）"
              value={editing.tags}
              maxLength={200}
              onChange={(e) => setEditing({ ...editing, tags: e.target.value })}
            />
          </div>
          <div className="note-tpl-placeholder-hint">
            支持动态占位符：<code>{'{{date}}'}</code>（今日日期）、<code>{'{{datetime}}'}</code>（日期时间）、<code>{'{{week}}'}</code>（周次）
          </div>
          <Input.TextArea
            rows={12}
            className="note-tpl-textarea"
            placeholder="输入 Markdown 模板正文…"
            value={editing.body}
            onChange={(e) => setEditing({ ...editing, body: e.target.value })}
          />
          <div className="note-tpl-form-foot">
            <Button onClick={() => setEditing(null)}>取消</Button>
            <Button type="primary" loading={saving} icon={<SaveOutlined />} onClick={saveEdit}>
              保存模板
            </Button>
          </div>
        </div>
      ) : loading ? (
        <div className="note-tpl-spin"><Spin /></div>
      ) : (
        <div className="note-tpl-body">
          <div className="note-tpl-cats">
            <Segmented size="small" value={category} options={categories} onChange={setCategory} />
          </div>
          <div className="note-tpl-split">
            <div className="note-tpl-list">
              {visible.length ? visible.map((tpl) => {
                const on = active && String(active.id) === String(tpl.id);
                return (
                  <button
                    type="button"
                    key={tpl.id}
                    className={`note-tpl-item${on ? ' is-active' : ''}`}
                    onClick={() => setActiveId(String(tpl.id))}
                  >
                    <div className="note-tpl-item-top">
                      <strong>{tpl.name}</strong>
                      <Tag bordered={false} color={tpl.builtin ? 'blue' : 'purple'}>
                        {tpl.builtin ? tpl.category : '自定义'}
                      </Tag>
                    </div>
                    {tpl.description && <p>{tpl.description}</p>}
                  </button>
                );
              }) : <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="该分类暂无模板" />}
            </div>

            <div className="note-tpl-preview">
              {active ? (
                <>
                  <div className="note-tpl-prev-head">
                    <div>
                      <h4>{active.name}</h4>
                      <div className="note-tpl-prev-meta">
                        {active.folder && <span>默认分组：{active.folder}</span>}
                        {active.tags && <span>标签：{active.tags}</span>}
                      </div>
                    </div>
                    <Space size={4}>
                      {active.builtin ? (
                        <Button
                          size="small"
                          type="text"
                          icon={<CopyOutlined />}
                          onClick={() => setEditing({
                            name: `${active.name}（副本）`,
                            category: active.category || '自定义',
                            description: active.description || '',
                            folder: active.folder || '',
                            tags: active.tags || '',
                            body: active.body || '',
                          })}
                        >
                          复制自定义
                        </Button>
                      ) : (
                        <>
                          <Button size="small" type="text" icon={<EditOutlined />} onClick={() => setEditing({ ...active })}>
                            编辑
                          </Button>
                          <Popconfirm title="删除这条自定义模板？" onConfirm={() => removeCustom(active)}>
                            <Button size="small" type="text" danger icon={<DeleteOutlined />} />
                          </Popconfirm>
                        </>
                      )}
                    </Space>
                  </div>
                  <pre className="note-tpl-prev-code">{expandTemplateText(active.body)}</pre>
                  <div className="note-tpl-prev-foot">
                    {currentNote && onInsertTemplate && (
                      <Button onClick={applyInsert}>插入到当前笔记</Button>
                    )}
                    <Button type="primary" icon={<FileAddOutlined />} onClick={applyNewNote}>
                      用此模板新建笔记
                    </Button>
                  </div>
                </>
              ) : (
                <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="选择左侧模板预览内容" />
              )}
            </div>
          </div>
        </div>
      )}
    </Modal>
  );
}
