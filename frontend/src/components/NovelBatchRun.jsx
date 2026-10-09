/* 批量生成 / 重写 · 整页动画面板
   覆盖编辑区：顶部进度 + 阶段时间轴，正文区流式展示每一步产出
   （细纲 / 正文 / 评审 / 润色 / 存档），完成一步卡片翻入、内容淡入。 */
import React, { useEffect, useRef } from 'react';
import { CheckOutlined, StopOutlined, CloseOutlined } from '@ant-design/icons';

const STEPS = ['细纲', '正文', '评审', '润色', '存档'];

function StepCard({ msg, index }) {
  return (
    <article className="nbr-card" style={{ animationDelay: `${Math.min(index, 4) * 60}ms` }}>
      <header>
        <i><CheckOutlined /></i>
        <span>{msg.label}</span>
      </header>
      {msg.reasoning && <div className="nbr-think">{msg.reasoning}</div>}
      {msg.text && (
        <pre className="nbr-text">{msg.text}</pre>
      )}
    </article>
  );
}

export default function NovelBatchRun({
  batch, onStop, onMinimize, visible = true,
}) {
  const scrollRef = useRef(null);
  const live = batch?.live || null;
  const msgs = batch?.messages || [];
  const running = !!(batch && !batch.done);
  const steps = batch?.rewrite ? ['回滚', ...STEPS] : STEPS;
  const phaseIdx = running && batch?.phase
    ? steps.indexOf(batch.phase) : -1;
  const pct = batch?.total
    ? Math.min(100, Math.round(
      ((batch.done_ch + (phaseIdx >= 0 ? 0.5 : 0)) / Math.max(1, batch.total)) * 100))
    : 0;

  useEffect(() => {
    const el = scrollRef.current;
    if (el) el.scrollTop = el.scrollHeight;
  }, [msgs.length, live?.text, live?.reasoning]);

  if (!batch) return null;

  return (
    <div className={`nbr${visible ? ' show' : ''}`}>
      <div className="nbr-top">
        <div className="nbr-top-l">
          <div className="nbr-title">
            {batch.rewrite ? '批量重写' : '批量生成'}
            <span className="nbr-cur">{batch.current_title || '准备中…'}</span>
          </div>
          <div className="nbr-meta">
            第 <b>{Math.min(batch.done_ch + 1, batch.total || 1)}</b> / {batch.total} 章
            {batch.chars ? <> · <b>{batch.chars.toLocaleString()}</b> 字</> : null}
            {batch.issues?.length
              ? <> · <b className="warn">{batch.issues.length}</b> 问题</> : null}
          </div>
        </div>
        <div className="nbr-top-ops">
          {running && (
            <button className="nbr-stop" onClick={onStop}>
              <StopOutlined /> 停止
            </button>
          )}
          {onMinimize && (
            <button className="nbr-min" title="收起，继续后台跑"
                    onClick={onMinimize}>
              <CloseOutlined />
            </button>
          )}
        </div>
      </div>

      <div className="nbr-track"><span style={{ width: `${pct}%` }} /></div>

      <div className="nbr-steps">
        {steps.map((s, i) => {
          const st = !running && batch.done && !batch.error ? 'done'
            : phaseIdx < 0 ? 'wait'
              : i < phaseIdx ? 'done' : i === phaseIdx ? 'doing' : 'wait';
          return (
            <div key={s} className={`nbr-step ${st}`}>
              <span className="nbr-step-ico">
                {st === 'done' ? <CheckOutlined /> : i + 1}
              </span>
              <span className="nbr-step-label">{s}</span>
              {st === 'doing' && (
                <span className="nbr-dots"><i /><i /><i /></span>
              )}
              {i < steps.length - 1 && <span className="nbr-step-line" />}
            </div>
          );
        })}
      </div>

      <div className="nbr-body" ref={scrollRef}>
        {msgs.map((m, i) => <StepCard key={i} msg={m} index={i} />)}
        {live && (
          <article className="nbr-card live">
            <header>
              <i className="spin"><span className="nbr-dots"><i /><i /><i /></span></i>
              <span>{live.label || batch.phase || '生成中'}…</span>
            </header>
            {live.reasoning && <div className="nbr-think">{live.reasoning}</div>}
            {live.text
              ? <pre className="nbr-text">{live.text}<span className="nbr-caret" /></pre>
              : (!live.reasoning && <div className="nbr-wait">正在连接模型…</div>)}
          </article>
        )}
        {!live && !msgs.length && running && (
          <div className="nbr-wait">正在连接模型…</div>
        )}
        {batch.error && (
          <div className="nbr-error">{batch.error}</div>
        )}
        {!running && !batch.error && (
          <div className="nbr-done">
            <CheckOutlined />
            <span>已完成 {batch.done_ch} / {batch.total} 章</span>
          </div>
        )}
      </div>
    </div>
  );
}
