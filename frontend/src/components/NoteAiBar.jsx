/* 笔记 AI 写作助手：编辑页浮层（快捷操作 + 自定义指令条）+ 选区右键菜单。
   面板与「生成中 / 已插入」chip 的状态由本组件自洽持有。
   写入走 TipTap 原生命令：选区动作生成完先进预览（用户选替换或插入），
   无选区（续写/起草/空行召唤）**块级流式**直插编辑器——ProseMirror 文档模型下
   重复 insertContentAt 安全（vditor 的逐层嵌套问题不存在），块边界=空行/
   下一行是新块标记，围栏代码块内不切；撤销恢复快照正文。 */
import React, { forwardRef, useEffect, useImperativeHandle, useLayoutEffect, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import { Button, Modal, Space, Tooltip } from 'antd';
import {
  ArrowUpOutlined, CheckCircleFilled, CloseOutlined, CopyOutlined, FileTextOutlined,
  FormOutlined, HighlightOutlined, ExpandOutlined, QuestionCircleOutlined,
  SettingOutlined, ShrinkOutlined, StopOutlined, SwapOutlined,
  TranslationOutlined, UndoOutlined, UnorderedListOutlined,
} from '@ant-design/icons';
import { api } from '../lib/api.js';
import AiText from './AiText.jsx';

const POLL_MS = 250;   // 与 SSH AI 面板同节奏

const ACTIONS = [
  { key: 'continue', icon: <FormOutlined />, label: '继续写作', tip: '从光标处接着写' },
  { key: 'summarize', icon: <FileTextOutlined />, label: '总结', tip: '一段话总结' },
  { key: 'abstract', icon: <UnorderedListOutlined />, label: '摘要', tip: '提炼成要点列表' },
  { key: 'explain', icon: <QuestionCircleOutlined />, label: '解释一下', tip: '解释核心概念' },
  { key: 'translate', icon: <TranslationOutlined />, label: '翻译', tip: '自动中英互译' },
  { key: 'polish', icon: <HighlightOutlined />, label: '改进写作', tip: '修错别字与语病' },
  { key: 'shorten', icon: <ShrinkOutlined />, label: '更简短', tip: '删冗余留关键' },
  { key: 'expand', icon: <ExpandOutlined />, label: '更详细', tip: '补充解释与细节' },
];

const STYLE_PRESETS = [
  { label: '更正式', prompt: '更正式、书面化' },
  { label: '更口语', prompt: '更口语、轻松一些' },
];

/* 预览弹窗标题用的动作中文名：从 ACTIONS 派生，别再抄一份清单（restyle/custom 不在快捷按钮里） */
const ACTION_LABEL = {
  ...Object.fromEntries(ACTIONS.map((a) => [a.key, a.label])),
  restyle: '切换风格', custom: '自定义指令',
};

/* 右键菜单里的 AI 动作（都作用于选区；继续写作无选区语义不进右键） */
const CTX_ACTIONS = [
  { key: 'summarize', icon: <FileTextOutlined />, label: '总结' },
  { key: 'abstract', icon: <UnorderedListOutlined />, label: '摘要' },
  { key: 'explain', icon: <QuestionCircleOutlined />, label: '解释一下' },
  { key: 'translate', icon: <TranslationOutlined />, label: '翻译' },
  { key: 'polish', icon: <HighlightOutlined />, label: '改进写作' },
  { key: 'shorten', icon: <ShrinkOutlined />, label: '更简短' },
  { key: 'expand', icon: <ExpandOutlined />, label: '更详细' },
  { key: 'restyle', icon: <SwapOutlined />, label: '更正式', prompt: STYLE_PRESETS[0].prompt },
  { key: 'restyle', icon: <SwapOutlined />, label: '更口语', prompt: STYLE_PRESETS[1].prompt },
];

const SETTINGS_HASH = '#/settings?section=llm';
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

/* 浮层通用定位（右键菜单与 AI 面板共用一套，两处的手感必须一致）：
   候选位置按「越贴召唤点越优先」排——召唤点右下 → 翻上 → 翻左 → 左上，
   每个先钳进视口，再取第一个不压到浮着的胶囊/返回顶部的解；
   四个方向都躲不开，才把浮层沿最小位移推出障碍。先保贴手，再谈避让。 */
const floatingObstacles = (sel = '.nai-chip, .back-to-top') =>
  [...document.querySelectorAll(sel)]
    .map((n) => n.getBoundingClientRect())
    .filter((r) => r.width > 0 && r.height > 0);

function placeFloating({ w, h, x, y, obstacles = [] }) {
  const vw = window.innerWidth;
  const vh = window.innerHeight;
  const fit = (px, py) => ({
    x: Math.max(8, Math.min(px, vw - w - 8)),
    y: Math.max(8, Math.min(py, vh - h - 8)),
    w, h,
  });
  const cands = [fit(x, y), fit(x, y - h - 8), fit(x - w - 8, y), fit(x - w - 8, y - h - 8)];
  const clash = (c) => obstacles.some((o) => !(c.x + c.w <= o.x - 6 || c.x >= o.x + o.width + 6
    || c.y + c.h <= o.y - 6 || c.y >= o.y + o.height + 6));
  let best = cands.find((c) => !clash(c));
  if (!best) {
    best = cands[0];
    for (const o of obstacles) {
      if (!clash(best)) break;
      const up = best.y + best.h - o.y + 6;
      const down = o.y + o.height + 6 - best.y;
      best = up <= down ? fit(best.x, best.y - up) : fit(best.x, best.y + down);
    }
  }
  return best;
}

/* 改写类动作：预览的默认主按钮是「替换选中内容」；其余（总结/摘要/解释）默认「插入到后面」 */
const REWRITE_ACTIONS = new Set(['polish', 'shorten', 'expand', 'restyle', 'translate']);

const NoteAiBar = forwardRef(function NoteAiBar({
  open, uid, getAiSelection, getBody, resetBody, onUndoAi, onClose, go, message,
  summonPoint = null,
}, ref) {
  const [keyState, setKeyState] = useState('checking');   // checking | ok | nokey
  const [prompt, setPrompt] = useState('');
  const [running, setRunning] = useState(false);
  const [selLen, setSelLen] = useState(0);
  const [styleOpen, setStyleOpen] = useState(false);
  // {phase:'running', chars} | {phase:'done', chars, where}
  const [chip, setChip] = useState(null);
  // 预览确认：{action, prompt, sel, aiSel, text, failed}——选区动作生成完先预览再落
  const [preview, setPreview] = useState(null);
  const [ctx, setCtx] = useState(null);     // 右键菜单：光标原始点 {x, y}
  const [ctxPos, setCtxPos] = useState(null); // 实测尺寸后钳制的最终坐标
  const [panelPos, setPanelPos] = useState(null); // 面板贴光标时的最终坐标（null=角落老位置）
  const ctxRef = useRef(null);
  const panelRef = useRef(null);
  const stopRef = useRef(false);
  const aiSelRef = useRef(null);            // 打开面板/右键时的选区快照

  /* 打开时探测 key、快照一次选区（TipTap 的 selection 状态独立于 DOM 焦点，
     快照只为把「动作作用于哪段」在面板打开那一刻定死） */
  useEffect(() => {
    if (!open) return undefined;
    const cap = getAiSelection?.() || null;
    aiSelRef.current = cap;
    setSelLen((cap?.text || '').trim().length);
    setKeyState('checking');
    let alive = true;
    api('GET', '/api/ai/status')
      .then((d) => { if (alive) setKeyState(d.has_key ? 'ok' : 'nokey'); })
      .catch(() => { if (alive) setKeyState('ok'); });   // 探测挂了不拦人，让 POST 自己报错
    return () => { alive = false; };
  }, [open, getAiSelection]);

  /* 卸载 / 生成中切笔记：立刻停止，绝不能把内容插进另一篇 */
  useEffect(() => () => { stopRef.current = true; }, []);
  useEffect(() => {
    stopRef.current = true;
    setChip(null);
    setPreview(null);
    setRunning(false);
    setCtx(null);
  }, [uid]);

  /* 右键菜单定位：先隐藏渲染、量真实尺寸再交给 placeFloating（贴光标 + 避让 + 钳视口）。
     下一帧再校准一次，防图标/字体晚到导致的尺寸变化。
     配合 CSS max-height(100vh-16px)+内部滚动双保险。 */
  useLayoutEffect(() => {
    if (!ctx) { setCtxPos(null); return undefined; }
    const place = () => {
      const el = ctxRef.current;
      if (!el) return;
      const r = el.getBoundingClientRect();
      const best = placeFloating({ w: r.width, h: r.height, x: ctx.x, y: ctx.y,
                                   obstacles: floatingObstacles() });
      setCtxPos((old) => (old && old.x === best.x && old.y === best.y ? old : { x: best.x, y: best.y }));
    };
    place();
    const raf = requestAnimationFrame(place);   // 二次校准
    return () => cancelAnimationFrame(raf);
  }, [ctx]);

  /* 面板定位：空格/工具栏召唤时贴着光标出现（与右键菜单同一套算法）。
     拿不到光标位置就退回右上角的老位置。useLayoutEffect 在绘制前校正，
     所以不会「先在角落闪一下再跳过来」——也因此不能用 visibility:hidden
     预隐藏，那样输入框的 autoFocus 会拿不到焦点。
     keyState / selLen 会改变面板高度，一起进依赖重定位。 */
  useLayoutEffect(() => {
    if (!open || !summonPoint) { setPanelPos(null); return undefined; }
    const place = () => {
      const el = panelRef.current;
      if (!el) return;
      const r = el.getBoundingClientRect();
      const best = placeFloating({ w: r.width, h: r.height, x: summonPoint.x, y: summonPoint.y,
                                   obstacles: floatingObstacles() });
      setPanelPos((old) => (old && old.x === best.x && old.y === best.y ? old : { x: best.x, y: best.y }));
    };
    place();
    const raf = requestAnimationFrame(place);
    return () => cancelAnimationFrame(raf);
  }, [open, summonPoint, keyState, selLen]);

  /* 右键菜单开着时点到外面 / Esc / 滚动都关 */
  useEffect(() => {
    if (!ctx) return undefined;
    const close = () => setCtx(null);
    const onDown = (e) => {
      if (!e.target.closest?.('.nai-ctx')) close();
    };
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

  /* 供 NotesTab 在编辑器 contextmenu 事件里召唤（有选区才被转发过来） */
  useImperativeHandle(ref, () => ({
    openContextMenu(x, y) {
      aiSelRef.current = getAiSelection?.() || null;
      setCtx({
        x: Number.isFinite(x) ? x : 100,
        y: Number.isFinite(y) ? y : 100,
      });
    },
  }), [getAiSelection]);

  const stop = () => { stopRef.current = true; };

  const run = async (action, promptText = '', selOverride = null) => {
    if (running) return;
    stopRef.current = false;
    const aiSel = selOverride ?? getAiSelection?.() ?? aiSelRef.current ?? null;
    const selection = (aiSel?.text || '').trim();
    const streaming = !selection;      // 无选区 → 块级流式；有选区 → 预览确认
    const bodyBefore = streaming ? (getBody?.() ?? '') : null;
    setRunning(true);
    setChip({ phase: 'running', chars: 0, thinking: true, thinkChars: 0 });
    onClose?.();                       // 动作开始就收面板/菜单，进度交给 chip
    let full = '';
    let sent = 0;
    let buffer = '';
    let streamed = false;
    let failed = null;

    /* 流式切块：空行=硬边界；下一行是列表/标题/引用标记=软边界；
       围栏代码块内不切（fences 计数奇偶保护），防代码/表格被拆碎 */
    const fences = (s) => (s.match(/^[ \t]*```/gm) || []).length;
    const flushBlock = (md) => {
      const b = md.trim();
      if (!b) return;
      if (aiSel?.stream && aiSel.stream(b)) streamed = true;
    };
    const tryFlush = () => {
      for (;;) {
        let cut = -1;
        let take = 0;
        const hard = buffer.indexOf('\n\n');
        if (hard >= 0 && fences(buffer.slice(0, hard)) % 2 === 0) {
          cut = hard; take = 2;
        }
        if (cut < 0) {
          const m = buffer.match(/\n(?=(?:[-*+]\s|\d{1,9}[.)]\s|>\s|#{1,6}\s))/);
          if (m && m.index > 0 && fences(buffer.slice(0, m.index)) % 2 === 0) {
            cut = m.index; take = 1;
          }
        }
        if (cut < 0) break;
        flushBlock(buffer.slice(0, cut));
        buffer = buffer.slice(cut + take);
      }
    };

    try {
      const r0 = await api('POST', '/api/ai/chat', {
        scene: 'notes', action, uid,
        selection: selection.slice(0, 6000),
        prompt: String(promptText || '').slice(0, 2000),
      });
      for (;;) {
        if (stopRef.current) break;
        await sleep(POLL_MS);
        if (stopRef.current) break;
        const r = await api('GET',
          `/api/ai/chat/result?job_id=${encodeURIComponent(r0.job_id)}`);
        if (stopRef.current) break;
        const t = r.text || '';
        const think = r.reasoning || '';
        // 文本还没来、思考在涨 → 思考中；文本开始流 → 生成中
        const thinking = !t.length && !!think.length;
        if (streaming) {
          if (t.length > sent) {
            buffer += t.slice(sent);
            sent = t.length;
            tryFlush();
          }
        } else {
          full = t;
        }
        setChip({ phase: 'running', chars: t.length, thinking,
                  thinkChars: think.length });
        if (r.done) {
          if (r.error) failed = r.error;
          break;
        }
      }
    } catch (e) {
      failed = e.message;
    }
    setRunning(false);

    if (streaming) {
      flushBlock(buffer);              // 收尾：剩余缓冲整块落盘
      buffer = '';
      if (!streamed) {
        setChip(null);
        if (failed) message.error(failed.startsWith('AI') ? failed : `AI 出错了：${failed}`);
        else if (sent) message.error('编辑器不可用，内容未写入');
        return;
      }
      setChip({ phase: 'done', chars: sent, where: '已在光标处插入', undoBody: bodyBefore });
      if (failed) message.warning('AI 提前中断，仅写入收到的部分');
      return;
    }

    if (!full) {                       // 一个字都没拿到
      setChip(null);
      if (failed) message.error(failed.startsWith('AI') ? failed : `AI 出错了：${failed}`);
      return;
    }
    setChip(null);
    setPreview({ action, prompt: promptText || '', sel: selection,
                 aiSel, text: full, failed: !!failed });
  };

  /* 预览 → 替换选中内容：TipTap insertContentAt 原位替换（应用时校验选区没漂移） */
  const applyReplace = () => {
    if (!preview) return;
    const ok = preview.aiSel?.apply('replace', preview.text);
    if (!ok) {
      message.warning('选区内容已变化，无法原位替换——请用「插入到后面」或重新选择');
      return;
    }
    setPreview(null);
    setChip({ phase: 'done', chars: preview.text.length, where: '已替换选中内容' });
  };

  /* 预览 → 插入到选区后面 */
  const applyInsertAfter = () => {
    if (!preview) return;
    const ok = preview.aiSel?.apply('after', preview.text);
    if (!ok) {
      message.error('编辑器不可用，内容未写入');
      return;
    }
    setPreview(null);
    setChip({ phase: 'done', chars: preview.text.length, where: '已在选区后插入' });
  };

  const retryPreview = () => {
    if (!preview) return;
    const { action, prompt, aiSel } = preview;
    setPreview(null);
    run(action, prompt, aiSel);
  };

  const copyPreview = async () => {
    if (!preview) return;
    try {
      await navigator.clipboard.writeText(preview.text);
      message.success('已复制');
    } catch {
      message.error('复制失败');
    }
  };

  const undo = () => {
    if (chip?.undoBody != null) resetBody?.(chip.undoBody);   // 流式：恢复快照正文
    else onUndoAi?.();                                        // 预览应用：编辑器历史一步撤销
    setChip(null);
  };

  const sendCustom = () => {
    const p = prompt.trim();
    if (!p || running) return;
    setPrompt('');
    run('custom', p);
  };

  const runCtx = (a) => {
    const aiSel = aiSelRef.current;
    setCtx(null);
    run(a.key, a.prompt || '', aiSel);
  };

  const copySel = async () => {
    const text = aiSelRef.current?.text || '';
    setCtx(null);
    try {
      await navigator.clipboard.writeText(text);
      message.success('已复制');
    } catch {
      message.error('复制失败，请改用 Ctrl+C');
    }
  };

  const selectAll = () => {
    setCtx(null);
    try { document.execCommand('selectAll'); } catch { /* ignore */ }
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
          {/* 面板与右键菜单都要 Portal 到 body：.notes-full / .page 的入场动画把 transform
              留成了单位矩阵 matrix(1,0,0,1,0,0)，单位矩阵照样劫持 position: fixed——
              不 portal 时坐标是相对 .notes-full 算的，实测右偏一个侧栏宽、下偏一个顶栏高，
              贴着底部召唤还会溢出 .app-content 撑出全局滚动条。 */}
          {createPortal(
            <div
              className={`nai-panel${panelPos ? ' at-caret' : ''}`}
              role="dialog" aria-label="AI 写作助手" ref={panelRef}
              style={panelPos ? { left: panelPos.x, top: panelPos.y } : undefined}
            >
            <div className="nai-inputrow">
              {spark}
              <input
                className="nai-input" autoFocus
                placeholder="告诉 AI 写什么…"
                value={prompt} maxLength={2000}
                onChange={(e) => setPrompt(e.target.value)}
                onKeyDown={(e) => {
                  if (e.key === 'Enter' && !e.nativeEvent.isComposing) sendCustom();
                }}
                aria-label="告诉 AI 写什么"
              />
              <button
                className="nai-send" onClick={sendCustom}
                disabled={!prompt.trim() || running} aria-label="发送"
              >
                <ArrowUpOutlined />
              </button>
            </div>
            {keyState === 'nokey' ? (
              <div className="nai-nokey">
                <p>还没配置 AI：到「设置 → AI 设置」填好 API Key，
                  就能用续写、总结、翻译等功能。</p>
                <Button size="small" type="primary"
                        onClick={() => go?.(SETTINGS_HASH)}>去配置</Button>
              </div>
            ) : (
              <>
                {selLen > 0 && (
                  <div className="nai-selhint">
                    将作用于选中的 {selLen} 字；改写类可原位替换，总结类插在后面
                  </div>
                )}
                <div className="nai-head">
                  <span>编辑快捷操作</span>
                  <Tooltip title="AI 设置">
                    <button className="nai-gear" aria-label="AI 设置"
                            onClick={() => go?.(SETTINGS_HASH)}>
                      <SettingOutlined />
                    </button>
                  </Tooltip>
                </div>
                <ul className="nai-actions">
                  {ACTIONS.map((a) => (
                    <li key={a.key}>
                      <button disabled={running} onClick={() => run(a.key)}>
                        <span className="nai-ico">{a.icon}</span>
                        <span className="nai-label">{a.label}</span>
                        <span className="nai-tip">{a.tip}</span>
                      </button>
                    </li>
                  ))}
                  <li>
                    <button disabled={running} onClick={() => setStyleOpen((v) => !v)}>
                      <span className="nai-ico"><SwapOutlined /></span>
                      <span className="nai-label">切换风格</span>
                      <span className="nai-tip">{styleOpen ? '收起' : '更正式 / 更口语'}</span>
                    </button>
                    {styleOpen && (
                      <div className="nai-sub">
                        {STYLE_PRESETS.map((s) => (
                          <button key={s.label} disabled={running}
                                  onClick={() => run('restyle', s.prompt)}>
                            {s.label}
                          </button>
                        ))}
                      </div>
                    )}
                  </li>
                </ul>
                <div className="nai-foot">
                  提示：在空行按一下空格、或选中文字后点右键，都能随时召唤 AI
                </div>
              </>
            )}
            </div>,
            document.body,
          )}
        </div>
      )}
      {ctx && createPortal(
        <div
          className="nai-ctx" role="menu" aria-label="AI 处理选中文本"
          ref={ctxRef}
          style={{
            left: (ctxPos ?? ctx).x,
            top: (ctxPos ?? ctx).y,
            visibility: ctxPos ? 'visible' : 'hidden',   // 量到尺寸前不闪现
          }}
        >
          <button onClick={copySel}><CopyOutlined /> 复制</button>
          <button onClick={selectAll}><FileTextOutlined /> 全选</button>
          <div className="nai-ctx-sep" aria-hidden="true" />
          {CTX_ACTIONS.map((a, i) => (
            <button key={`${a.key}-${i}`} disabled={running} onClick={() => runCtx(a)}>
              {a.icon} {a.label}
            </button>
          ))}
        </div>,
        document.body,
      )}
      {/* 完成态胶囊只是上一次生成的回执——右键菜单一开就先让位，别和菜单叠在一起。
          生成中的那颗不藏：停止键要一直够得着，躲不开由上面的避障定位去让。 */}
      {chip && !(ctx && chip.phase === 'done') && (
        <div className={`nai-chip${chip.phase === 'running' ? ' is-busy' : ' is-done'}`}
             role="status" aria-live="polite">
          {chip.phase === 'running' ? (
            <>
              <span className="nai-chip-dot" aria-hidden="true" />
              <span className="nai-chip-label">
                {chip.thinking ? 'AI 思考中' : 'AI 生成中'}
              </span>
              {/* 一个字节都还没回来时不报「已生成 0 字」——那是故障观感，不是进度 */}
              {(chip.thinkChars || chip.chars) > 0 && (
                <span className="nai-chip-num">
                  {chip.thinking ? `已思考 ${chip.thinkChars} 字` : `已生成 ${chip.chars} 字`}
                </span>
              )}
              <button className="nai-chip-stop" onClick={stop}>
                <StopOutlined /> 停止
              </button>
            </>
          ) : (
            <>
              <CheckCircleFilled className="nai-chip-ok" />
              <span className="nai-chip-label">{chip.where}</span>
              <span className="nai-chip-num">{chip.chars} 字</span>
              <button onClick={undo}><UndoOutlined /> 撤销</button>
              <button className="nai-chip-x" aria-label="关闭提示"
                      onClick={() => setChip(null)}>
                <CloseOutlined />
              </button>
            </>
          )}
        </div>
      )}
      {preview && (
        <Modal
          open
          title={`AI 结果预览 · ${ACTION_LABEL[preview.action] || preview.action}`}
          width={1100}
          onCancel={() => setPreview(null)}
          footer={
            <Space wrap>
              <Button onClick={copyPreview}>复制</Button>
              <Button onClick={retryPreview}>重试</Button>
              <Button type={REWRITE_ACTIONS.has(preview.action) ? 'default' : 'primary'}
                      onClick={applyInsertAfter}>
                插入到后面
              </Button>
              <Button type={REWRITE_ACTIONS.has(preview.action) ? 'primary' : 'default'}
                      onClick={applyReplace}>
                替换选中内容
              </Button>
            </Space>
          }
        >
          {/* 左右分栏沿用周报/日志润色对比那一套（.gen-diff-*）；两栏都走 AiText，
              否则模型返回的 **加粗** 会原样显示成星号。
              外面套一层固定高度的壳：弹窗尺寸不随内容长短变，两栏各自内部滚动。 */}
          <div className="nai-diff-shell">
            {preview.failed && (
              <div className="gen-diff-warn">AI 提前中断，以下仅为收到的部分结果</div>
            )}
            <div className="gen-diff-grid nai-diff-grid">
              <div className="gen-diff-col">
                <div className="gen-diff-label">选中原文 · {preview.sel.length} 字</div>
                <div className="gen-diff-body"><AiText text={preview.sel} /></div>
              </div>
              <div className="gen-diff-col">
                <div className="gen-diff-label">AI 结果 · {preview.text.length} 字</div>
                <div className="gen-diff-body"><AiText text={preview.text} /></div>
              </div>
            </div>
          </div>
        </Modal>
      )}
    </>
  );
});

export default NoteAiBar;
