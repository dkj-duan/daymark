import React, { useEffect, useState } from 'react';
import { LoadingOutlined } from '@ant-design/icons';

/**
 * AI 生成进度展示：单次阻塞的 LLM 请求拿不到真实百分比，
 * 用「分阶段文案 + 已用时 + 循环进度条」让等待可见、可预期。
 * variant: overlay（覆盖在结果容器上，默认）| compact（单行内嵌，精修面板用）
 */
const DEFAULT_STAGES = [
  [0, '正在准备素材与提示词…'],
  [2, '已调用模型，正在思考成文…'],
  [12, '模型仍在推敲内容与结构…'],
  [30, '仍在等待响应，超时会自动结束…'],
  [60, '等待较久（可能网络偏慢），超时会自动结束…'],
];

export default function AiProgress({
  title = 'AI 生成中', stages = DEFAULT_STAGES, variant = 'overlay',
}) {
  const [sec, setSec] = useState(0);
  useEffect(() => {
    setSec(0);
    const id = setInterval(() => setSec((s) => s + 1), 1000);
    return () => clearInterval(id);
  }, []);

  let stage = stages[0][1];
  for (const [after, text] of stages) {
    if (sec >= after) stage = text;
  }

  if (variant === 'compact') {
    return (
      <span className="ai-progress-compact" role="status" aria-live="polite">
        <LoadingOutlined />
        <span className="ai-progress-stage">{stage}</span>
        <span className={`ai-progress-time${sec >= 30 ? ' is-slow' : ''}`}>{sec} 秒</span>
      </span>
    );
  }

  return (
    <div className="ai-progress" role="status" aria-live="polite">
      <div className="ai-progress-card">
        <div className="ai-progress-title"><LoadingOutlined /> {title}</div>
        <div className="ai-progress-stage">{stage}</div>
        <div className="ai-progress-bar" aria-hidden="true" />
        <div className={`ai-progress-time${sec >= 30 ? ' is-slow' : ''}`}>
          已用时 {sec} 秒 · 通常 10～30 秒
        </div>
      </div>
    </div>
  );
}
