/** 笔记关联面板：搜索目标并插入链接，或查看引用当前笔记的来源。 */
import React, { useEffect, useState } from 'react';
import { Alert, Button, Empty, Modal, Spin } from 'antd';
import SearchInput from '../../components/SearchInput.jsx';
import { api } from '../../lib/api.js';

export default function NoteLinks({ uid, onClose, onInsert, onNavigate }) {
  const [query, setQuery] = useState('');
  const [results, setResults] = useState([]);
  const [backlinks, setBacklinks] = useState([]);
  const [total, setTotal] = useState(0);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [retry, setRetry] = useState(0);
  useEffect(() => {
    let active = true;
    setBusy(true); setError('');
    const timer = setTimeout(async () => {
      try {
        const params = new URLSearchParams({ page_size: '50' });
        if (query.trim()) params.set('q', query.trim());
        const [notes, incoming] = await Promise.all([
          api('GET', `/api/notes?${params}`), api('GET', `/api/notes/${uid}/backlinks`),
        ]);
        if (!active) return;
        setResults((notes.items || []).filter((item) => item.uid !== uid));
        setTotal(notes.total || 0);
        setBacklinks(incoming.items || []);
      } catch (e) { if (active) setError(e.message || '加载关联笔记失败'); }
      finally { if (active) setBusy(false); }
    }, 200);
    return () => { active = false; clearTimeout(timer); };
  }, [uid, query, retry]);
  return (
    <Modal open title="关联笔记" footer={null} onCancel={onClose} width={620}>
      <p>选择笔记插入链接。正文中按住 Ctrl 并点击链接可打开；链接按笔记 ID 定位。</p>
      <SearchInput
        value={query}
        onChange={(e) => setQuery(e.target.value)}
        placeholder="搜索标题或正文，选择要关联的笔记…"
        aria-label="搜索要关联的笔记"
      />
      {error && <Alert type="error" showIcon message={error}
        action={<Button size="small" onClick={() => setRetry((n) => n + 1)}>重试</Button>} />}
      {busy ? <Spin /> : <div className="note-links-list">
        {results.map((item) => <div className="conflict-row" key={item.uid}>
          <span className="conflict-title">{item.title || '无标题'} · {item.folder || '未分组'}</span>
          <Button size="small" onClick={() => onInsert(item)}>插入链接</Button>
        </div>)}
        {!results.length && !error && <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="没有可关联的笔记" />}
        {total > 50 && <small>仅显示前 50 条，请输入关键词缩小范围。</small>}
      </div>}
      <h4>引用此笔记的笔记</h4>
      {!busy && !backlinks.length && !error && <p>暂无反向引用。</p>}
      <div className="note-links-list">
        {backlinks.map((item) => <div className="conflict-row" key={item.uid}>
          <span className="conflict-title">{item.title || '无标题'} · {item.folder || '未分组'}</span>
          <Button size="small" onClick={() => onNavigate(item.uid)}>打开</Button>
        </div>)}
      </div>
    </Modal>
  );
}
