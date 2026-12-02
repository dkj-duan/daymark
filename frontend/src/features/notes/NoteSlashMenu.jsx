import React, { useLayoutEffect, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import { PlusOutlined } from '@ant-design/icons';
import { applyNoteBlock, matchNoteBlocks, readEmptyNoteRange, readSlashRange } from './noteBlockCommands.js';

const MENU_WIDTH = 245;
const PREFERRED_HEIGHT = 260;

function useSlashPosition(editor, cursor, menuRef) {
  const [position, setPosition] = useState(null);
  useLayoutEffect(() => {
    if (cursor == null) return undefined;
    const editorDom = editor.view.dom;
    const editorRoot = editorDom.closest('.ntt-root');
    const editorCard = editorDom.closest('.notes-main');
    const controls = editorRoot?.querySelector('.ntt-controls');
    const locate = (event) => {
      if (event?.target instanceof Node && menuRef.current?.contains(event.target)) return;
      const caret = editor.view.coordsAtPos(cursor);
      const scrollBox = editorDom.closest('.ntt-full, .ne-editor')?.getBoundingClientRect();
      const controlsBottom = controls?.getBoundingClientRect().bottom ?? 0;
      if (caret.bottom < Math.max(0, scrollBox?.top ?? 0, controlsBottom)
        || caret.top > Math.min(window.innerHeight, scrollBox?.bottom ?? window.innerHeight)) {
        setPosition(null);
        return;
      }
      const below = window.innerHeight - caret.bottom;
      const above = caret.top;
      const up = below < PREFERRED_HEIGHT && above > below;
      const leftEdge = editorRoot?.classList.contains('ntt-full') ? 0 : editorCard?.getBoundingClientRect().left ?? 0;
      setPosition({
        left: Math.max(8, Math.min(caret.left, window.innerWidth - MENU_WIDTH - 8)),
        top: up ? caret.top - 5 : caret.bottom + 5,
        maxHeight: Math.max(70, Math.min(PREFERRED_HEIGHT, (up ? above : below) - 12)),
        gutterLeft: Math.max(4, leftEdge + 2, caret.left - 28),
        gutterTop: (caret.top + caret.bottom) / 2,
        up,
      });
    };
    locate();
    const observer = new ResizeObserver(() => locate());
    observer.observe(editorDom);
    if (controls) observer.observe(controls);
    window.addEventListener('scroll', locate, true);
    window.addEventListener('resize', locate);
    return () => {
      observer.disconnect();
      window.removeEventListener('scroll', locate, true);
      window.removeEventListener('resize', locate);
    };
  }, [editor, cursor, menuRef]);
  return position;
}

export default function NoteSlashMenu({ editor, keys, onPickImages }) {
  const menuRef = useRef(null);
  const [dismissed, setDismissed] = useState('');
  const [selected, setSelected] = useState(null);
  const [manualAt, setManualAt] = useState(null);
  const focused = editor.isFocused && editor.isEditable;
  const slash = focused ? readSlashRange(editor.state.selection) : null;
  const empty = focused ? readEmptyNoteRange(editor.state.selection) : null;
  const manual = empty && manualAt === empty.from;
  const range = slash || (manual ? empty : null);
  const id = range ? `${range.from}:${range.query}` : '';
  const visible = range && id !== dismissed;
  const matches = visible ? matchNoteBlocks(range.query, { canInsertImages: !!onPickImages }) : [];
  const active = selected?.id === id ? selected.index : 0;
  const position = useSlashPosition(editor, visible ? range.to : empty?.to, menuRef);

  const insert = (command) => {
    // 使用当下选区，避免鼠标按下到点击期间焦点变化时删除其他文字。
    const current = manual ? readEmptyNoteRange(editor.state.selection) : readSlashRange(editor.state.selection);
    if (!current || current.from !== range.from || current.query !== range.query) return;
    const chain = editor.chain().focus();
    if (!manual) chain.deleteRange(current);
    if (command === 'image') {
      if (!manual) chain.run();
      onPickImages();
    } else applyNoteBlock(chain, command);
    setManualAt(null);
  };
  useLayoutEffect(() => {
    if (!range && dismissed) setDismissed('');
    if (manualAt != null && !manual) setManualAt(null);
    if (!visible) return undefined;
    keys.current = (event) => {
      if (event.key === 'Escape') {
        if (manual) setManualAt(null);
        else setDismissed(id);
        event.stopPropagation();
        return true;
      }
      if (matches.length && (event.key === 'ArrowDown' || event.key === 'ArrowUp')) {
        const delta = event.key === 'ArrowDown' ? 1 : -1;
        const next = (active + delta + matches.length) % matches.length;
        setSelected({ id, index: next });
        menuRef.current?.querySelectorAll('[role="option"]')[next]?.scrollIntoView({ block: 'nearest' });
        return true;
      }
      if (event.key === 'Enter' && matches[active]) {
        insert(matches[active].id);
        return true;
      }
      return false;
    };
    return () => { keys.current = null; };
  });

  if ((!visible && !empty) || !position) return null;
  const { up, gutterLeft, gutterTop, ...style } = position;
  if (!visible) return createPortal(
    <button type="button" className="ntt-block-insert" tabIndex={-1}
      aria-label="在空行插入内容" title="插入内容（也可输入 /）"
      style={{ left: gutterLeft, top: gutterTop }}
      onMouseDown={(event) => event.preventDefault()} onClick={() => { setSelected(null); setManualAt(empty.from); }}>
      <PlusOutlined />
    </button>, document.body,
  );
  return createPortal(
    <div ref={menuRef} className="ntt-slash-menu" data-above={up} style={style}
      role="listbox" aria-label="插入内容">
      {matches.length ? matches.map((command, index) => (
        <button type="button" key={command.id} role="option" tabIndex={-1} aria-selected={index === active}
          onMouseDown={(event) => event.preventDefault()} onClick={() => insert(command.id)}>
          <span aria-hidden="true">{command.glyph}</span>{command.label}
        </button>
      )) : <p>没有匹配的命令</p>}
    </div>, document.body,
  );
}
