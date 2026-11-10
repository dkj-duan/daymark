/** 笔记历史预览；恢复前以服务端版本号检测预览期间的并发修改。 */
import React, { useCallback, useEffect, useState } from 'react';
import { Alert, Button, Empty, Modal, Popconfirm, Select, Spin } from 'antd';
import dayjs from 'dayjs';
import { api } from '../../lib/api.js';

const reasons = { conflict: '同步冲突前', before_restore: '恢复前', before_draft_recovery: '恢复草稿前' };

export default function NoteHistory({ uid, revisionId = null, onClose, onRestored }) {
  const [current, setCurrent] = useState(null);
  const [revisions, setRevisions] = useState([]);
  const [selected, setSelected] = useState(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');
  const [restoring, setRestoring] = useState(false);

  const load = useCallback(async () => {
    setLoading(true); setError('');
    try {
      const [note, history] = await Promise.all([
        api('GET', `/api/notes/${uid}`), api('GET', `/api/notes/${uid}/revisions`),
      ]);
      setCurrent(note.note);
      setRevisions(history.items || []);
      setSelected(revisionId ?? (history.items || [])[0]?.id ?? null);
    } catch (e) { setError(`读取版本失败：${e.message}`); }
    finally { setLoading(false); }
  }, [uid, revisionId]);
  useEffect(() => { load(); }, [load]);

  const restore = async () => {
    setRestoring(true); setError('');
    try {
      const result = await api('POST', `/api/notes/${uid}/revisions/${selected}/restore`,
        { expected_rev: current.rev, expected_rev_at: current.rev_at,
          expected_device_id: current.device_id });
      onRestored(result.note, selected);
    } catch (e) { setError(`恢复失败：${e.message}。请刷新比较后再试。`); }
    finally { setRestoring(false); }
  };
  const revision = revisions.find((item) => item.id === selected);
  return (
    <Modal open title="版本历史" width={900} footer={null} onCancel={onClose}
      maskClosable={!restoring} closable={!restoring} keyboard={!restoring}>
      <p>历史版本来自同步冲突和恢复前快照，最多保留 20 条；恢复前会保存当前版本。</p>
      {error && <Alert type="error" showIcon message={error} action={<Button size="small" onClick={load}>刷新</Button>} />}
      {loading ? <Spin /> : !revisions.length ? <Empty description="暂无历史版本" /> : (
        <>
          <Select value={selected} onChange={setSelected} style={{ width: '100%', margin: '12px 0' }}
            options={revisions.map((item) => ({ value: item.id,
              label: `${dayjs(item.created_at).format('YYYY-MM-DD HH:mm:ss')} · ${reasons[item.reason] || item.reason}` }))} />
          {revisionId && !revision && <Alert type="warning" showIcon
            message="这条冲突的历史版本已不在最近 20 条中，请选择其他版本或返回处理提醒。" />}
          {revision && <div className="note-history-grid">
            {[['当前版本', current], ['历史版本', revision]].map(([label, note]) => (
              <div className="note-history-column" key={label}>
                <strong>{label}</strong>
                <div>标题：{note?.title || '无标题'}</div>
                <div>标签：{note?.tags || '无'}</div>
                <pre>{note?.body || '（空正文）'}</pre>
              </div>
            ))}
          </div>}
          <Popconfirm title="恢复这个版本？" description="当前内容会先存入版本历史。"
            onConfirm={restore} okText="恢复" cancelText="取消" disabled={restoring || !current || !revision}>
            <Button type="primary" disabled={!revision} loading={restoring} style={{ marginTop: 16 }}>恢复所选版本</Button>
          </Popconfirm>
        </>
      )}
    </Modal>
  );
}
