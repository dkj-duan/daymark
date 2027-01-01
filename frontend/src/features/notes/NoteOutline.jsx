import React, { useEffect, useState } from 'react';
import { Button } from 'antd';
import { CloseOutlined } from '@ant-design/icons';

function headingNodes(editor) {
  return editor && !editor.isDestroyed ? editor.view.dom.querySelectorAll('h1,h2,h3,h4,h5,h6') : [];
}

function headingInView(nodes, scroller) {
  if (!nodes.length) return 0;
  const top = scroller.getBoundingClientRect().top + 100;
  if (scroller.scrollTop > 0 && scroller.scrollHeight - scroller.scrollTop - scroller.clientHeight <= 2) {
    return nodes.length - 1;
  }
  // 标题按文档顺序排列，长笔记滚动时只测对数级的标题位置。
  let low = 0;
  let high = nodes.length;
  while (low < high) {
    const mid = (low + high) >>> 1;
    if (nodes[mid].getBoundingClientRect().top <= top) low = mid + 1;
    else high = mid;
  }
  return Math.max(0, low - 1);
}

export default function NoteOutline({ headings, compact, inactive, editorRef, scrollRef, onClose }) {
  const [active, setActive] = useState(0);

  useEffect(() => {
    const scroller = scrollRef.current;
    if (!scroller) return undefined;
    let frame;
    const update = () => {
      if (frame != null) return;
      frame = window.requestAnimationFrame(() => {
        frame = null;
        setActive(headingInView(headingNodes(editorRef.current), scroller));
      });
    };
    update();
    scroller.addEventListener('scroll', update, { passive: true });
    window.addEventListener('resize', update);
    return () => {
      window.cancelAnimationFrame(frame);
      scroller.removeEventListener('scroll', update);
      window.removeEventListener('resize', update);
    };
  }, [editorRef, scrollRef, headings]);

  const jump = (index) => {
    const editor = editorRef.current;
    const heading = headingNodes(editor)[index];
    if (!heading) return;
    try {
      const pos = editor.view.posAtDOM(heading, 0);
      editor.commands.setTextSelection(Math.min(pos + 1, editor.state.doc.content.size));
    } catch (error) {
      console.debug('笔记光标无法移动到标题，继续定位正文', error);
    }
    const reduce = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
    setActive(index);
    heading.scrollIntoView({ block: 'start', behavior: reduce ? 'instant' : 'smooth' });
    if (!reduce) heading.animate?.([{ backgroundColor: 'var(--primary-weak)' }, { backgroundColor: 'transparent' }], 480);
    if (compact) onClose();
  };

  return <aside id="notes-outline" className={`notes-outline${compact ? ' compact' : ''}`} aria-label="笔记大纲"
    inert={inactive ? '' : undefined}>
    <div className="notes-outline-head">
      <span>大纲</span>
      <Button size="small" type="text" icon={<CloseOutlined />} onClick={onClose} aria-label="隐藏大纲" />
    </div>
    <div className="notes-outline-body">
      {headings.map((heading, index) => (
        <button key={`${index}-${heading.text}`} type="button" className="notes-outline-item"
          style={{ paddingLeft: `${8 + (heading.level - 1) * 12}px` }}
          aria-current={index === active ? 'location' : undefined} onClick={() => jump(index)} title={heading.text}>
          {heading.text}
        </button>
      ))}
    </div>
  </aside>;
}
