/* 生成结果卡：AI 产出后常驻提示（不是一闪而过的 toast）。
   内容预览 + 下一步操作，贴合作文链路 总纲→设定→卷纲→细纲→正文→审查→存档。 */
import React from 'react';
import { CloseOutlined } from '@ant-design/icons';

const NEXT_HINT = {
  synopsis_draft: { label: '下一步：生成设定', act: 'gen_bible' },
  bible: { label: '下一步：生成卷纲', act: 'gen_volumes' },
  volumes: { label: '下一步：规划章节', act: 'plan_volume' },
  chapter_card: { label: '下一步：写正文', act: 'gen_chapter' },
  gen_chapter: { label: '下一步：审查', act: 'review' },
  continue: { label: '下一步：审查', act: 'review' },
  review: { label: '下一步：存档写回', act: 'archive' },
  archive: { label: '本章闭环，可写下一章', act: 'gen_chapter' },
  foreshadows: { label: '下一步：写正文', act: 'gen_chapter' },
};

export default function GenResultCard({ result, onClose, onRun }) {
  if (!result) return null;
  const { kind, title, summary, preview, tone = 'ok', actions = [] } = result;
  const next = NEXT_HINT[kind];
  return (
    <div className={`nw-genres ${tone}`}>
      <div className="nw-genres-head">
        <span className="nw-genres-tag">{title || kind || '生成完成'}</span>
        <button type="button" className="nw-genres-x" onClick={onClose}
                title="关闭">
          <CloseOutlined />
        </button>
      </div>
      {summary && <div className="nw-genres-sum">{summary}</div>}
      {preview != null && (
        <pre className="nw-genres-preview">{preview}</pre>
      )}
      <div className="nw-genres-ops">
        {actions.map((a) => (
          <button key={a.key || a.label} type="button"
                  className={`nw-genres-btn${a.primary ? ' on' : ''}${a.danger ? ' danger' : ''}`}
                  onClick={a.onClick}>
            {a.label}
          </button>
        ))}
        {next && onRun && (
          <button type="button" className="nw-genres-btn next"
                  onClick={() => onRun(next.act)}>
            {next.label}
          </button>
        )}
      </div>
    </div>
  );
}
