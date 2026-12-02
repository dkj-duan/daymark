import React from 'react';
import {
  BoldOutlined, CodeOutlined, ItalicOutlined, LinkOutlined, StrikethroughOutlined,
} from '@ant-design/icons';

export function EditorButton({ on, onClick, title, children, expanded }) {
  return (
    <button type="button" className={`ntt-btn${on ? ' on' : ''}`}
      onMouseDown={(event) => event.preventDefault()}
      onClick={onClick} title={title} aria-label={title} aria-pressed={on} aria-expanded={expanded}>
      {children}
    </button>
  );
}

const marks = [
  ['bold', '加粗', <BoldOutlined />],
  ['italic', '斜体', <ItalicOutlined />],
  ['strike', '删除线', <StrikethroughOutlined />],
  ['code', '行内代码', <CodeOutlined />],
];

export function EditorFormatButtons({ editor, onLink }) {
  return <>
    {marks.map(([name, title, icon]) => (
      <EditorButton key={name} title={title} on={editor.isActive(name)}
        onClick={() => editor.chain().focus().toggleMark(name).run()}>
        {icon}
      </EditorButton>
    ))}
    <EditorButton title="链接" on={editor.isActive('link')} onClick={onLink}>
      <LinkOutlined />
    </EditorButton>
  </>;
}
