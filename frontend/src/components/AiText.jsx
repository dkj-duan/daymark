/* AI 输出正文的统一渲染：项目 Markdown（粗体/列表/标题/代码/表格/引用）
   + 流式光标 + 超长折叠。
   小说对话气泡、生成过程窗、SSH 助手共用这一份——否则会出现
   「报告页渲染 Markdown，对话里 `**结论**` 原样显示」这种不一致。 */
import React, { useState } from 'react';
import { Markdown } from '../lib/markdown.jsx';

export function AiText({ text, streaming = false, className = 'ai-text' }) {
  const t = String(text || '');
  if (!t) return streaming ? <span className="ai-cursor">▍</span> : null;
  return (
    <div className={className}>
      <Markdown text={t} />
      {streaming && <span className="ai-cursor">▍</span>}
    </div>
  );
}

/** 超长才折叠的正文；阈值与交互统一，别各处自己写一套 */
export function AiFoldText({
  text, streaming = false, foldAt = 1200, previewAt = 400,
  className = 'ai-text',
}) {
  const t = String(text || '');
  const [open, setOpen] = useState(false);
  if (streaming || t.length <= foldAt) {
    return <AiText text={t} streaming={streaming} className={className} />;
  }
  return (
    <div className="ai-fold">
      {!open ? (
        <>
          <AiText text={`${t.slice(0, previewAt).trimEnd()}…`} className={className} />
          <button type="button" className="ai-fold-btn"
                  onClick={() => setOpen(true)}>展开全文（{t.length} 字）</button>
        </>
      ) : (
        <>
          <AiText text={t} className={className} />
          <button type="button" className="ai-fold-btn"
                  onClick={() => setOpen(false)}>收起</button>
        </>
      )}
    </div>
  );
}

export default AiText;
