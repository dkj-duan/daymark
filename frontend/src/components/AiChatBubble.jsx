/* AI 生成过程对话泡（小说生成/写整章共用）：
   悬浮泡钮 + 聊天窗（思考灰字/正文白字/live 光标）。
   滚动为"贴底跟随"：用户在底部时自动滚到最新；往上翻了不打断，
   并浮出「最新」按钮可跳回。 */
import React, { useEffect, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import { CloseOutlined, DownOutlined } from '@ant-design/icons';

function FoldBody({ text, live }) {
  const t = String(text || '');
  const [open, setOpen] = useState(false);
  // 生成中始终展开（流式）；完成后仅超长正文折叠，普通输出完整显示
  if (live || t.length <= 400) {
    return (
      <div className="nwg-msg-text">
        {t}{live && <span className="nwg-caret" />}
      </div>
    );
  }
  let cut = t.lastIndexOf('\n', 280);
  if (cut < 120) cut = t.lastIndexOf('。', 280);
  if (cut < 120) cut = 280;
  else cut += 1;
  return (
    <div className="nwg-msg-fold">
      {!open ? (
        <>
          <div className="nwg-msg-text dim">{t.slice(0, cut).trimEnd()}…</div>
          <button type="button" className="nwg-fold-btn"
                  onClick={() => setOpen(true)}>
            展开正文（{t.length} 字）
          </button>
        </>
      ) : (
        <>
          <div className="nwg-msg-text">{t}</div>
          <button type="button" className="nwg-fold-btn"
                  onClick={() => setOpen(false)}>收起</button>
        </>
      )}
    </div>
  );
}

function Msg({ m, live = false }) {
  return (
    <div className={`nwg-msg${live ? ' live' : ''}`}>
      <div className="nwg-msg-label">{m.label}{live ? ' · 正在生成' : ''}</div>
      {m.events && m.events.length > 0 && (
        <div className="nwg-tools">
          {m.events.map((ev, i) => (
            <div className={`nwg-tool${ev.ok ? '' : ' err'}`} key={i}>
              <span>{ev.write ? '✍' : '⚡'}</span>
              <code className="nwg-tool-name">{ev.name}</code>
              <span className="nwg-tool-args">{ev.args_brief}</span>
              <span className="nwg-tool-meta">
                {ev.cached ? '缓存 · ' : ''}{ev.ok ? '' : '失败 · '}{ev.ms}ms
              </span>
            </div>
          ))}
        </div>
      )}
      {m.reasoning && <div className="nwg-msg-think">{m.reasoning}</div>}
      {m.text && <FoldBody text={m.text} live={live} />}
    </div>
  );
}

export default function AiChatBubble({ open, onToggle, live, messages = [],
                                       running = false, onStop, onUndo,
                                       onCommand, commandDisabled = false,
                                       commandPlaceholder = '输入指令，如：写整章 / 审查 / 润色 / 把冲突改激烈…',
                                       label = 'AI 的思考与输出' }) {
  const bodyRef = useRef(null);
  const stickRef = useRef(true);
  const [atBottom, setAtBottom] = useState(true);

  /* 收起时的状态气泡：有正文→生成中，只有思考→思考中 */
  const phase = !running ? null
    : (live?.text) ? '生成中'
      : (live?.reasoning) ? '思考中' : '正在连接…';

  /* 贴底跟随：内容更新时只有原本就在底部才滚下去 */
  useEffect(() => {
    const el = bodyRef.current;
    if (el && stickRef.current) el.scrollTop = el.scrollHeight;
  }, [live, messages, open]);

  const onScroll = () => {
    const el = bodyRef.current;
    if (!el) return;
    const near = el.scrollHeight - el.scrollTop - el.clientHeight < 60;
    stickRef.current = near;
    setAtBottom(near);
  };
  const jumpBottom = () => {
    const el = bodyRef.current;
    stickRef.current = true;
    setAtBottom(true);
    if (el) el.scrollTop = el.scrollHeight;
  };

  /* 挂到 body：向导卡片带 transform 动画 + overflow:hidden，
     会接管 position:fixed 的包含块并裁掉浮层，导致聊天窗被切角 */
  return createPortal(
    <>
      {!open && phase && (
        <div className="nwg-status" onClick={onToggle} role="status"
             title="点击查看 AI 的思考与输出">
          <span className="nwg-status-dot" />
          {phase}
        </div>
      )}
      <button className={`nwg-bubble${open ? ' open' : ''}`}
              onClick={onToggle}
              title={open ? '收起过程' : '看 AI 的思考与输出'}
              aria-label="AI 生成过程">
        {open ? <CloseOutlined /> : (
          <span className="nwg-bubble-dots"><i /><i /></span>
        )}
      </button>
      {open && (
        <div className="nwg-chat">
          <div className="nwg-chat-head">
            <span>{label}</span>
            <span className="nwg-chat-ops">
              {running && onStop && (
                <button onClick={onStop}>停止</button>)}
              {!running && onUndo && (
                <button onClick={onUndo}>撤销本次写入</button>)}
            </span>
          </div>
          <div className="nwg-chat-body" ref={bodyRef} onScroll={onScroll}>
            {messages.map((m, i) => <Msg key={i} m={m} />)}
            {live ? <Msg m={live} live /> : null}
            {!live && !messages.length && (
              <div className="nwg-msg-label">
                {running ? '正在连接模型…' : '等待生成…'}
              </div>
            )}
            {!atBottom && (
              <button className="nwg-jump" onClick={jumpBottom}>
                <DownOutlined /> 回到最新
              </button>
            )}
          </div>
          {onCommand && (
            <div className="nwg-chat-cmd">
              <input disabled={running || commandDisabled} placeholder={commandPlaceholder}
                     onKeyDown={(e) => {
                       if (e.key === 'Enter' && !e.shiftKey) {
                         const v = e.currentTarget.value.trim();
                         if (!v) return;
                         e.preventDefault();
                         onCommand(v);
                         e.currentTarget.value = '';
                       }
                     }} />
            </div>
          )}
        </div>
      )}
    </>,
    document.body,
  );
}
