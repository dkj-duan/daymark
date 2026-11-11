/** 从笔记创建待办，保留可回访的笔记来源。 */
import React, { useState } from 'react';
import { Alert, Input, Modal } from 'antd';
import { api } from '../../lib/api.js';

export default function NoteToTodo({ uid, selectedText, noteTitle, onClose, onCreated }) {
  const [title, setTitle] = useState((selectedText.trim().split('\n')[0] || noteTitle || '').slice(0, 200));
  const [notes, setNotes] = useState(selectedText.slice(0, 2000));
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const submit = async () => {
    if (!title.trim()) { setError('请输入待办标题'); return; }
    setBusy(true); setError('');
    try {
      const result = await api('POST', `/api/notes/${uid}/todos`, { title, notes });
      onCreated(result.item);
    } catch (e) { setError(e.message || '创建失败'); }
    finally { setBusy(false); }
  };
  return <Modal open className="notes-todo-modal" width={520} title="从笔记创建待办" onCancel={onClose} onOk={submit}
    okText="创建待办" cancelText="取消" confirmLoading={busy} maskClosable={!busy} closable={!busy}>
    <p>待办会保留来源笔记，可从待办详情返回。</p>
    {selectedText.length > 2000 && <Alert type="warning" showIcon message="选中文字超过 2000 字，备注只带入前 2000 字。" />}
    {error && <Alert type="error" showIcon message={error} />}
    <Input value={title} onChange={(e) => setTitle(e.target.value)} maxLength={200}
      placeholder="待办标题" aria-label="待办标题" style={{ margin: '12px 0' }} />
    <Input.TextArea value={notes} onChange={(e) => setNotes(e.target.value)} maxLength={2000}
      showCount rows={5} placeholder="备注（可选）" aria-label="待办备注" />
  </Modal>;
}
