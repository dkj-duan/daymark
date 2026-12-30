import React, { useState } from 'react';
import { parseAiError } from '../lib/aiErrors.js';

/**
 * 统一 AI 错误提示：把原始 HTTP/JSON 错误翻译成可操作中文提示，并保留可折叠的原文详情。
 */
export default function AiErrorBox({ text, className = '' }) {
  const [open, setOpen] = useState(false);
  const { summary, detail } = parseAiError(text);
  return (
    <div className={`ai-err-box ${className}`.trim()}>
      <div className="ai-err-summary">{summary}</div>
      {detail && (
        <>
          <button
            type="button"
            className="ai-err-toggle"
            onClick={() => setOpen((v) => !v)}
          >
            {open ? '收起原始详情' : '查看原始详情'}
          </button>
          {open && <pre className="ai-err-raw">{detail}</pre>}
        </>
      )}
    </div>
  );
}
