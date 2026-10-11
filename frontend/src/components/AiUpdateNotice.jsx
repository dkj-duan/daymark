/* AI 数据更新通知（右上，唯一入口）：作品被 AI 改动时的实时提醒。
   —— 原来还有一条浮在纸面上的「AI 变更条」，与这张卡信息完全重复、
   还压住正在写的正文，已删除（只保留这一处提醒 + 章节行的原位闪烁）。
   结构：顶部流动进度线（仅「正在更新」）→ 标题（✦ + 状态 + 脉冲点）
   → 条目行（类型标签 + 文本 + 增减上色）→ 动作（去查看 / 知道了）。
   没有动作按钮时「点整张卡」是发现不了的，所以动作明确摆出来。
   视觉与 AI 同族：毛玻璃 + AI 紫渐变，无 emoji。 */
import React from 'react';
import { CloseOutlined, RightOutlined } from '@ant-design/icons';

const KIND_TAG = {
  chapter: '正文', match: '匹配度', review: '审查', bible: '设定',
  fb: '伏笔', foreshadows: '伏笔', novel: '作品', plan: '计划',
  archive: '存档', fix: '修复', gen_chapter: '正文', volumes: '卷纲',
  truncated: '截断', concurrent_edit: '冲突',
};
const MAX_ROWS = 4;

/* 「第9章《…》 -438 字」：把尾部增减量拆出来单独上色，一眼看出加/减 */
function splitDelta(text) {
  const m = String(text || '').match(/^([\s\S]*?)([+\-−]\s*\d[\d,]*\s*字)$/);
  if (!m) return { label: text, delta: '', dir: '' };
  return { label: m[1].trim(), delta: m[2], dir: m[2].startsWith('+') ? 'up' : 'down' };
}

function ChangeText({ item }) {
  const { label, delta, dir } = splitDelta(item.text);
  return (
    <>
      <span className="ai-upd-txt">{label}</span>
      {delta && <b className={`ai-upd-delta ${dir}`}>{delta}</b>}
    </>
  );
}

/* 标题行（antd notification 的 message）：忙时带脉冲点 */
export function AiNoticeTitle({ busy }) {
  return (
    <span className="ai-upd-title">
      <i className="ai-upd-spark" aria-hidden>✦</i>
      {busy ? 'AI 正在更新' : 'AI 更新完成'}
      {busy && <i className="ai-upd-dot" aria-hidden />}
    </span>
  );
}

/* 卡片正文：条目列表 + 动作 */
export default function AiUpdateNotice({ change, onGo, onClose }) {
  const all = (change && change.items) || [];
  if (!all.length) return null;
  const rows = all.slice(0, MAX_ROWS);
  const rest = all.length - rows.length;
  return (
    <div className="ai-upd">
      <ul className="ai-upd-list">
        {rows.map((it, i) => (
          <li key={i}>
            <span className={`ai-upd-kind k-${it.kind || 'misc'}`}>
              {KIND_TAG[it.kind] || '更新'}
            </span>
            {it.go ? (
              <button type="button" className="ai-upd-row" title={it.detail || it.text}
                      onClick={() => onGo && onGo(it.go)}>
                <ChangeText item={it} />
                <RightOutlined className="ai-upd-go" />
              </button>
            ) : (
              <span className="ai-upd-row" title={it.detail || it.text}>
                <ChangeText item={it} />
              </span>
            )}
          </li>
        ))}
        {rest > 0 && (
          <li className="ai-upd-rest">
            <span className="ai-upd-kind k-misc">等</span>
            <span className="ai-upd-row ai-upd-more">还有 {rest} 项更新</span>
          </li>
        )}
      </ul>
      <div className="ai-upd-acts">
        {change.primary && (
          <button type="button" className="ai-upd-jump"
                  onClick={() => onGo && onGo(change.primary)}>
            去查看 <RightOutlined />
          </button>
        )}
        <button type="button" className="ai-upd-ok" onClick={onClose}>
          <CloseOutlined /> 知道了
        </button>
      </div>
    </div>
  );
}
