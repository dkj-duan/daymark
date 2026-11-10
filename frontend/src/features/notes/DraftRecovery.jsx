/** 对照已保存版本与本机草稿；恢复时由服务端做并发校验和快照。 */
import React, { useState } from 'react';
import { Alert, Button, Modal, Popconfirm, Space } from 'antd';
import dayjs from 'dayjs';
import { api } from '../../lib/api.js';
import { draftMatchesBase } from './drafts.js';

export default function DraftRecovery({ draft, note: initialNote, onRestored, onDiscard }) {
  const [note, setNote] = useState(initialNote);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const restore = async () => {
    setBusy(true); setError('');
    try {
      const result = await api('POST', `/api/notes/${note.uid}/draft/restore`, {
        ...draft.snapshot, expected_rev: note.rev, expected_rev_at: note.rev_at,
        expected_device_id: note.device_id,
      });
      onRestored(result.note, draft.snapshot);
    } catch (e) { setError(`恢复失败：${e.message}`); }
    finally { setBusy(false); }
  };
  const refresh = async () => {
    setBusy(true); setError('');
    try { setNote((await api('GET', `/api/notes/${note.uid}`)).note); }
    catch (e) { setError(`刷新失败：${e.message}`); }
    finally { setBusy(false); }
  };
  const discard = () => {
    try { onDiscard(note); }
    catch (e) { setError(`无法丢弃本机草稿：${e.message}`); }
  };
  return (
    <Modal open title="发现未保存的本机草稿" width={900} footer={null}
      closable={false} maskClosable={false} keyboard={false}>
      <p>草稿记录于 {dayjs(draft.savedAt).format('YYYY-MM-DD HH:mm:ss')}。恢复前会保留当前已保存版本。</p>
      {!draftMatchesBase(draft, note) && <Alert type="warning" showIcon
        message="笔记自草稿生成后已有其他修改，请比较后再决定。" />}
      {error && <Alert type="error" showIcon message={error}
        action={<Button size="small" disabled={busy} onClick={refresh}>刷新已保存版本</Button>} />}
      <div className="note-history-grid" style={{ marginTop: 12 }}>
        {[['已保存版本', note], ['本机草稿', draft.snapshot]].map(([label, item]) => (
          <div className="note-history-column" key={label}>
            <strong>{label}</strong>
            <div>标题：{item.title || '无标题'}</div>
            <div>分组：{item.folder || '未分组'} · 标签：{item.tags || '无'}</div>
            <pre>{item.body || '（空正文）'}</pre>
          </div>
        ))}
      </div>
      <Space style={{ marginTop: 16 }}>
        <Button type="primary" loading={busy} onClick={restore}>恢复草稿</Button>
        <Popconfirm title="丢弃本机草稿？" description="将保留已保存的笔记内容。"
          onConfirm={discard} okText="丢弃" cancelText="取消" disabled={busy}>
          <Button disabled={busy}>丢弃草稿</Button>
        </Popconfirm>
      </Space>
    </Modal>
  );
}
