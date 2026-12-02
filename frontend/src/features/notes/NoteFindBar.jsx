import React, { useEffect, useRef, useState } from 'react';
import { Button, Input } from 'antd';
import { CloseOutlined, DownOutlined, SearchOutlined, UpOutlined } from '@ant-design/icons';
import { noteFindState, showNoteMatch } from './noteFindExtension.js';

export default function NoteFindBar({ editor, focusRequest, onClose }) {
  const input = useRef(null);
  const composing = useRef(false);
  const [text, setText] = useState(() => noteFindState(editor).query);
  const { query, matches, index } = noteFindState(editor);
  const count = matches.length;

  useEffect(() => { input.current?.focus({ cursor: 'all' }); }, [focusRequest]);

  const search = (value) => showNoteMatch(editor, { query: value.trim(), index: 0 });
  const step = (direction) => {
    if (count) showNoteMatch(editor, { index: index + direction });
  };
  const onKey = (event) => {
    if (event.nativeEvent.isComposing || composing.current) return;
    if (event.key === 'Escape') {
      event.preventDefault();
      event.stopPropagation();
      onClose();
    } else if (event.key === 'Enter') {
      event.preventDefault();
      step(event.shiftKey ? -1 : 1);
    }
  };

  return <div className="ntt-find-bar" role="search" aria-label="篇内查找">
    <Input ref={input} size="small" prefix={<SearchOutlined />} value={text} allowClear
      placeholder="查找这篇笔记" aria-label="查找这篇笔记" className="ntt-find-input"
      onCompositionStart={() => { composing.current = true; }}
      onCompositionEnd={(event) => { composing.current = false; search(event.currentTarget.value); }}
      onChange={(event) => {
        const value = event.target.value;
        setText(value);
        if (!composing.current) search(value);
      }} onKeyDown={onKey} />
    <span className="ntt-find-counter" aria-live="polite">
      {query && (count ? `${index + 1} / ${count}` : '无匹配')}
    </span>
    <div className="ntt-tool-group">
      <Button size="small" type="text" icon={<UpOutlined />} disabled={!count} onClick={() => step(-1)} aria-label="上一个匹配" />
      <Button size="small" type="text" icon={<DownOutlined />} disabled={!count} onClick={() => step(1)} aria-label="下一个匹配" />
      <Button size="small" type="text" icon={<CloseOutlined />} onClick={onClose} aria-label="关闭篇内查找" />
    </div>
  </div>;
}
