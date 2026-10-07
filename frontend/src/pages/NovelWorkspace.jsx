/* 小说工作台：左=章节树 · 中=ChapterEditor（正文状态内聚，敲字不重渲染页面壳，
   这是输入法不打断的关键）· 右=设定集/大纲/细纲/存档 四 tab。
   AI 流程：写整章（块级流式）→ 存档（JSON→右栏确认写回）→ 审查；批量在后端串行。 */
import React, {
  memo, useCallback, useEffect, useImperativeHandle, useRef, useState,
} from 'react';
import { App as AntApp, Button, Dropdown, InputNumber, Modal, Switch, Tooltip } from 'antd';
import {
  ArrowLeftOutlined, CheckOutlined, CloseOutlined, DeleteOutlined,
  OrderedListOutlined, SearchOutlined,
  FileDoneOutlined, FormOutlined, MoreOutlined, PlusOutlined, SafetyOutlined,
  UpOutlined, DownOutlined,
} from '@ant-design/icons';
import { api } from '../api.js';
import TiptapEditor from '../components/TiptapEditor.jsx';
import NovelSidePanel from '../components/NovelSidePanel.jsx';
import NovelGenesis from '../components/NovelGenesis.jsx';
import AiChatBubble from '../components/AiChatBubble.jsx';
import NovelAiBar from '../components/NovelAiBar.jsx';

const AUTOSAVE_MS = 1500;
const POLL_MS = 400;
const ACTION_LABELS = {
  gen_chapter: '写整章', continue: '继续写作', chapter_card: '起草细纲',
  archive: '本章存档', review: '一致性审查', synopsis_draft: '起草总纲',
  volume_summary: '汇总卷纲', extract_bible: '提炼设定', fix_issue: '修复问题',
  polish: '润色', shorten: '更精炼', expand: '扩写', restyle: '切换风格',
  translate: '翻译',
};
const MORE_ITEMS = [
  { key: 'batch', label: '批量生成' },
  { key: 'export', label: '导出' },
];
const BATCH_STEPS = ['细纲', '正文', '存档', '审查'];
const LENGTH_PRESETS = [
  { value: 'short', label: '短篇', desc: '1 卷 · 6-10 章 · 2-3 万字' },
  { value: 'medium', label: '中篇', desc: '2-3 卷 · 10-30 万字' },
  { value: 'long', label: '长篇', desc: '3-4 卷 · 50 万字以上' },
];
const STYLE_PRESETS = [
  { value: 'fanqie', label: '番茄爽文',
    desc: '强冲突开场 · 满足点密集 · 悬念钩子 · 网文节奏' },
  { value: 'zhihu', label: '知乎短篇',
    desc: '第一人称 · 「」对话 · 冷峻短句 · 强情绪反转' },
  { value: 'literary', label: '通用文学',
    desc: '语言准确 · 人物真实 · 张弛有度' },
];
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

/* ---------- 章节编辑器：正文/保存/选区桥全部内聚，父组件零敲字渲染 ---------- */
const ChapterEditor = memo(function ChapterEditor({
  chapterId, initialBody, onDirty, onSaved, apiRef, readOnly,
}) {
  const { message } = AntApp.useApp();
  const edRef = useRef(null);        // TipTap 实例
  const mdRef = useRef(initialBody || '');
  const dirtyRef = useRef(false);
  const timerRef = useRef(null);
  const [dirty, setDirty] = useState(false);
  const [saving, setSaving] = useState(false);
  const [savedAt, setSavedAt] = useState(0);

  const flush = useCallback(async () => {
    clearTimeout(timerRef.current); timerRef.current = null;
    if (!chapterId || !dirtyRef.current) return true;
    setSaving(true);
    try {
      const d = await api('PUT', `/api/novels/chapters/${chapterId}`,
        { body: mdRef.current });
      dirtyRef.current = false;
      setDirty(false);
      setSavedAt(Date.now());
      onSaved?.(d.chapter);
      return true;
    } catch (e) {
      message.error(`保存失败：${e.message}`);
      return false;
    } finally { setSaving(false); }
  }, [chapterId, onSaved, message]);

  const schedule = useCallback(() => {
    clearTimeout(timerRef.current);
    timerRef.current = setTimeout(() => { flush(); }, AUTOSAVE_MS);
  }, [flush]);

  const onChange = useCallback((md) => {
    mdRef.current = md;
    if (!dirtyRef.current) { dirtyRef.current = true; setDirty(true); onDirty?.(); }
    schedule();
  }, [schedule, onDirty]);

  /* 选区/流式桥（同笔记页模式），供父级 AI 编排使用 */
  const sel = useCallback(() => {
    const ed = edRef.current;
    if (!ed || ed.isDestroyed) return null;
    const { from, to, empty } = ed.state.selection;
    const text = empty ? '' : ed.state.doc.textBetween(from, to, '\n\n');
    let streamPos = null;
    return {
      text,
      empty,
      apply(mode, md) {
        if (!ed || ed.isDestroyed) return false;
        const size = ed.state.doc.content.size;
        const f = Math.min(from, size); const t = Math.min(to, size);
        if (mode === 'replace') {
          if (empty || ed.state.doc.textBetween(f, t, '\n\n') !== text) return false;
          ed.chain().focus().insertContentAt({ from: f, to: t }, md).run();
          return true;
        }
        if (mode === 'after') {
          ed.chain().focus().insertContentAt(t, `\n\n${md}\n`).run();
          return true;
        }
        ed.chain().focus().insertContentAt(f, md).run();
        return true;
      },
      stream(md) {
        if (!ed || ed.isDestroyed) return false;
        // 每块落成独立段落：字符串直插会被并进当前段，段界全丢（存回库是一整坨）。
        // 一次只传一个节点——tiptap 对「数组」会走 nodeFromJSON，收到真 Node 对象
        // 直接抛错并被它的 try/catch 吞掉，表现为只有第一句写得进去。
        const parts = String(md || '').split(/\n+/)
          .map((s) => s.replace(/\r/g, '')).filter((s) => s.trim());
        if (!parts.length) return false;
        const schema = ed.state.schema;
        const size = ed.state.doc.content.size;
        if (streamPos == null) streamPos = Math.min(empty ? from : to, size);

        let ok = false;
        for (const text of parts) {
          const at = Math.min(streamPos, ed.state.doc.content.size);
          const $at = ed.state.doc.resolve(at);
          const before = ed.state.doc.content.size;
          if ($at.parent.type.name === 'paragraph' && $at.parent.content.size === 0) {
            // 新开章的首块：填进空段落（另起段会多一行空行）
            ed.chain().insertContentAt(at, schema.text(text)).run();
          } else {
            // 插到顶层块之后的块边界；depth 0 表示已在块边界
            const pos = $at.depth === 0 ? at : $at.after(1);
            ed.chain().insertContentAt(
              pos, schema.node('paragraph', null, schema.text(text))).run();
          }
          const changed = ed.state.doc.content.size - before;
          if (changed <= 0) break;      // 插不进去就停，别把后面的块也带崩
          streamPos += changed;
          ok = true;
        }
        return ok;
      },
    };
  }, []);

  /* Git 式修复预览：原文划除保留原位 + AI 改写绿字紧随，
     采纳=删原文去标记；撤销=删改写恢复原文。全程一个事务链，Ctrl+Z 可退 */
  const applyFixPreview = useCallback((original, newText) => {
    const ed = edRef.current;
    if (!ed || ed.isDestroyed || !original) return false;
    // 正文纯文本（段间补 \n，跨段引用才对得上）+ 每段文本的文档坐标
    let full = '';
    const spans = [];
    ed.state.doc.descendants((node, pos) => {
      if (node.isBlock) { if (full) full += '\n'; return true; }
      if (node.isText) {
        spans.push({ start: full.length, pos, len: node.text.length });
        full += node.text;
      }
      return true;
    });
    const findRange = (needle) => {
      const hit = full.indexOf(needle);
      if (hit >= 0) return [hit, hit + needle.length];
      // 兜底：审查引用回来的空白/换行常与正文不一致，按去空白的内容再定位
      let nfull = '';
      const map = [];
      for (let i = 0; i < full.length; i += 1) {
        if (!/\s/.test(full[i])) { nfull += full[i]; map.push(i); }
      }
      const nq = needle.replace(/\s+/g, '');
      const ni = nq ? nfull.indexOf(nq) : -1;
      if (ni < 0) return null;
      return [map[ni], map[ni + nq.length - 1] + 1];
    };
    const range = findRange(original);
    if (!range) return false;
    const [idx, endIdx] = range;
    let from = null; let to = null;
    for (const sp of spans) {
      if (from === null && idx < sp.start + sp.len && idx >= sp.start) {
        from = sp.pos + (idx - sp.start);
      }
      if (to === null && endIdx <= sp.start + sp.len && endIdx > sp.start) {
        to = sp.pos + (endIdx - sp.start);
      }
    }
    if (from === null || to === null) return false;
    const paras = String(newText || '').split(/\n+/)
      .map((t) => t.trim()).filter(Boolean);
    const insNodes = paras.map((t) => ({
      type: 'paragraph',
      content: [{ type: 'text', text: t, marks: [{ type: 'fixIns' }] }],
    }));
    ed.chain().focus()
      .insertContentAt({ from, to }, [
        { type: 'text', text: original, marks: [{ type: 'fixDel' }] },
        ...insNodes,
      ]).run();
    dirtyRef.current = true; setDirty(true); onDirty?.(); schedule();
    return true;
  }, [onDirty, schedule]);

  const collectFixRanges = useCallback(() => {
    const del = []; const ins = [];
    edRef.current?.state.doc.descendants((node, pos) => {
      const names = (node.marks || []).map((m) => m.type.name);
      if (names.includes('fixDel')) del.push([pos, pos + node.nodeSize]);
      if (names.includes('fixIns')) ins.push([pos, pos + node.nodeSize]);
      return true;
    });
    return { del, ins };
  }, []);

  const acceptFix = useCallback(() => {
    const ed = edRef.current;
    if (!ed || ed.isDestroyed) return false;
    const { del, ins } = collectFixRanges();
    let ch = ed.chain().focus();
    ins.sort((a, b) => b[0] - a[0]).forEach(([f, t]) => {
      ch = ch.setTextSelection({ from: f, to: t }).unsetMark('fixIns');
    });
    del.sort((a, b) => b[0] - a[0]).forEach(([f, t]) => {
      ch = ch.deleteRange({ from: f, to: t });
    });
    ch.run();
    dirtyRef.current = true; setDirty(true); onDirty?.(); schedule();
    return true;
  }, [collectFixRanges, onDirty, schedule]);

  const revertFix = useCallback(() => {
    const ed = edRef.current;
    if (!ed || ed.isDestroyed) return false;
    const { del, ins } = collectFixRanges();
    let ch = ed.chain().focus();
    ins.sort((a, b) => b[0] - a[0]).forEach(([f, t]) => {
      ch = ch.deleteRange({ from: f, to: t });
    });
    del.sort((a, b) => b[0] - a[0]).forEach(([f, t]) => {
      ch = ch.setTextSelection({ from: f, to: t }).unsetMark('fixDel');
    });
    ch.run();
    dirtyRef.current = true; setDirty(true); onDirty?.(); schedule();
    return true;
  }, [collectFixRanges, onDirty, schedule]);

  useImperativeHandle(apiRef, () => ({
    flush,
    sel,
    markdown: () => mdRef.current,
    applyFixPreview,
    acceptFix,
    revertFix,
    replaceText: (original, md) => {   // 审查修复：原句替换（首个匹配）
      const cur = mdRef.current || '';
      const idx = cur.indexOf(original);
      if (idx < 0) return false;
      const next = cur.slice(0, idx) + md + cur.slice(idx + original.length);
      mdRef.current = next;
      try { edRef.current?.commands.setContent(next); } catch { /* ignore */ }
      dirtyRef.current = true; setDirty(true); onDirty?.();
      schedule();
      return true;
    },
    reset: (md) => {          // AI 撤销：恢复快照正文
      mdRef.current = md;
      try { edRef.current?.commands.setContent(md); } catch { /* ignore */ }
      dirtyRef.current = true; setDirty(true); onDirty?.();
      schedule();
    },
  }), [flush, sel, schedule, onDirty]);

  useEffect(() => () => {
    clearTimeout(timerRef.current);
  }, []);

  const status = readOnly ? '批量生成中 · 编辑已锁定'
    : saving ? '保存中…' : dirty ? '有改动未保存'
      : savedAt ? `已保存 ${new Date(savedAt).toLocaleTimeString()}` : '';

  return (
    <>
      {status && <span className="nw-status">{status}</span>}
      <TiptapEditor
        value={initialBody || ''}
        editable={!readOnly}
        toolbar={false}
        placeholder="本章正文…光标停在空行按空格召唤 AI，选中文字右键有菜单"
        onReady={(ed) => { edRef.current = ed; }}
        onChange={onChange}
        onSpaceSummon={() => { window.dispatchEvent(new CustomEvent('novel-ai-summon')); }}
        onContextMenuRelay={(e) => { window.dispatchEvent(
          new CustomEvent('novel-ai-ctx', { detail: { x: e.clientX, y: e.clientY } })); }}
        onAiToggle={() => { window.dispatchEvent(new CustomEvent('novel-ai-summon')); }}
      />
    </>
  );
});

/* ---------- 工作台 ---------- */
export default function NovelWorkspace({ uid, go }) {
  const { message } = AntApp.useApp();
  const [novel, setNovel] = useState(null);
  const [chapters, setChapters] = useState([]);
  const [bible, setBible] = useState([]);
  const [currentId, setCurrentId] = useState(null);
  const [loading, setLoading] = useState(true);
  const [aiOpen, setAiOpen] = useState(false);
  const [undoBody, setUndoBody] = useState(null);  // AI 写入前的正文快照（供撤销）
  const [aiLive, setAiLive] = useState(null);        // 当前 AI 调用的实时思考/输出
  const [chatOpen, setChatOpen] = useState(false);
  const [aiRunning, setAiRunning] = useState(false);
  const [archiveData, setArchiveData] = useState(null);
  const [issues, setIssues] = useState(null);
  const [aiDraft, setAiDraft] = useState(null);
  const [selPreview, setSelPreview] = useState(null);
  const [fixPreview, setFixPreview] = useState(null); // Git 式内联修复预览（标记在编辑器里）
  const [batchOpen, setBatchOpen] = useState(false);
  const [batch, setBatch] = useState(null);
  const [batchRange, setBatchRange] = useState({ from: 1, to: 0, auto_review: true });
  const [noKey, setNoKey] = useState(false);
  const [chQuery, setChQuery] = useState('');
  const [navOpen, setNavOpen] = useState(false);   // 左侧目录：窄轨常驻，点开浮层
  const [collapsedVols, setCollapsedVols] = useState(new Set());
  const [planJob, setPlanJob] = useState(null);   // {volume_idx, running, done, error, created}
  const [skipWizard, setSkipWizard] = useState(false);
  const [genesisOpen, setGenesisOpen] = useState(false);   // 工作台里重新打开「从简述生成全书」
  const edApiRef = useRef(null);       // ChapterEditor 暴露的编辑器 API
  const aiBarRef = useRef(null);
  const sidePanelRef = useRef(null);
  const stopAiRef = useRef(false);
  const batchPollRef = useRef(null);
  const batchDoneRef = useRef(0);      // 已完成章数，变了才刷新列表
  const chaptersRef = useRef([]);
  chaptersRef.current = chapters;

  /* ---------- 加载 ---------- */
  const load = useCallback(async () => {
    try {
      const d = await api('GET', `/api/novels/${uid}`);
      setNovel(d.novel);
      setChapters(d.chapters || []);
      setBible(d.bible || []);
      setCurrentId((cur) => cur || (d.chapters?.[0]?.id ?? null));
      api('GET', '/api/ai/status').then((r) => setNoKey(!r.has_key)).catch(() => {});
    } catch (e) { message.error(e.message); } finally { setLoading(false); }
  }, [uid, message]);
  useEffect(() => { load(); }, [load]);

  const chapter = chapters.find((c) => c.id === currentId) || null;
  // 审查结论：本次跑出来的优先；没跑过就读库里持久化的那版（null=从未审查）
  const reviewList = issues !== null ? issues
    : (chapter?.issues?.length ? chapter.issues : null);
  const chNo = (ch) => chapters.findIndex((c) => c.id === ch.id) + 1;
  const filteredChapters = chapters.filter((c) => !chQuery.trim()
    || (c.title || '').includes(chQuery.trim())
    || (c.outline || '').includes(chQuery.trim()));
  const batchRunning = !!(batch && !batch.done);
  const phaseIdx = batchRunning && batch.phase
    ? BATCH_STEPS.indexOf(batch.phase) : -1;
  const batchPct = batchRunning
    ? Math.min(100, Math.round(
      ((batch.done_ch + (phaseIdx >= 0 ? 0.5 : 0)) / Math.max(1, batch.total)) * 100))
    : 0;
  // 对话泡：AI 动作优先；批量跑批时换成批量的实时过程
  const bubbleLive = aiRunning ? aiLive
    : (batchRunning ? (batch.live || null) : aiLive);
  const bubbleMsgs = batchRunning && !aiRunning ? (batch.messages || []) : [];
  const bubbleLabel = batchRunning && !aiRunning
    ? '批量生成过程' : 'AI 的思考与输出';

  const onChapterSaved = useCallback((ch) => {
    // ch 为服务端返回的完整章节（含 word_count/status/card），全字段同步
    setChapters((old) => old.map((c) => (c.id === ch.id ? { ...c, ...ch } : c)));
  }, []);
  const onDirty = useCallback(() => {}, []);

  const switchChapter = async (id) => {
    if (id === currentId) { setNavOpen(false); return; }
    await edApiRef.current?.flush();
    setCurrentId(id);
    setArchiveData(null); setIssues(null); setAiDraft(null);
    setSelPreview(null); setUndoBody(null);
    setNavOpen(false);   // 选完章把目录收回窄轨，正文占满
  };

  /* 编辑器 → AI 面板的召唤事件（ChapterEditor 不感知面板） */
  useEffect(() => {
    const summon = () => setAiOpen(true);
    const ctx = (e) => aiBarRef.current?.openContextMenu(e.detail.x, e.detail.y);
    window.addEventListener('novel-ai-summon', summon);
    window.addEventListener('novel-ai-ctx', ctx);
    return () => {
      window.removeEventListener('novel-ai-summon', summon);
      window.removeEventListener('novel-ai-ctx', ctx);
    };
  }, []);

  /* ---------- AI 动作编排 ---------- */
  const splitBlocks = (() => {
    const fences = (s) => (s.match(/^[ \t]*```/gm) || []).length;
    return (buffer) => {
      const blocks = [];
      for (;;) {
        let cut = -1;
        // 第一个换行即段界（单/双换行都算）——小说生成禁了列表/标题/代码块，
        // 这样无论模型用单换行还是空行分段，编辑器里都是短段
        for (let i = 0; i < buffer.length; i++) {
          if (buffer.charCodeAt(i) === 10) {
            if (fences(buffer.slice(0, i)) % 2 === 0) cut = i;
            break;
          }
        }
        if (cut < 0) break;
        blocks.push(buffer.slice(0, cut));
        buffer = buffer.slice(cut + 1);
      }
      return { blocks, rest: buffer };
    };
  })();

  /* 模型只用单换行分段时（Markdown 渲染会合并成一段），统一升级为双换行 */
  const normParagraphs = (text) => {
    if (!text) return text;
    return text.split('```')
      .map((seg, i) => (i % 2 ? seg
        : seg.replace(/(?<!\n)\n(?!\n)/g, '\n\n')))
      .join('```');
  };

  /* 模型偶尔在正文末尾补一块「本章存档/新人物登记」元信息——只裁尾部短块，
     宁可漏留也不误删正文（与 novels.py strip_meta_tail 同规则） */
  const stripMetaTail = (md, limit = 4000) => {
    const t = md || '';
    const m = t.match(/\s*\n?(?:【本章存档[^】]*】|【存档[^】]*】|【新人物登记】)[\s\S]*$/);
    if (!m || t.length - m.index > limit) return t;
    return t.slice(0, m.index).replace(/\n+$/, '');
  };

  const runAi = async (action, opts = {}) => {
    if (aiRunning) return;
    if (batchRunning) { message.warning('批量生成进行中，先等它跑完'); return; }
    if (noKey) { message.warning('未配置 AI：请到「设置 → AI 设置」填写 API Key'); return; }
    const aiSel = opts.aiSel ?? edApiRef.current?.sel() ?? null;
    const selection = (opts.selection ?? (aiSel?.text || '')).trim();
    const needsChapter = ['gen_chapter', 'continue', 'archive', 'review',
      'chapter_card', 'fix_issue'].includes(action);
    if (needsChapter && !currentId) { message.warning('先选择一章'); return; }
    if (action === 'review' && archiveData) {
      // 存档没写回 → 新角色还没进名册，审查会把他们当"名册外人物"报出来
      message.warning('本章还有未写回的存档：建议先「确认写回」再审查，否则新人物会被误报');
    }
    stopAiRef.current = false;
    setAiLive(null);
    setAiRunning(true);
    const streaming = action === 'gen_chapter' || action === 'continue';
    const bodyBefore = streaming ? edApiRef.current?.markdown() : null;
    setAiLive(null);
    setChatOpen(true);                 // 生成过程直接在 AI 对话框显示
    setAiOpen(false);
    let sent = 0; let buffer = ''; let streamed = false;
    let full = ''; let failed = null;
    try {
      const r0 = await api('POST', '/api/novels/ai', {
        action, novel_uid: uid, chapter_id: currentId,
        selection: selection.slice(0, 6000),
        prompt: String(opts.prompt || '').slice(0, 2000),
      });
      for (;;) {
        if (stopAiRef.current) break;
        await sleep(POLL_MS);
        if (stopAiRef.current) break;
        const r = await api('GET',
          `/api/ai/chat/result?job_id=${encodeURIComponent(r0.job_id)}`);
        if (stopAiRef.current) break;
        const t = r.text || '';
        const think = r.reasoning || '';
        const thinking = !t.length && !!think.length;
        setAiLive({
          label: ACTION_LABELS[action] || action,
          text: t, reasoning: think,
        });
        if (streaming) {
          if (t.length > sent) {
            buffer += t.slice(sent); sent = t.length;
            const { blocks, rest } = splitBlocks(buffer);
            for (const b of blocks) {
              // 只去尾部空白：trim() 会吃掉段首两个全角空格（网文缩进）
              const piece = b.replace(/\r/g, '').replace(/\s+$/, '');
              if (piece && aiSel?.stream?.(piece)) streamed = true;
            }
            buffer = rest;
          }
        } else { full = t; }
        setAiLive({ label: ACTION_LABELS[action] || action,
                    text: t, reasoning: think });
        if (r.done) { if (r.error) failed = r.error; break; }
      }
    } catch (e) { failed = e.message; }
    setAiRunning(false);
    if (streaming) {
      const tail = buffer.replace(/\r/g, '').replace(/\s+$/, '');
      if (tail && aiSel?.stream?.(tail)) streamed = true;
      if (!streamed) {
        if (failed) message.error(`AI 出错了：${failed}`);
        else if (sent) message.error('编辑器不可用，内容未写入');
        return;
      }
      await edApiRef.current?.flush();
      const cur = edApiRef.current?.markdown() ?? '';
      const clean = stripMetaTail(cur);
      if (clean !== cur) {
        edApiRef.current?.reset(clean);
        await edApiRef.current?.flush();
      }
      setUndoBody(bodyBefore);
      if (failed) { message.warning('AI 提前中断，仅写入收到的部分'); return; }
      // 正文落库后自动审一次：顺序上排在「存档写回」之后就不会误报名册外人物
      if (action === 'gen_chapter' && !stopAiRef.current) {
        message.success('本章已写入，正在跑一致性审查…');
        autoReview(600);
      }
      return;
    }
    if (!full) {
      if (failed) message.error(`AI 出错了：${failed}`);
      return;
    }
    if (['polish', 'shorten', 'expand', 'restyle', 'translate', 'fix_issue']
        .includes(action)) {
      full = normParagraphs(full);   // 单换行升级双换行，防 Markdown 合并段落
    }
    handleStructured(action, full, { ...opts, aiSel: opts.aiSel ?? aiSel ?? null });
  };

  /* 自动审查：写完一章 / 存档写回后自动跑一次一致性审查。
     必须经 ref 调最新版 runAi——否则闭包里的 aiRunning 还是旧值，会把自己挡在门外。 */
  const runAiRef = useRef(runAi);
  const aiRunRef = useRef(aiRunning);
  useEffect(() => { runAiRef.current = runAi; aiRunRef.current = aiRunning; });
  const autoReview = (delay = 500) => {
    setTimeout(() => {
      if (aiRunRef.current) return;    // 有别的动作在跑就不插队
      runAiRef.current('review');
    }, delay);
  };

  const tryJson = (text) => {
    if (!text) return null;
    const t = text.trim();
    const fence = t.match(/```(?:json)?\s*([\s\S]*?)\s*```/);
    const candidates = [];
    if (fence) candidates.push(fence[1]);
    const start = t.indexOf('{');
    if (start >= 0) {
      let depth = 0; let inStr = false; let esc = false;
      for (let i = start; i < t.length; i++) {
        const ch = t[i];
        if (inStr) {
          if (esc) esc = false;
          else if (ch === '\\') esc = true;
          else if (ch === '"') inStr = false;
          continue;
        }
        if (ch === '"') inStr = true;
        else if (ch === '{') depth += 1;
        else if (ch === '}') {
          depth -= 1;
          if (depth === 0) { candidates.push(t.slice(start, i + 1)); break; }
        }
      }
    }
    for (const c of candidates) {
      try { return JSON.parse(c); } catch { /* next */ }
    }
    return null;
  };

  const handleStructured = (action, text, opts = {}) => {
    const data = tryJson(text);
    if (['polish', 'shorten', 'expand', 'restyle', 'translate'].includes(action)) {
      if (opts.issue) {           // 审查修复：改写方案走 diff 弹窗
        setFixPreview({ original: opts.issue.quote || '', text, issue: opts.issue });
        return;
      }
      // 选区改写：预览确认（替换/插入由用户决定）
      setSelPreview({ aiSel: opts.aiSel ?? null, text, action });
      return;
    }
    if (action === 'archive') {
      if (!data || !data.summary) { message.error('存档 JSON 解析失败，可在 AI 面板重试'); return; }
      setArchiveData(data);
      message.success('存档已生成，请到右侧「存档」确认写回');
    } else if (action === 'review') {
      if (!data) { message.error('审查结果解析失败'); return; }
      const list = data.issues || [];
      setIssues(list);
      // 落库：刷新 / 退出应用后，「存档」页签仍能看到这章的问题
      if (currentId) {
        api('PUT', `/api/novels/chapters/${currentId}`, { issues: list })
          .then((d) => setChapters((old) => old.map(
            (c) => (c.id === currentId ? { ...c, ...d.chapter } : c))))
          .catch((e) => message.warning(`审查结果未能保存：${e.message}`));
      }
      message.success(list.length
        ? `发现 ${list.length} 个问题` : '审查通过，未发现问题');
    } else if (action === 'chapter_card') {
      if (!data || !data.characters) { message.error('章节卡解析失败'); return; }
      applyCard(data);
    } else if (action === 'synopsis_draft' || action === 'volume_summary') {
      setAiDraft({ text, target: action === 'synopsis_draft' ? 'synopsis' : 'volume',
                   volIdx: opts.volIdx ?? null });
      message.success(action === 'synopsis_draft'
        ? '总纲草稿已生成：右侧「章纲」页签的卡片里点「应用」才会写入'
        : '卷纲草稿已生成：在卷卡上点「应用」写入');
    } else if (action === 'extract_bible') {
      if (!data?.suggestions) { message.error('提炼结果解析失败'); return; }
      sidePanelRef.current?.receiveSuggestions(data.suggestions);
    } else if (action === 'bible_from_synopsis') {
      // 从总纲生成设定集：人物（含驱动力）/世界观/伏笔（规划态）逐卡落库
      if (!data || (!data.characters && !data.worlds)) {
        message.error('设定生成解析失败，可在设定集重试'); return;
      }
      (async () => {
        try {
          const created = [];
          const mk = async (payload) => {
            const d = await api('POST', `/api/novels/${uid}/bible`, payload);
            created.push(d.card);
          };
          for (const c of data.characters || []) {
            if (!c.name) continue;
            await mk({ category: 'character', name: String(c.name).slice(0, 100),
              content: String(c.desc || '').slice(0, 4000),
              extras: { role: String(c.role || '配角'),
                aliases: (c.aliases || []).map((x) => String(x).slice(0, 50)),
                goals: c.goals && typeof c.goals === 'object' ? c.goals : {},
                secrets: String(c.secrets || '').slice(0, 1000),
                weaknesses: String(c.weaknesses || '').slice(0, 1000),
                speech: String(c.speech || '').slice(0, 500) } });
          }
          for (const w of data.worlds || []) {
            if (!w.name) continue;
            await mk({ category: 'world', name: String(w.name).slice(0, 100),
              content: String(w.content || '').slice(0, 4000),
              extras: w.rules ? { rules: String(w.rules).slice(0, 1000) } : {} });
          }
          for (const f of data.foreshadows || []) {
            if (!f.name) continue;
            await mk({ category: 'foreshadow', name: String(f.name).slice(0, 100),
              content: String(f.content || '').slice(0, 2000),
              extras: { status: 'planned',
                strength: Math.max(1, Math.min(10, Number(f.strength) || 5)),
                suggest_pos: String(f.suggest_pos || '').slice(0, 200) } });
          }
          setBible((old) => [...old, ...created]);
          message.success(`设定集已生成：人物 ${data.characters?.length || 0} · 世界观 ${data.worlds?.length || 0} · 伏笔 ${data.foreshadows?.length || 0}`);
        } catch (e) { message.error(e.message); }
      })();
    } else if (action === 'book_plan') {
      // 分卷大纲 + 第一卷细纲：卷纲写回、章节落位
      if (!data?.chapters) { message.error('细纲解析失败，可在章纲重试'); return; }
      (async () => {
        try {
          if (Array.isArray(data.volumes) && data.volumes.length) {
            const d = await api('PUT', `/api/novels/${uid}`, { volumes: data.volumes });
            setNovel(d.novel);
          }
          let n = 0;
          for (const ch of data.chapters.slice(0, 40)) {
            const vidx = Number(ch.volume_idx) || 1;
            const created = await api('POST', `/api/novels/${uid}/chapters`,
              { title: String(ch.title || '').slice(0, 200),
                outline: String(ch.outline || '').slice(0, 500),
                volume_idx: vidx });
            const card = {};
            for (const k of ('characters,scene,conflict,suspense,turn,' +
                'target_words,foreshadow_ops,time_place').split(',')) {
              if (ch[k] !== undefined && ch[k] !== null) card[k] = ch[k];
            }
            await api('PUT', `/api/novels/chapters/${created.chapter.id}`, { card });
            n += 1;
          }
          await load();
          message.success(`分卷与细纲已生成（${n} 章）`);
        } catch (e) { message.error(e.message); }
      })();
    } else if (action === 'fix_issue') {
      const issue = opts.issue;
      if (!data || !data.kind) { message.error('修复方案解析失败，可重试'); return; }
      (async () => {
        try {
          if (data.kind === 'register_character' && data.name) {
            const d = await api('POST', `/api/novels/${uid}/bible`,
              { category: 'character', name: String(data.name).slice(0, 100),
                content: String(data.desc || '') });
            setBible((old) => [...old, d.card]);
            if (issue) dismissIssue(issue);
            message.success(`已登记新人物「${data.name}」`);
          } else if (data.kind === 'register_foreshadow' && data.name) {
            const d = await api('POST', '/api/novels/ai/archive', {
              novel_uid: uid, chapter_id: currentId,
              data: { foreshadow_planted: [{
                name: String(data.name).slice(0, 100),
                content: String(data.content || ''),
                strength: data.strength || 5 }] },
            });
            setBible(d.bible);
            if (issue) dismissIssue(issue);
            message.success(`已登记伏笔「${data.name}」`);
          } else if (data.kind === 'rewrite' && data.original && data.text) {
            const ok = edApiRef.current?.applyFixPreview(
              data.original, normParagraphs(data.text));
            if (!ok) { message.error('未能在正文中定位原句，无法内联预览'); return; }
            setFixPreview({ issue });
          } else if (data.kind === 'unfixable') {
            message.info(`无法自动修复：${data.reason || '需要人工处理'}`);
          } else {
            message.error('修复方案不完整，可重试');
          }
        } catch (e) { message.error(e.message); }
      })();
    }
  };

  const applyCard = async (card) => {
    try {
      const d = await api('PUT', `/api/novels/chapters/${currentId}`, {
        title: String(card.title || chapter?.title || '').slice(0, 200),
        outline: String(card.outline || chapter?.outline || '').slice(0, 500),
        card,
      });
      setChapters((old) => old.map((c) => (c.id === currentId ? d.chapter : c)));
      message.success('章节卡已应用到本章');
    } catch (e) { message.error(e.message); }
  };

  const applyArchive = async () => {
    if (!archiveData) return;
    try {
      const d = await api('POST', '/api/novels/ai/archive', {
        novel_uid: uid, chapter_id: currentId, data: archiveData,
      });
      setBible(d.bible);
      setChapters((old) => old.map((c) => (c.id === currentId ? d.chapter : c)));
      setArchiveData(null);
      message.success(`已写回：人物 ${d.applied.characters.length} · 新人物 ${d.applied.new_characters.length} · 埋伏笔 ${d.applied.planted.length} · 收伏笔 ${d.applied.paid.length}——正在按新名册跑一致性审查`);
      autoReview(300);   // 名册/状态刚更新，此时审查才不会把新角色当"名册外人物"
    } catch (e) { message.error(e.message); }
  };

  const acceptFixPreview = async () => {
    if (!fixPreview) return;
    edApiRef.current?.acceptFix();
    await edApiRef.current?.flush();   // 正文落库 → 服务端就地清空本章 issues
    setIssues(null);                   // 旧结论对应的是改之前的正文，已失效
    setFixPreview(null);
    message.success('已采纳修复，正在按新正文重新审查…');
    autoReview(900);
  };
  const revertFixPreview = () => {
    if (!fixPreview) return;
    edApiRef.current?.revertFix();
    setFixPreview(null);
  };

  const applySel = (mode) => {
    if (!selPreview) return;
    const ok = selPreview.aiSel?.apply(mode, selPreview.text);
    if (!ok) { message.error('编辑器不可用，内容未写入'); return; }
    setSelPreview(null);
    edApiRef.current?.flush();
    message.success(mode === 'replace' ? '已替换选中内容' : '已在选区后插入');
  };

  /* ---------- 审查问题修复：AI 出方案，能自动执行的直接落地 ---------- */
  const fixIssue = async (issue) => {
    if (aiRunning || !issue) return;
    await edApiRef.current?.flush();                       // 修复针对已保存正文
    runAi('fix_issue', { prompt: JSON.stringify(issue), issue });
  };
  const dismissIssue = (issue) => {
    // 列表可能来自本次审查（issues）也可能来自库里（chapter.issues）
    const base = issues ?? (chapter?.issues || []);
    const next = base.filter((x) => x !== issue);
    setIssues(next);
    if (currentId) {
      api('PUT', `/api/novels/chapters/${currentId}`, { issues: next })
        .then((d) => setChapters((old) => old.map(
          (c) => (c.id === currentId ? { ...c, ...d.chapter } : c))))
        .catch(() => {});
    }
  };

  /* ---------- 章节 CRUD ---------- */
  const addChapter = async () => {
    try {
      const d = await api('POST', `/api/novels/${uid}/chapters`,
        { title: `第${chapters.length + 1}章`, volume_idx: chapter?.volume_idx });
      setChapters((old) => [...old, d.chapter]);
      await edApiRef.current?.flush();
      setCurrentId(d.chapter.id);
    } catch (e) { message.error(e.message); }
  };
  /* 新建章节弹窗：标题 + 所属卷 + 章纲 */
  const [chModal, setChModal] = useState(null);
  const submitChapter = async () => {
    const t = (chModal?.title || '').trim() || `第${chapters.length + 1}章`;
    try {
      const d = await api('POST', `/api/novels/${uid}/chapters`,
        { title: t, volume_idx: chModal?.volume_idx ?? chapter?.volume_idx ?? 1,
          outline: chModal?.outline || '' });
      setChapters((old) => [...old, d.chapter]);
      await edApiRef.current?.flush();
      setCurrentId(d.chapter.id);
      setChModal(null);
    } catch (e) { message.error(e.message); }
  };
  const removeChapter = (ch) => {
    Modal.confirm({
      title: `删除《${ch.title || `第${chNo(ch)}章`}》？`,
      content: '本章正文与细纲将删除。',
      okText: '删除', okButtonProps: { danger: true },
      onOk: async () => {
        await api('DELETE', `/api/novels/chapters/${ch.id}`);
        setChapters((old) => old.filter((c) => c.id !== ch.id));
        if (currentId === ch.id) setCurrentId(null);
      },
    });
  };
  const moveChapter = async (ch, direction) => {
    try {
      const d = await api('POST', `/api/novels/chapters/${ch.id}/move`, { direction });
      setChapters(d.chapters);
    } catch (e) { message.error(e.message); }
  };

  /* ---------- 为卷生成章节细纲（后续卷的入口） ---------- */
  const planVolume = useCallback(async (volumeIdx) => {
    if (planJob?.running) return;
    try {
      message.info(`正在生成第 ${volumeIdx} 卷的章节细纲…`);
      await api('POST', `/api/novels/${uid}/plan-volume`,
        { volume_idx: volumeIdx, count: 12 });
      setPlanJob({ volume_idx: volumeIdx, running: true, done: false, created: 0 });
      const t = setInterval(async () => {
        try {
          const st = await api('GET', `/api/novels/${uid}/gen-status`);
          setPlanJob((o) => ({ ...o, ...st }));
          if (st.done) {
            clearInterval(t);
            await load();
            if (st.error) message.error(`细纲生成失败：${st.error}`);
            else message.success(`第 ${volumeIdx} 卷已生成 ${st.created || 0} 个新章节`);
          }
        } catch { clearInterval(t); }
      }, 1500);
    } catch (e) { message.error(e.message); }
  }, [uid, planJob, message, load]);

  /* ---------- 批量生成 ---------- */
  const startBatch = async () => {
    if (aiRunning) { message.warning('有 AI 动作进行中，先等它跑完'); return; }
    const from = batchRange.from ?? 1;
    const to = batchRange.to ?? chapters.length;
    // 开跑前把手头未保存的改动落库：批量期间编辑器锁住并回灌服务端正文，
    // 不先 flush 的话本地还没存的字会被覆盖
    const ok = await edApiRef.current?.flush();
    if (ok === false) { message.error('正文尚未保存成功，先处理保存问题再批量生成'); return; }
    try {
      await api('POST', `/api/novels/${uid}/generate-batch`,
        { from, to, auto_review: batchRange.auto_review !== false });
      setBatchOpen(false);
      setBatch({ running: true, done: false, total: to - from + 1, done_ch: 0,
                 chars: 0, phase: '', issues: [], current_title: '',
                 live: null, messages: [] });
      setChatOpen(true);   // 过程对话泡自动打开，边生成边看
      batchDoneRef.current = 0;
      clearInterval(batchPollRef.current);
      batchPollRef.current = setInterval(async () => {
        try {
          const st = await api('GET', `/api/novels/${uid}/batch-status`);
          setBatch(st);
          // 一章写完就同步列表（目录/字数/状态/正文），不必等整批结束
          if (st.done_ch !== batchDoneRef.current) {
            batchDoneRef.current = st.done_ch;
            if (st.done_ch > 0) load();
          }
          if (st.done) {
            clearInterval(batchPollRef.current);
            load();
            if (st.error) message.error(`批量中断：${st.error}`);
            else message.success(`批量完成：${st.done_ch}/${st.total} 章${st.issues?.length ? `，${st.issues.length} 个一致性问题待复核` : ''}`);
          }
        } catch { /* ignore */ }
      }, 1500);
    } catch (e) { message.error(e.message); }
  };
  useEffect(() => () => clearInterval(batchPollRef.current), []);
  const stopBatch = async () => {
    try { await api('POST', `/api/novels/${uid}/batch-stop`); message.info('将在当前章收尾后停止'); } catch (e) { message.error(e.message); }
  };

  /* ---------- 导出 ---------- */
  const exportBook = async () => {
    await edApiRef.current?.flush();
    const list = chaptersRef.current;
    const volumes = novel?.volumes || [];
    const parts = [`# ${novel?.title || '未命名'}`];
    if (novel?.author) parts.push(`作者：${novel.author}`);
    if (novel?.synopsis) parts.push(`\n## 总纲\n\n${novel.synopsis}`);
    let vol = null;
    for (const ch of list) {
      if (ch.volume_idx !== vol) {
        vol = ch.volume_idx;
        const v = volumes.find((x) => x.idx === vol);
        parts.push(`\n# ${v?.title || `第${vol}卷`}\n`);
      }
      parts.push(`## ${ch.title || `第${list.indexOf(ch) + 1}章`}\n\n${ch.body || '（空）'}`);
    }
    const blob = new Blob([parts.join('\n\n')], { type: 'text/markdown;charset=utf-8' });
    const a = document.createElement('a');
    a.href = URL.createObjectURL(blob);
    a.download = `${novel?.title || 'novel'}.md`;
    a.click();
    URL.revokeObjectURL(a.href);
  };

  if (loading || !novel) {
    return <div className="page-screen novel-work"><div className="nw-loading">加载中…</div></div>;
  }

  /* 重新打开生成向导：已有内容时先确认——总纲/卷纲会被覆盖，章节与设定集是追加 */
  const openGenesis = () => {
    const dirty = chapters.length > 0 || bible.length > 0;
    if (!dirty) { setGenesisOpen(true); return; }
    Modal.confirm({
      title: '用一段简述重新生成整本书框架？',
      content: `总纲与分卷结构会被新内容覆盖；已有 ${chapters.length} 章、`
        + `${bible.length} 张设定卡会保留并被追加（不会删除）。`,
      okText: '继续生成', okButtonProps: { danger: true },
      onOk: () => setGenesisOpen(true),
    });
  };

  /* 空书 → 生成向导：一段简述生成整本书框架（总纲→人物/世界观→伏笔→大纲细纲→章节）；
     跳过向导后可从「章纲」页签的按钮重新打开，走同一套流程 */
  const isEmpty = !novel.synopsis && !chapters.length && !bible.length;
  if ((isEmpty && !skipWizard) || genesisOpen) {
    const fromWorkspace = genesisOpen && !(isEmpty && !skipWizard);
    return (
      <div className="page-screen novel-work nw-genesis">
        <div className="fit-none nw-top">
          <Tooltip title={fromWorkspace ? '返回工作台' : '返回书架'}>
            <Button type="text" size="small" icon={<ArrowLeftOutlined />}
                    onClick={() => {
                      if (fromWorkspace) setGenesisOpen(false);
                      else go?.('#/novel');
                    }} />
          </Tooltip>
          <input className="nw-title" key={`nt-${uid}`} defaultValue={novel.title}
                 maxLength={100} placeholder="书名"
                 onBlur={(e) => {
                   const t = e.target.value.trim();
                   setNovel((o) => ({ ...o, title: t }));
                   if (t) api('PUT', `/api/novels/${uid}`, { title: t }).catch(() => {});
                 }} />
        </div>
        <NovelGenesis
          uid={uid} title={novel.title}
          onTitleSave={(t) => { setNovel((o) => ({ ...o, title: t })); }}
          onDone={() => { setGenesisOpen(false); load(); }}
          onSkip={() => { setGenesisOpen(false); setSkipWizard(true); }}
          backLabel={fromWorkspace ? '返回工作台' : '跳过，手动搭建'} />
      </div>
    );
  }

  return (
    <div className="page-screen novel-work">
      <div className="fit-none nw-top">
        <Tooltip title="返回书架">
          <Button type="text" size="small" icon={<ArrowLeftOutlined />}
                  onClick={async () => { await edApiRef.current?.flush(); go?.('#/novel'); }} />
        </Tooltip>
        <input className="nw-title" key={`nt-${uid}`} defaultValue={novel.title}
               maxLength={100} placeholder="书名"
               onBlur={(e) => {
                 const t = e.target.value.trim();
                 setNovel((o) => ({ ...o, title: t }));
                 if (t) api('PUT', `/api/novels/${uid}`, { title: t }).catch(() => {});
               }} />
        <div className="nw-ops">
          <Button size="small" type="primary" icon={<FormOutlined />}
                  disabled={aiRunning || noKey || !chapter}
                  onClick={() => runAi('gen_chapter')}>写整章</Button>
          <Button size="small" icon={<FileDoneOutlined />}
                  disabled={aiRunning || noKey || !chapter}
                  onClick={() => runAi('archive')}>存档</Button>
          <Button size="small" icon={<SafetyOutlined />}
                  disabled={aiRunning || noKey || !chapter}
                  onClick={() => runAi('review')}>审查</Button>
          <Dropdown trigger={['click']} menu={{
            items: MORE_ITEMS,
            onClick: ({ key }) => {
              if (key === 'batch') {
                if (!chapters.length) return;
                setBatchRange({ from: 1, to: chapters.length, auto_review: true });
                setBatchOpen(true);
              } else if (key === 'export') exportBook();
            },
          }}>
            <Button size="small" icon={<MoreOutlined />}>更多</Button>
          </Dropdown>
        </div>
      </div>

      {/* 新建章节弹窗 */}
      <Modal open={!!chModal} title="新建章节" okText="创建" cancelText="取消"
             onCancel={() => setChModal(null)} onOk={submitChapter}>
        <div className="nw-chmodal">
          <div className="nw-chmodal-row">
            <span className="nw-chmodal-label">章节标题</span>
            <input className="nw-chmodal-input" value={chModal?.title || ''}
                   maxLength={200} placeholder="如：第1章 回城"
                   onChange={(e) => setChModal((o) => ({ ...o, title: e.target.value }))} />
          </div>
          <div className="nw-chmodal-row">
            <span className="nw-chmodal-label">所属卷</span>
            <select className="nw-chmodal-input"
                    value={chModal?.volume_idx ?? chapter?.volume_idx ?? 1}
                    onChange={(e) => setChModal((o) => ({ ...o, volume_idx: Number(e.target.value) }))}>
              {(novel.volumes || []).length === 0 && <option value={1}>第一卷（默认）</option>}
              {(novel.volumes || []).map((v) => (
                <option key={v.idx} value={v.idx}>{v.title || `第${v.idx}卷`}</option>
              ))}
            </select>
          </div>
          <div className="nw-chmodal-row">
            <span className="nw-chmodal-label">章纲（可选）</span>
            <textarea className="nw-chmodal-input nw-chmodal-area" rows={3}
                      value={chModal?.outline || ''} maxLength={500}
                      placeholder="这一章要发生什么……"
                      onChange={(e) => setChModal((o) => ({ ...o, outline: e.target.value }))} />
          </div>
        </div>
      </Modal>

      {batchRunning && (
        <div className="nw-batch">
          <div className="nw-batch-head">
            <span className="nw-batch-title">
              {batch.current_title || '正在准备…'}
            </span>
            <span className="nw-batch-meta">
              第 {Math.min(batch.done_ch + 1, batch.total)}/{batch.total} 章
              {batch.chars ? ` · ${(batch.chars || 0).toLocaleString()} 字` : ''}
            </span>
            <button className="nw-batch-stop" onClick={stopBatch}>停止</button>
          </div>
          <div className="nw-batch-track">
            <span style={{ width: `${batchPct}%` }} />
          </div>
          <div className="nw-batch-steps">
            {BATCH_STEPS.map((s, i) => {
              const st = phaseIdx < 0 ? 'wait'
                : i < phaseIdx ? 'done' : i === phaseIdx ? 'doing' : 'wait';
              return (
                <span key={s} className={`nw-bstep ${st}`}>
                  <i>{st === 'done' ? <CheckOutlined /> : i + 1}</i>
                  {s}
                  {st === 'doing' && (
                    <span className="nw-bstep-dots"><b /><b /><b /></span>
                  )}
                </span>
              );
            })}
          </div>
        </div>
      )}

      <div className="nw-body">
        <nav className={`nw-rail${navOpen ? ' open' : ''}`}>
          <button className="nw-rail-btn"
                  title={navOpen ? '收起目录' : '展开目录'}
                  onClick={() => setNavOpen((o) => !o)}>
            {navOpen ? <CloseOutlined /> : <OrderedListOutlined />}
          </button>
          <span className="nw-rail-no">{chapter ? chNo(chapter) : '—'}</span>
          <span className="nw-rail-count">{chapters.length} 章</span>
        </nav>
        <aside className="nw-chapters">
          <div className="nwc-search">
            <SearchOutlined />
            <input placeholder="搜索章节…" value={chQuery}
                   onChange={(e) => setChQuery(e.target.value)} />
          </div>
          <button className="nw-add-ch"
                  onClick={() => setChModal({
                    title: `第${chapters.length + 1}章`,
                    volume_idx: chapter?.volume_idx ?? 1, outline: '' })}>
            <PlusOutlined /> 新建章节</button>
          {(novel.volumes || []).length > 0 && (
            <div className="nwc-groups">
              {(novel.volumes || []).map((v) => {
                const vchs = filteredChapters.filter((c) => c.volume_idx === v.idx);
                return (
                  <div key={v.idx} className="nwc-vol">
                    <button className="nwc-vol-head"
                            onClick={() => setCollapsedVols((o) => {
                              const n = new Set(o);
                              if (n.has(v.idx)) n.delete(v.idx); else n.add(v.idx);
                              return n;
                            })}>
                      <span className="nwc-vol-name">{v.title || `第${v.idx}卷`}</span>
                      <span className="nwc-vol-count">{vchs.length} 章</span>
                    </button>
                    {!collapsedVols.has(v.idx) && (
                      <ul>
                        {vchs.length === 0 && <li className="nwc-vol-empty">本卷还没有章节</li>}
                        {vchs.map((ch) => (
                          <ChapterRow key={ch.id} ch={ch} no={chNo(ch)}
                                      current={ch.id === currentId}
                                      onOpen={() => switchChapter(ch.id)}
                                      onMove={moveChapter} onRemove={removeChapter} />
                        ))}
                      </ul>
                    )}
                  </div>
                );
              })}
            </div>
          )}
          <ul>
            {((novel.volumes || []).length > 0
              ? filteredChapters.filter((c) => !(novel.volumes || [])
                .some((v) => v.idx === c.volume_idx))
              : filteredChapters
            ).map((ch) => (
              <li key={ch.id} className={ch.id === currentId ? 'on' : ''}>
                <button className="nwc-row" onClick={() => switchChapter(ch.id)}>
                  <span className={`nwc-dot ${ch.status || 'empty'}`} />
                  <span className="nwc-no">{chNo(ch)}</span>
                  <span className="nwc-title">{ch.title || '未命名'}</span>
                  {(ch.card?.suspense ?? 0) >= 8 && <span className="nwc-badge hot">悬念</span>}
                  {['大', '重大'].includes(ch.card?.turn) && (
                    <span className="nwc-badge turn">转折</span>)}
                  <span className="nwc-wc">{ch.word_count || 0}</span>
                </button>
                <span className="nwc-ops">
                  <button title="上移" onClick={() => moveChapter(ch, 'up')}><UpOutlined /></button>
                  <button title="下移" onClick={() => moveChapter(ch, 'down')}><DownOutlined /></button>
                  <button title="删除" className="danger" onClick={() => removeChapter(ch)}><DeleteOutlined /></button>
                </span>
              </li>
            ))}
          </ul>
        </aside>

        {fixPreview && (
          <div className="nai-chip nw-fixchip" role="status">
            <span>Git 式修复预览：<del>原文</del> → <ins>AI 改写</ins>（已在正文原位标出）</span>
            <button onClick={acceptFixPreview}><CheckOutlined /> 采纳</button>
            <button onClick={revertFixPreview}><CloseOutlined /> 撤销</button>
          </div>
        )}

        <section className="nw-editor">
          {chapter ? (
            <>
              <header className="nw-ch-head">
                <div className="nw-ch-eyebrow">
                  <span>{(novel.volumes || []).find((v) => v.idx === chapter.volume_idx)?.title
                    || (chapter.volume_idx > 1 ? `第${chapter.volume_idx}卷` : '正文')}</span>
                  <i />
                  <span>第 {chNo(chapter)} 章 / 共 {chapters.length} 章</span>
                </div>
                <input className="nw-ch-title" placeholder="本章标题" maxLength={200}
                       key={`t-${chapter.id}`}
                       defaultValue={chapter.title || ''}
                       onBlur={(e) => {
                         const t = e.target.value;
                         setChapters((old) => old.map((c) => (c.id === chapter.id ? { ...c, title: t } : c)));
                         api('PUT', `/api/novels/chapters/${chapter.id}`, { title: t }).catch(() => {});
                       }} />
              </header>
              <ChapterEditor
                key={`ce-${chapter.id}`}
                chapterId={chapter.id}
                initialBody={chapter.body || ''}
                readOnly={batchRunning}
                onDirty={onDirty}
                onSaved={onChapterSaved}
                apiRef={edApiRef}
              />
            </>
          ) : (
            <div className="nw-empty">点左上角的目录按钮选一章，或新建一章开始写作</div>
          )}
        </section>

        <NovelSidePanel
          ref={sidePanelRef}
          novel={novel} chapters={chapters} bible={bible} chapter={chapter}
          currentNo={chapter ? chNo(chapter) : 0}
          archiveData={archiveData} issues={reviewList} aiDraft={aiDraft}
          aiRunning={aiRunning}
          onApplyArchive={applyArchive}
          onRunAi={runAi}
          onBibleReload={(cards) => setBible(cards)}
          onNovelReload={(n) => setNovel(n)}
          onClearDraft={() => setAiDraft(null)}
          onSwitchChapter={switchChapter}
          onFixIssue={fixIssue}
          onDismissIssue={dismissIssue}
          planJob={planJob}
          onPlanVolume={planVolume}
          onOpenGenesis={openGenesis}
          onDraftText={(t) => setAiDraft((o) => (o ? { ...o, text: t } : o))}
          uid={uid}
        />
      </div>

      <NovelAiBar
        ref={aiBarRef}
        open={aiOpen} uid={uid} chapterId={currentId}
        getAiSelection={() => edApiRef.current?.sel() ?? null}
        noKey={noKey} running={aiRunning}
        preview={selPreview}
        onApplySel={applySel}
        onDiscardSel={() => setSelPreview(null)}
        onRun={runAi}
        onClose={() => setAiOpen(false)}
        go={go}
      />

      {(aiRunning || chatOpen || batchRunning) && (
        <AiChatBubble
          open={chatOpen} onToggle={() => setChatOpen((o) => !o)}
          live={bubbleLive} messages={bubbleMsgs}
          running={aiRunning || batchRunning}
          onStop={aiRunning ? () => { stopAiRef.current = true; }
            : (batchRunning ? stopBatch : undefined)}
          onUndo={aiRunning ? undefined : () => {
            if (undoBody) edApiRef.current?.reset(undoBody);
            setUndoBody(null);
          }}
          label={bubbleLabel} />
      )}

      <Modal open={batchOpen} title="批量生成" okText="开始" onCancel={() => setBatchOpen(false)}
             onOk={startBatch}>
        <div className="nw-batch-form">
          <p>对第
            <InputNumber min={1} max={chapters.length} value={batchRange.from}
                         onChange={(v) => setBatchRange((o) => ({ ...o, from: v ?? 1 }))} />
            至
            <InputNumber min={1} max={chapters.length} value={batchRange.to || chapters.length}
                         onChange={(v) => setBatchRange((o) => ({ ...o, to: v ?? chapters.length }))} />
            章逐章执行：细纲 → 正文 → 存档（自动写回设定集）→ 审查。
          </p>
          <p className="nw-batch-hint">
            <Switch size="small" checked={batchRange.auto_review}
                    onChange={(v) => setBatchRange((o) => ({ ...o, auto_review: v }))} />
            {' '}每章生成后跑一致性审查（问题汇总到批次报告）
          </p>
          <p className="nw-batch-hint">批量模式自动确认存档，不再逐章人工过目；结束后请复核审查报告。</p>
        </div>
      </Modal>
    </div>
  );
}


/* 章节行（目录风：序号 + 标题 + 徽标 + 字数 + 悬停操作） */
function ChapterRow({ ch, no, current, onOpen, onMove, onRemove }) {
  return (
    <li className={current ? 'on' : ''}>
      <button className="nwc-row" onClick={onOpen}>
        <span className={`nwc-dot ${ch.status || 'empty'}`} />
        <span className="nwc-no">{no}</span>
        <span className="nwc-title">{ch.title || '未命名'}</span>
        {(ch.card?.suspense ?? 0) >= 8 && (
          <span className="nwc-dotb hot" title="悬念强度 ≥ 8" />)}
        {['大', '重大'].includes(ch.card?.turn) && (
          <span className="nwc-dotb turn" title={`转折量级：${ch.card.turn}`} />)}
        <span className="nwc-wc">{ch.word_count || 0}</span>
      </button>
      <span className="nwc-ops">
        <button title="上移" onClick={() => onMove(ch, 'up')}><UpOutlined /></button>
        <button title="下移" onClick={() => onMove(ch, 'down')}><DownOutlined /></button>
        <button title="删除" className="danger" onClick={() => onRemove(ch)}><DeleteOutlined /></button>
      </span>
    </li>
  );
}
