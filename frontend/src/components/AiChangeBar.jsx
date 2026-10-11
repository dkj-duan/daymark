/* AI 变更条：常驻工作台顶部，直接列出「数据发生了什么变化」，带跳转与关闭。
   跟写期间每 ~2.5s 就会来一次 diff，所以它有「进行中 / 已完成」两态：
   进行中显示脉冲点 + 「AI 正在更新…」，收尾后变成「AI 更新完成」。
   同一个组件（AiChangeList）还给右上通知卡复用，两边文案与配色一致。
   视觉：AI 专属渐变 + 毛玻璃卡片，与人的编辑区分开（不使用 emoji）。 */
import React from 'react';
import { CloseOutlined, RightOutlined } from '@ant-design/icons';

const MAX_ITEMS = 3;

/* 「第9章《…》 -438 字」这种条目：把尾部的增减量单独上色，一眼看出加/减了字 */
function splitDelta(text) {
  const m = String(text || '').match(/^([\s\S]*?)([+\-−]\s*\d[\d,]*\s*字)$/);
  if (!m) return { label: text, delta: '', dir: '' };
  return { label: m[1].trim(), delta: m[2], dir: m[2].startsWith('+') ? 'up' : 'down' };
}

function ChangeText({ item }) {
  const { label, delta, dir } = splitDelta(item.text);
  return (
    <>
      <span>{label}</span>
      {delta && <b className={`ai-change-delta ${dir}`}>{delta}</b>}
    </>
  );
}

/* 通知卡正文：最多 4 条 + 「还有 N 项」（和变更条同一套 item 数据） */
export function AiChangeList({ change }) {
  const all = (change && change.items) || [];
  if (!all.length) return null;
  const items = all.slice(0, 4);
  return (
    <ul className="ai-notify-list">
      {items.map((it, i) => (
        <li key={i} className={it.kind || ''}>
          <ChangeText item={it} />
        </li>
      ))}
      {all.length > items.length && (
        <li className="ai-notify-more">还有 {all.length - items.length} 项</li>
      )}
    </ul>
  );
}

export default function AiChangeBar({ change, busy, onGo, onClose }) {
  if (!change || !change.items || !change.items.length) return null;
  const shown = change.items.slice(0, MAX_ITEMS);
  const rest = change.items.length - shown.length;
  return (
    <div className={`ai-changebar${busy ? ' is-busy' : ''}`} role="status">
      <span className="ai-changebar-tag">
        <i className="ai-spark" aria-hidden>✦</i>
        {busy ? 'AI 正在更新' : 'AI 更新完成'}
        {busy && <i className="ai-changebar-dot" aria-hidden />}
      </span>
      <div className="ai-changebar-items">
        {shown.map((it, i) => {
          const body = (
            <>
              <ChangeText item={it} />
              {it.go && <RightOutlined className="ai-change-go" />}
            </>
          );
          return it.go ? (
            <button key={i} type="button" className={`ai-change-item ${it.kind || ''}`}
                    title={it.detail || it.text} onClick={() => onGo(it.go)}>
              {body}
            </button>
          ) : (
            <span key={i} className={`ai-change-item ${it.kind || ''}`}
                  title={it.detail || it.text}>
              {body}
            </span>
          );
        })}
        {rest > 0 && (
          <span className="ai-changebar-more">还有 {rest} 项</span>
        )}
      </div>
      {change.primary && (
        <button type="button" className="ai-changebar-jump"
                onClick={() => onGo(change.primary)}>
          去查看 <RightOutlined />
        </button>
      )}
      <button type="button" className="ai-changebar-x" title="知道了"
              onClick={onClose}>
        <CloseOutlined />
      </button>
    </div>
  );
}
