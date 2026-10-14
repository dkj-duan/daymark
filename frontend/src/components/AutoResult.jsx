/* 执行结果的智能渲染（详情页「查看结果」弹窗与节点单步调试共用）：
   像 Markdown（标题/围栏代码/表格/列表/引用/粗体/链接）走 AiText 富渲染；
   shell、脚本、JSON 这类纯输出按等宽原样展示——两者互换都会毁信息
   （md 折行糊成一段、shell 被 md 解析器吃缩进）。 */
import React from 'react';
import { AiText } from './AiText.jsx';

const LOOKS_MD = new RegExp(
  '(?:^|\\n)\\s*(?:#{1,6}\\s|```|~~~|[-*+]\\s|\\d+\\.\\s|>\\s)'
  + '|\\*\\*[^*\\n]+\\*\\*'
  + '|\\[[^\\]\\n]+\\]\\([^\\n]+\\)'
  + '|[^\\n]+\\|[^\\n]+\\n\\s*\\|?\\s*:?-{3,}',
);

export function AutoResult({ text, className = '' }) {
  const t = String(text || '');
  if (!t) return null;
  if (LOOKS_MD.test(t)) {
    return (
      <div className={`auto-out auto-out-md${className ? ` ${className}` : ''}`}>
        <AiText text={t} />
      </div>
    );
  }
  return (
    <div className={`auto-out auto-out-plain${className ? ` ${className}` : ''}`}>
      {t}
    </div>
  );
}

export default AutoResult;
