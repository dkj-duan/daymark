/* 小说 AI 面板：动作浮层（续写/起草细纲/存档/审查/提炼）+ 选区右键菜单 +
   选区改写预览（复用笔记 nai-* 样式）。写入编排都在 Workspace.runAi，这里只发起。 */
import React, { forwardRef, useEffect, useImperativeHandle, useLayoutEffect, useRef, useState } from 'react';
import { Button, Modal } from 'antd';
import {
  ArrowUpOutlined, CloseOutlined, CopyOutlined, FileDoneOutlined, FormOutlined,
  HighlightOutlined, LoadingOutlined, QuestionCircleOutlined, SafetyOutlined,
  ShrinkOutlined, StopOutlined, SwapOutlined, TranslationOutlined, UndoOutlined,
  UnorderedListOutlined,
} from '@ant-design/icons';

const CTX_ACTIONS = [
  { key: 'polish', icon: <HighlightOutlined />, label: '润色文笔' },
  { key: 'shorten', icon: <ShrinkOutlined />, label: '更精炼' },
  { key: 'expand', icon: <FormOutlined />, label: '扩写细节' },
  { key: 'translate', icon: <TranslationOutlined />, label: '翻译' },
];
const REWRITE = new Set(['polish', 'shorten', 'expand', 'restyle', 'translate']);

const NovelAiBar = forwardRef(function NovelAiBar({
  open, chapterId, getAiSelection, noKey, running,
  preview, onApplySel, onDiscardSel,
  onRun, onClose, go,
}, ref) {
  const [prompt, setPrompt] = useState('');
  const [ctx, setCtx] = useState(null);
  const [ctxPos, setCtxPos] = useState(null);
  const ctxRef = useRef(null);
  const selRef = useRef(null);

  /* 右键菜单定位：隐藏渲染→实测尺寸→下方放不下向上翻→二次校准 */
  useLayoutEffect(() => {
    if (!ctx) { setCtxPos(null); return undefined; }
    const place = () => {
      const el = ctxRef.current;
      if (!el) return;
      const r = el.getBoundingClientRect();
      const below = window.innerHeight - ctx.y - 8;
      let y;
      if (r.height <= below) y = ctx.y;
      else if (ctx.y - 8 >= r.height) y = Math.max(8, ctx.y - r.height - 8);
      else y = Math.max(8, Math.min(ctx.y, window.innerHeight - r.height - 8));
      const x = Math.max(8, Math.min(ctx.x, window.innerWidth - r.width - 8));
      setCtxPos((old) => (old && old.x === x && old.y === y ? old : { x, y }));
    };
    place();
    const raf = requestAnimationFrame(place);
    return () => cancelAnimationFrame(raf);
  }, [ctx]);

  useEffect(() => {
    if (!ctx) return undefined;
    const close = () => setCtx(null);
    const onDown = (e) => { if (!e.target.closest?.('.nai-ctx')) close(); };
    const onKey = (e) => { if (e.key === 'Escape') close(); };
    window.addEventListener('mousedown', onDown, true);
    window.addEventListener('keydown', onKey);
    window.addEventListener('scroll', close, true);
    return () => {
      window.removeEventListener('mousedown', onDown, true);
      window.removeEventListener('keydown', onKey);
      window.removeEventListener('scroll', close, true);
    };
  }, [ctx]);

  useImperativeHandle(ref, () => ({
    openContextMenu(x, y) {
      selRef.current = getAiSelection?.() || null;
      if (!selRef.current?.text) return;   // 无选区不接管
      setCtx({ x: Number.isFinite(x) ? x : 100, y: Number.isFinite(y) ? y : 100 });
    },
  }), [getAiSelection]);

  const sendCustom = () => {
    const p = prompt.trim();
    if (!p || running) return;
    setPrompt('');
    onRun('continue', { prompt: p });   // 自定义指令=带要求的续写
  };

  const runCtx = (a) => {
    const aiSel = selRef.current;
    setCtx(null);
    onRun(a.key, { aiSel, selection: aiSel?.text || '' });
  };

  const copySel = async () => {
    const t = selRef.current?.text || '';
    setCtx(null);
    try { await navigator.clipboard.writeText(t); } catch { /* ignore */ }
  };

  const spark = (
    <svg className="nai-spark" viewBox="0 0 24 24" width="16" height="16"
         fill="currentColor" aria-hidden="true">
      <path d="M12 2.5l2.3 6.4 6.2 2.6-6.2 2.6L12 20.5l-2.3-6.4-6.2-2.6 6.2-2.6L12 2.5z" />
    </svg>
  );

  return (
    <>
      {open && (
        <div className="nai-layer">
          <div className="nai-mask" onClick={onClose} />
          <div className="nai-panel" role="dialog" aria-label="小说 AI 助手">
            <div className="nai-inputrow">
              {spark}
              <input className="nai-input" autoFocus placeholder="告诉 AI 接着写什么…"
                     value={prompt} maxLength={2000}
                     onChange={(e) => setPrompt(e.target.value)}
                     onKeyDown={(e) => {
                       if (e.key === 'Enter' && !e.nativeEvent.isComposing) sendCustom();
                     }} />
              <button className="nai-send" onClick={sendCustom}
                      disabled={!prompt.trim() || running || noKey} aria-label="发送">
                <ArrowUpOutlined />
              </button>
            </div>
            {noKey ? (
              <div className="nai-nokey">
                <p>还没配置 AI：到「设置 → AI 设置」填好 API Key。</p>
                <Button size="small" type="primary"
                        onClick={() => go?.('#/settings?section=llm')}>去配置</Button>
              </div>
            ) : (
              <>
                <div className="nai-head"><span>本章 AI 操作</span></div>
                <ul className="nai-actions">
                  <li><button disabled={running || !chapterId}
                              onClick={() => onRun('continue')}>
                    <span className="nai-ico"><FormOutlined /></span>
                    <span className="nai-label">继续写作</span>
                    <span className="nai-tip">从光标处接写</span>
                  </button></li>
                  <li><button disabled={running || !chapterId}
                              onClick={() => onRun('chapter_card')}>
                    <span className="nai-ico"><FormOutlined /></span>
                    <span className="nai-label">起草细纲</span>
                    <span className="nai-tip">按前情与伏笔账本</span>
                  </button></li>
                  <li><button disabled={running || !chapterId}
                              onClick={() => onRun('archive')}>
                    <span className="nai-ico"><FileDoneOutlined /></span>
                    <span className="nai-label">生成本章存档</span>
                    <span className="nai-tip">摘要/人物变化/伏笔</span>
                  </button></li>
                  <li><button disabled={running || !chapterId}
                              onClick={() => onRun('review')}>
                    <span className="nai-ico"><SafetyOutlined /></span>
                    <span className="nai-label">一致性审查</span>
                    <span className="nai-tip">查人物/时间/规则/伏笔</span>
                  </button></li>
                  <li><button disabled={running || !chapterId}
                              onClick={() => onRun('extract_bible')}>
                    <span className="nai-ico"><UnorderedListOutlined /></span>
                    <span className="nai-label">提炼设定</span>
                    <span className="nai-tip">从正文补设定集</span>
                  </button></li>
                </ul>
                <div className="nai-foot">
                  提示：空行按空格或选中文字右键可随时召唤；写完一章记得「存档」
                </div>
              </>
            )}
          </div>
        </div>
      )}
      {ctx && (
        <div className="nai-ctx" role="menu" ref={ctxRef}
             style={{
               left: (ctxPos ?? ctx).x, top: (ctxPos ?? ctx).y,
               visibility: ctxPos ? 'visible' : 'hidden',
             }}>
          <button onClick={copySel}><CopyOutlined /> 复制</button>
          <div className="nai-ctx-sep" aria-hidden="true" />
          {CTX_ACTIONS.map((a) => (
            <button key={a.key} disabled={running} onClick={() => runCtx(a)}>
              {a.icon} {a.label}
            </button>
          ))}
          <button disabled={running}
                  onClick={() => { const s = selRef.current; setCtx(null); onRun('restyle', { aiSel: s, selection: s?.text || '', prompt: '更正式、书面化' }); }}>
            <SwapOutlined /> 更正式
          </button>
          <button disabled={running}
                  onClick={() => { const s = selRef.current; setCtx(null); onRun('restyle', { aiSel: s, selection: s?.text || '', prompt: '更口语、轻松一些' }); }}>
            <SwapOutlined /> 更口语
          </button>
        </div>
      )}
      {preview && (
        <Modal open title="AI 改写预览" width={720} onCancel={onDiscardSel}
               footer={[
                 <Button key="insert" onClick={() => onApplySel('after')}>插入到后面</Button>,
                 <Button key="replace" type="primary" onClick={() => onApplySel('replace')}>
                   替换选中内容
                 </Button>,
               ]}>
          <div className="nai-preview">
            {preview.failed && <div className="nai-prev-warn">AI 提前中断，以下仅为部分结果</div>}
            <div className="nai-prev-sec">
              <div className="nai-prev-head">原文（选中 {preview.aiSel?.text?.length || 0} 字）</div>
              <div className="nai-prev-body">{preview.aiSel?.text}</div>
            </div>
            <div className="nai-prev-sec">
              <div className="nai-prev-head">AI 结果（{preview.text.length} 字）</div>
              <div className="nai-prev-body nai-prev-ai">{preview.text}</div>
            </div>
          </div>
        </Modal>
      )}
    </>
  );
});

export default NovelAiBar;
