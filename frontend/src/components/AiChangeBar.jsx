/* AI 变更条：生成完成后常驻工作台顶部，直接列出「数据发生了什么变化」，
   带跳转与关闭——结果不必点进对话框才能看到。
   视觉：AI 专属渐变 + 毛玻璃卡片，与人的编辑区分开（不使用 emoji）。 */
import React from 'react';
import { CloseOutlined, RightOutlined } from '@ant-design/icons';

export default function AiChangeBar({ change, onGo, onClose }) {
  if (!change || !change.items || !change.items.length) return null;
  return (
    <div className="ai-changebar" role="status">
      <span className="ai-changebar-tag">AI 刚刚完成</span>
      <div className="ai-changebar-items">
        {change.items.map((it, i) => {
          const body = (
            <>
              <span>{it.text}</span>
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
