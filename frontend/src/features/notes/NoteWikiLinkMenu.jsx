/* 双链笔记实时联想菜单：输入 [[ 或 【【 即在光标处弹出候选笔记，支持键盘与点击插入。 */
import React, { useEffect, useLayoutEffect, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import { FileTextOutlined, LinkOutlined } from '@ant-design/icons';
import { api } from '../../lib/api.js';

const MENU_WIDTH = 310;
const PREFERRED_HEIGHT = 290;

export function readWikiRange(selection) {
  if (!selection?.empty) return null;
  const { $from } = selection;
  if (!$from.parent.isTextblock || $from.parent.type.name === 'codeBlock') return null;
  const before = $from.parent.textBetween(0, $from.parentOffset, '\uFFFC', '\uFFFC');
  const m = before.match(/(?:\[\[|【【)([^\]】\n\uFFFC]{0,40})$/);
  if (!m) return null;
  const from = $from.pos - m[0].length;
  return { from, to: $from.pos, query: m[1] || '' };
}

function useCaretPosition(editor, cursor, menuRef) {
  const [pos, setPos] = useState(null);
  useLayoutEffect(() => {
    if (cursor == null) { setPos(null); return undefined; }
    const editorDom = editor.view.dom;
    const locate = (event) => {
      if (event?.target instanceof Node && menuRef.current?.contains(event.target)) return;
      try {
        const caret = editor.view.coordsAtPos(cursor);
        const below = window.innerHeight - caret.bottom;
        const above = caret.top;
        const up = below < PREFERRED_HEIGHT && above > below;
        setPos({
          left: Math.max(8, Math.min(caret.left, window.innerWidth - MENU_WIDTH - 8)),
          top: up ? caret.top - 6 : caret.bottom + 6,
          maxHeight: Math.max(96, Math.min(PREFERRED_HEIGHT, (up ? above : below) - 14)),
          up,
        });
      } catch {
        setPos(null);
      }
    };
    locate();
    window.addEventListener('scroll', locate, true);
    window.addEventListener('resize', locate);
    return () => {
      window.removeEventListener('scroll', locate, true);
      window.removeEventListener('resize', locate);
    };
  }, [editor, cursor, menuRef]);
  return pos;
}

export default function NoteWikiLinkMenu({ editor, keys, currentUid = '' }) {
  const menuRef = useRef(null);
  const [dismissed, setDismissed] = useState('');
  const [selected, setSelected] = useState({ id: '', index: 0 });
  const [items, setItems] = useState([]);
  const [loading, setLoading] = useState(false);

  const focused = editor.isFocused && editor.isEditable;
  const range = focused ? readWikiRange(editor.state.selection) : null;
  const id = range ? `${range.from}:${range.query}` : '';
  const visible = Boolean(range && id !== dismissed);
  const query = range?.query || '';
  const active = selected.id === id ? selected.index : 0;
  const pos = useCaretPosition(editor, visible ? range.to : null, menuRef);

  useEffect(() => {
    if (!visible) return undefined;
    let alive = true;
    setLoading(true);
    const timer = setTimeout(async () => {
      try {
        const qs = new URLSearchParams({ page_size: '20' });
        if (query.trim()) qs.set('q', query.trim());
        const res = await api('GET', `/api/notes?${qs}`);
        if (!alive) return;
        const list = (res?.items || []).filter((n) => n.uid && n.uid !== currentUid);
        setItems(list);
      } catch {
        if (alive) setItems([]);
      } finally {
        if (alive) setLoading(false);
      }
    }, query ? 130 : 30);
    return () => { alive = false; clearTimeout(timer); };
  }, [visible, query, currentUid]);

  const insertNoteLink = (note) => {
    const cur = readWikiRange(editor.state.selection);
    if (!cur || !note?.uid) return;
    const label = (note.title || '').trim() || '无标题';
    editor
      .chain()
      .focus()
      .deleteRange({ from: cur.from, to: cur.to })
      .insertContent([
        {
          type: 'text',
          text: label,
          marks: [{ type: 'link', attrs: { href: `#/notes/${note.uid}` } }],
        },
        { type: 'text', text: ' ' },
      ])
      .run();
    setDismissed('');
  };

  useLayoutEffect(() => {
    if (!range && dismissed) setDismissed('');
    if (!visible) return undefined;
    keys.current = (event) => {
      if (event.key === 'Escape') {
        setDismissed(id);
        event.stopPropagation();
        return true;
      }
      if (items.length && (event.key === 'ArrowDown' || event.key === 'ArrowUp')) {
        const delta = event.key === 'ArrowDown' ? 1 : -1;
        const next = (active + delta + items.length) % items.length;
        setSelected({ id, index: next });
        menuRef.current?.querySelectorAll('[role="option"]')[next]?.scrollIntoView({ block: 'nearest' });
        return true;
      }
      if ((event.key === 'Enter' || event.key === 'Tab') && items[active]) {
        event.preventDefault();
        insertNoteLink(items[active]);
        return true;
      }
      return false;
    };
    return () => { keys.current = null; };
  });

  if (!visible || !pos) return null;
  const { up, ...style } = pos;

  return createPortal(
    <div
      ref={menuRef}
      className="ntt-wiki-menu"
      data-above={up}
      style={style}
      role="listbox"
      aria-label="双链笔记联想"
    >
      <div className="ntt-wiki-head">
        <span><LinkOutlined /> 插入双链笔记</span>
        <small>{query ? `搜索「${query}」` : '↑↓ 选择 · Enter 插入'}</small>
      </div>
      <div className="ntt-wiki-list">
        {loading && !items.length ? (
          <div className="ntt-wiki-empty">检索笔记中…</div>
        ) : items.length ? items.map((note, idx) => (
          <button
            type="button"
            key={note.uid}
            role="option"
            tabIndex={-1}
            aria-selected={idx === active}
            className="ntt-wiki-opt"
            onMouseDown={(e) => e.preventDefault()}
            onMouseEnter={() => setSelected({ id, index: idx })}
            onClick={() => insertNoteLink(note)}
          >
            <div className="ntt-wiki-opt-top">
              <FileTextOutlined className="ntt-wiki-opt-ico" />
              <strong className="ntt-wiki-opt-title">{note.title || '无标题'}</strong>
              {note.folder && <span className="ntt-wiki-opt-folder">{note.folder}</span>}
            </div>
            {note.excerpt && <div className="ntt-wiki-opt-sub">{note.excerpt}</div>}
          </button>
        )) : (
          <div className="ntt-wiki-empty">没有匹配的笔记</div>
        )}
      </div>
    </div>,
    document.body,
  );
}
