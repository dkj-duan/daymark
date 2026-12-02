import React, { useCallback, useEffect, useId, useRef, useState } from 'react';
import { Alert, Button, Input, Modal, Spin } from 'antd';
import { FileTextOutlined, SearchOutlined } from '@ant-design/icons';
import { api } from '../../lib/api.js';

const PAGE_SIZE = 12;

async function findNotes(query, signal) {
  const options = { signal };
  if (!query) {
    const recent = await api('GET', '/api/notes/recent', undefined, options);
    if (recent.items.length) return recent.items.slice(0, PAGE_SIZE);
  }
  const params = new URLSearchParams({ q: query, page_size: String(PAGE_SIZE) });
  return (await api('GET', `/api/notes?${params}`, undefined, options)).items;
}

function QuickOpenDialog({ open, onOpen, onClose, onClosed }) {
  const input = useRef(null);
  const listId = useId();
  const [query, setQuery] = useState('');
  const [snapshot, setSnapshot] = useState(null);
  const [active, setActive] = useState(0);
  const [revision, setRevision] = useState(0);
  const search = query.trim();
  const result = snapshot?.search === search ? snapshot : null;
  const items = result?.items || [];
  const current = items[active];

  useEffect(() => {
    if (!open) return undefined;
    const controller = new AbortController();
    const timer = window.setTimeout(async () => {
      try {
        const found = await findNotes(search, controller.signal);
        if (!controller.signal.aborted) setSnapshot({ search, items: found });
      } catch (error) {
        if (!controller.signal.aborted) setSnapshot({ search, items: [], error: error.message });
      }
    }, search ? 160 : 0);
    return () => { window.clearTimeout(timer); controller.abort(); };
  }, [search, revision, open]);

  const select = ({ uid }) => {
    onClose();
    onOpen(uid);
  };
  const handleKey = (event) => {
    if (event.nativeEvent.isComposing || !items.length) return;
    if (event.key === 'Enter' && current) {
      event.preventDefault();
      select(current);
    } else if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
      event.preventDefault();
      const offset = event.key === 'ArrowDown' ? 1 : -1;
      const next = (active + offset + items.length) % items.length;
      setActive(next);
      document.getElementById(`${listId}-${next}`)?.scrollIntoView({ block: 'nearest' });
    }
  };

  return <Modal open={open} title="快速打开笔记" footer={null} onCancel={onClose}
    afterOpenChange={(shown) => { if (shown) input.current?.focus(); else if (!open) onClosed(); }}>
    <Input ref={input} autoFocus className="note-switch-search" prefix={<SearchOutlined />} value={query}
      placeholder="搜索标题、标签或正文" aria-label="快速查找笔记" role="combobox"
      aria-expanded="true" aria-controls={listId} aria-activedescendant={current ? `${listId}-${active}` : undefined}
      onChange={(event) => { setQuery(event.target.value); setActive(0); }} onKeyDown={handleKey} />
    <div className="note-switch-results" id={listId} role="listbox" aria-label="匹配笔记">
      {!result && <Spin size="small" />}
      {result?.error && <Alert type="error" message={result.error}
        action={<Button size="small" onClick={() => { setSnapshot(null); setRevision((count) => count + 1); }}>重试</Button>} />}
      {result && !result.error && !items.length && <p>{search ? '没有找到匹配的笔记' : '还没有笔记'}</p>}
      {items.map((item, index) => (
        <button type="button" key={item.uid} id={`${listId}-${index}`} role="option"
          aria-selected={index === active} className="note-switch-item" onClick={() => select(item)}>
          <FileTextOutlined aria-hidden="true" />
          <span>{item.title || '无标题'}</span>
          <small>{item.folder || '未分组'}</small>
        </button>
      ))}
    </div>
    <div className="note-switch-keys"><kbd>↑ ↓</kbd> 选择 <kbd>Enter</kbd> 打开</div>
  </Modal>;
}

export default function NoteQuickOpen({ onOpen }) {
  const [visible, setVisible] = useState(false);
  const [present, setPresent] = useState(false);
  const show = useCallback(() => { setPresent(true); setVisible(true); }, []);
  useEffect(() => {
    const onKey = (event) => {
      if (!(event.ctrlKey || event.metaKey) || event.altKey || event.shiftKey
        || event.defaultPrevented || event.isComposing || event.key.toLowerCase() !== 'o'
        || event.target?.closest?.('[aria-modal="true"]')) return;
      event.preventDefault();
      show();
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [show]);
  return <>
    <Button icon={<SearchOutlined />} title="Ctrl+O" aria-keyshortcuts="Control+O Meta+O"
      onClick={show}>快速打开</Button>
    {present && <QuickOpenDialog open={visible} onClose={() => setVisible(false)}
      onClosed={() => setPresent(false)} onOpen={onOpen} />}
  </>;
}
