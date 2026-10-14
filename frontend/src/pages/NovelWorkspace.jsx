/* 小说工作台：左=章节树 · 中=ChapterEditor（正文状态内聚，敲字不重渲染页面壳，
   这是输入法不打断的关键）· 右=设定集/大纲/细纲/存档 四 tab。
   AI 流程：写整章（块级流式）→ 存档（JSON→右栏确认写回）→ 审查；批量在后端串行。 */
import React, {
  memo, useCallback, useEffect, useImperativeHandle, useRef, useState,
} from 'react';
import { App as AntApp, Button, Collapse, Dropdown, Input, InputNumber, Modal, Popover, Select, Switch, Tooltip } from 'antd';
import SearchInput from '../components/SearchInput.jsx';
import {
  ArrowLeftOutlined, CheckOutlined, CloseOutlined, DeleteOutlined,
  SearchOutlined, MoreOutlined, MenuUnfoldOutlined, PlusOutlined, HistoryOutlined,
  LeftOutlined, RightOutlined, SettingOutlined, UpOutlined, DownOutlined, ReloadOutlined,
  FileTextOutlined, TeamOutlined, BranchesOutlined, ClockCircleOutlined,
  ProfileOutlined, UnorderedListOutlined, InboxOutlined, BgColorsOutlined,
  LoadingOutlined, PictureOutlined,
} from '@ant-design/icons';
import { api } from '../lib/api.js';
import { BackToTop, useSkeleton } from '../lib/ui.jsx';
import TiptapEditor from '../components/TiptapEditor.jsx';
import NovelSessionChat from '../components/NovelSessionChat.jsx';
import GenesisProgress from '../components/GenesisProgress.jsx';
import AiChatBubble from '../components/AiChatBubble.jsx';
import AiUpdateNotice, { AiNoticeTitle } from '../components/AiUpdateNotice.jsx';
import NovelAiBar from '../components/NovelAiBar.jsx';
import NovelExportModal from '../components/NovelExportModal.jsx';
import NovelChangeHistory from '../components/NovelChangeHistory.jsx';
import NovelBookPanel from '../components/NovelBookPanel.jsx';
import StyleLibrary from '../components/StyleLibrary.jsx';
import { coverUrl, uploadCover, COVER_ACCEPT } from '../features/novel/novelCover.js';
import { styleLabel, lengthLabel } from '../features/novel/novelPresets.js';
import {
  cardGaps, makeSplitBlocks, normParagraphs, stripMetaTail, tryJson,
} from '../features/novel/novelRules.js';

const AUTOSAVE_MS = 1500;
// 保底落盘间隔：纯防抖会被连续改动一直顺延——AI 流式写入 400ms 一拍，
// 全程一次都存不上（中途关窗/断电整段丢），脏了超过这个时长必须落一次
const AUTOSAVE_MAX_MS = 3000;
const POLL_MS = 400;
/* 拦放行的问题类型：与后端 novels._BLOCKING_ISSUE_TYPES 同口径（契约测试锁住）。
   只有这四类要求修掉才放行；语病/套话/伏笔小缺口直接过——
   用户口径「剧情连贯、没有大影响就放行，不需要很严格」。 */
const BLOCKING_TYPES = ['timeline', 'rule', 'unknown_character', 'card_mismatch'];
const ACTION_LABELS = {
  gen_chapter: '写整章', continue: '继续写作', chapter_card: '起草细纲',
  verify_chapter: '评审',
  archive: '本章存档', review: '一致性审查', synopsis_draft: '起草总纲',
  volume_summary: '汇总卷纲', extract_bible: '提炼设定', fix_issue: '修复问题',
  polish: '润色', polish_chapter: '整章润色', shorten: '更精炼', expand: '扩写',
  restyle: '切换风格', translate: '翻译',
};
const MORE_ITEMS = [
  { key: 'restore', label: '还原上一版正文' },
  { key: 'export', label: '导出 TXT' },
];
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const splitBlocks = makeSplitBlocks();   // 流式分块器（纯函数，模块级复用）

/** 章节状态点文案（列表里的小圆点没有图例，用 title 说清） */
const DOT_TITLE = { empty: '未写', draft: '草稿中', done: '已成稿' };

/** 保存时间人性化：刚刚 / N 分钟前 / HH:MM（秒级时间像调试信息） */
function fmtAgo(ts) {
  const d = Date.now() - ts;
  if (d < 60e3) return '刚刚';
  if (d < 3600e3) return `${Math.floor(d / 60e3)} 分钟前`;
  return new Date(ts).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });
}

/** 生成总纲的「一句简述」占位句：选中后直接打字替换（聊天指令 fill 用） */
const SYNOPSIS_SLOT = '【一句话简述：题材 / 主角 / 大致走向】';

/** 作品总览入口：标签 / 说明 / 页签名 / 图标 */
const BOOK_ENTRIES = [
  ['总纲', '全书骨架', 'synopsis', FileTextOutlined],
  ['人设', '人物与世界观', 'bible', TeamOutlined],
  ['剧情', '剧情线与伏笔', 'plot', BranchesOutlined],
  ['时间线', '时间锚与死线', 'timeline', ClockCircleOutlined],
  ['章纲', '各章章纲', 'outline', ProfileOutlined],
  ['细纲', '本章细纲', 'card', UnorderedListOutlined],
  ['存档', '摘要与审查', 'archive', InboxOutlined],
];

/* 细纲匹配度只有一份实现：服务端 novels.card_match_score（写审查结论时
   随章节卡落库）。前端只读 card.match_score，别再各处现算——口径会漂移。 */

/* ---------- 章节编辑器：正文/保存/选区桥全部内聚，父组件零敲字渲染 ---------- */
/* ---------- AI 变更感知：load 前后快照 diff → 「数据发生了什么变化」 ----------
   原则：变化发生在哪里，提示就出现在哪里——章节字数/匹配度原位闪烁，
   顶部变更条列明细，右上通知兜底；不必点进对话框才知道 AI 干了什么。 */
function takeSnapshot(novel, chapters, bible) {
  return {
    order: new Map(chapters.map((c, i) => [c.id, i + 1])),
    chapters: new Map(chapters.map((c) => [c.id, {
      wc: c.word_count || 0,
      score: typeof c.card?.match_score === 'number' ? c.card.match_score : null,
      issues: Array.isArray(c.issues) ? c.issues.length : -1,
      title: c.title || '未命名',
    }])),
    bible: new Map(bible.map((b) => [b.id, {
      name: b.name || '', st: (b.extras || {}).status || '',
      cat: b.category || '',
    }])),
    syn: (novel?.synopsis || '').length,
    vols: JSON.stringify(novel?.volumes || []),
    plan: JSON.stringify(novel?.agent_plan || []),
    note: (novel?.agent_note || '').length,
  };
}

function diffSnapshots(prev, next) {
  const items = [];
  const flash = {};
  const chapterItems = [];
  for (const [id, n] of next.chapters) {
    const o = prev.chapters.get(id);
    const no = next.order.get(id) || 0;
    // 章节标题常自带「第N章」前缀，这里已经写了「第N章」，重复会变成
    // 「第10章《第10章 那就都不要了》」——剥掉（与 chTitle 同款正则）
    const tt = String(n.title || '').replace(/^第\s*\d+\s*章[\s·:：.-]*/, '').trim()
      || '未命名';
    if (!o) {
      chapterItems.push({ kind: 'chapter', weight: 10,
                          text: `新章节《${tt}》`, go: { chapter: id } });
      flash[id] = { delta: 0 };
      continue;
    }
    const delta = n.wc - o.wc;
    if (delta !== 0) {
      chapterItems.push({
        kind: 'chapter', weight: 9, go: { chapter: id },
        text: `第${no}章《${tt}》 ${delta > 0 ? '+' : ''}${delta.toLocaleString()} 字`,
      });
      flash[id] = { ...(flash[id] || {}), delta };
    }
    if (n.score !== o.score && n.score != null) {
      chapterItems.push({ kind: 'match', weight: 8,
                          text: `第${no}章 细纲匹配度 ${n.score}%`,
                          go: { chapter: id, tab: 'card' } });
      flash[id] = { ...(flash[id] || {}), score: n.score };
    }
    if (n.issues > 0 && n.issues !== o.issues) {
      chapterItems.push({ kind: 'review', weight: 6,
                          text: `第${no}章 审查 ${n.issues} 项待复核`,
                          go: { chapter: id, tab: 'archive' } });
    }
  }
  items.push(...chapterItems.sort((a, b) => b.weight - a.weight));
  /* 设定集变更按类目分开报，并各自指到总览面板对应页签——
     「设定集 +N 张卡」这种合并报法点进去落不到正确的地方。 */
  const BIBLE_CATS = [
    ['character', '人物', 'bible'], ['world', '世界观', 'bible'],
    ['plotline', '剧情线', 'plot'], ['foreshadow', '伏笔', 'plot'],
    ['timeline', '时间线', 'timeline'],
  ];
  const countCat = (map, cat) => {
    let n = 0;
    for (const v of map.values()) if (v.cat === cat) n += 1;
    return n;
  };
  for (const [cat, label, tab] of BIBLE_CATS) {
    const d = countCat(next.bible, cat) - countCat(prev.bible, cat);
    if (!d) continue;
    items.push({
      kind: 'bible', weight: 7, go: { tab },
      text: `${label} ${d > 0 ? '+' : ''}${d}${cat === 'foreshadow' ? ' 条' : ' 张卡'}`,
    });
  }
  const STAGE = { candidate: '候选', planned: '规划中', planted: '已埋设',
                  reinforced: '已强化', paid: '已回收' };
  for (const [id, n] of next.bible) {
    const o = prev.bible.get(id);
    if (o && n.st && o.st && n.st !== o.st) {
      items.push({ kind: 'fb', weight: 7, go: { tab: 'plot' },
                   text: `伏笔「${n.name}」${STAGE[o.st] || o.st} → ${STAGE[n.st] || n.st}` });
    }
  }
  if (next.syn !== prev.syn) {
    items.push({ kind: 'novel', weight: 5, text: '总纲已更新',
                 go: { tab: 'synopsis' } });
  }
  if (next.vols !== prev.vols) {
    items.push({ kind: 'novel', weight: 5, text: '卷纲已更新',
                 go: { tab: 'synopsis' } });
  }
  if (next.plan !== prev.plan) {
    items.push({ kind: 'plan', weight: 4, text: '任务计划有更新' });
  }
  if (next.note !== prev.note) {
    items.push({ kind: 'plan', weight: 3, text: '工作备忘已更新' });
  }
  /* 全局按权重排：变更条读起来要像「最重要的先说」，而不是按检查顺序 */
  items.sort((a, b) => b.weight - a.weight);
  return { items: items.slice(0, 8), flash, primary: items[0]?.go || null };
}

const ChapterEditor = memo(function ChapterEditor({
  chapterId, initialBody, onDirty, onSaved, apiRef,
  scrollRef, aiFollowing, onFollowState,
}) {
  const { message } = AntApp.useApp();
  const edRef = useRef(null);        // TipTap 实例
  const mdRef = useRef(initialBody || '');
  const dirtyRef = useRef(false);
  const dirtySinceRef = useRef(0);   // 本轮未保存的起点（保底落盘计时用）
  const timerRef = useRef(null);
  const [val, setVal] = useState(initialBody || '');   // 远端正文（未脏时才灌入）
  const [dirty, setDirty] = useState(false);
  const [saving, setSaving] = useState(false);
  const [savedAt, setSavedAt] = useState(0);

  const flush = useCallback(async () => {
    clearTimeout(timerRef.current); timerRef.current = null;
    if (!chapterId || !dirtyRef.current) return true;
    dirtySinceRef.current = 0;   // 一次保存尝试算一段落（失败也重新计时，别原地打转）
    // 以编辑器当前内容为准。mdRef 在「外部灌入」（批量写库后 load 刷新）
    // 走 setContent 时不会更新，拿着旧 mdRef 去 PUT 会把刚生成的正文清空
    const ed = edRef.current;
    const live = (ed && !ed.isDestroyed && ed.storage?.markdown)
      ? ed.storage.markdown.getMarkdown()
      : mdRef.current;
    setSaving(true);
    try {
      const d = await api('PUT', `/api/novels/chapters/${chapterId}`,
        { body: live });
      mdRef.current = live;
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
    if (!dirtySinceRef.current) dirtySinceRef.current = Date.now();
    clearTimeout(timerRef.current);
    // 正常输入：停 AUTOSAVE_MS 落盘；连续改动（AI 流式写入 400ms 一拍）：
    // 防抖会一直被顺延成全程不落盘，所以最迟从脏起点算 AUTOSAVE_MAX_MS 落一次
    const left = AUTOSAVE_MAX_MS - (Date.now() - dirtySinceRef.current);
    timerRef.current = setTimeout(
      () => { flush(); }, Math.max(0, Math.min(AUTOSAVE_MS, left)));
  }, [flush]);
  /* 流式写入的脏标记在 sel() 闭包里（创建时捕获），经 ref 拿最新 schedule */
  const scheduleRef = useRef(schedule);
  scheduleRef.current = schedule;

  const onChange = useCallback((md) => {
    if (md === mdRef.current && !dirtyRef.current) return;   // 内容没变的假 update 不算改动
    mdRef.current = md;
    if (!dirtyRef.current) { dirtyRef.current = true; setDirty(true); onDirty?.(); }
    schedule();
  }, [schedule, onDirty]);

  /* 外部灌入新正文（AI 写库后 load 刷新 initialBody）：
     ① 未脏且内容确有变化 → 连编辑器一起换（val 驱动 TiptapEditor setContent）；
     ② 用户有未存改动 → 什么都不碰（冲突由工作台提示二选一，别默默吞输入）。
     mdRef 不同步的话，下次 flush 会把服务端刚生成的正文盖掉。
     initialBody=null 表示「这一行没带正文」（轻量行）——此时绝不能动编辑器，
     否则会被空串清空，下一次 flush 就把空正文写回库。 */
  useEffect(() => {
    if (dirtyRef.current) return;
    if (initialBody == null) return;
    const next = initialBody;
    if (next === mdRef.current) return;   // 内容一致不碰编辑器（免得重置光标）
    mdRef.current = next;
    setVal(next);
    setSavedAt(Date.now());   // 灌进来的是服务端已落库的正文（对话跟写），状态如实显示
  }, [initialBody]);

  /* ---------- AI 跟写：正文在长，视野跟着往下走 ----------
     AI 写库是「一批批来」的（服务端每 ~2.5s 落一次，页面再拉回来灌进编辑器），
     所以跟的是「正文变长」这个信号，而不是定期硬拉到底——免得智能体只改设定/
     伏笔那几拍也把视野拽走。用户在读上文时上滚即停，滚回底部自动恢复。 */
  const stickRef = useRef(true);          // 是否贴底跟随（用户上滚 → false）
  const selfScrollRef = useRef(false);    // 自己滚的不算「用户上滚」
  const lastLenRef = useRef((initialBody || '').length);
  const aiFollowingRef = useRef(!!aiFollowing);   // stream() 里要用（它拿不到最新 props）
  aiFollowingRef.current = !!aiFollowing;
  const toBottomRef = useRef(() => {});

  const scrollBox = useCallback(() => {
    const el = scrollRef?.current;
    if (el) return el;
    try { return edRef.current?.view?.dom?.closest('.nwx-paper') || null; }
    catch { return null; }
  }, [scrollRef]);

  const toBottom = useCallback((smooth = false) => {
    const el = scrollBox();
    if (!el) return;
    selfScrollRef.current = true;
    try {
      if (smooth) el.scrollTo({ top: el.scrollHeight, behavior: 'smooth' });
      else el.scrollTop = el.scrollHeight;
    } catch { el.scrollTop = el.scrollHeight; }
    setTimeout(() => { selfScrollRef.current = false; }, 400);
  }, [scrollBox]);
  toBottomRef.current = toBottom;

  /* 用户滚到哪：离底 ≤90px 就算「在看最新」，恢复跟随；往上滚则暂停跟随 */
  useEffect(() => {
    const el = scrollRef?.current;
    if (!el) return undefined;
    const onScroll = () => {
      if (selfScrollRef.current) return;
      const atBottom = el.scrollHeight - el.scrollTop - el.clientHeight <= 90;
      stickRef.current = atBottom;
      onFollowState?.(!atBottom);
    };
    el.addEventListener('scroll', onScroll, { passive: true });
    onScroll();   // 挂载时按真实位置同步：用户停在旧稿上文时，别默认以为他在最底
    return () => el.removeEventListener('scroll', onScroll);
  }, [scrollRef, onFollowState]);

  /* 正文变长 → 跟随（没在跟随就不动，用户在看上文） */
  useEffect(() => {
    const len = (val || '').length;
    const grew = len > lastLenRef.current;
    lastLenRef.current = len;
    if (!grew || !aiFollowing || !stickRef.current) return undefined;
    const id = requestAnimationFrame(() => toBottom(false));
    return () => cancelAnimationFrame(id);
  }, [val, aiFollowing, toBottom]);

  /* 直接改编辑器文档后（修复预览等），把 mdRef 从编辑器刷回来 */
  const syncMdFromEditor = useCallback(() => {
    const ed = edRef.current;
    if (ed && !ed.isDestroyed && ed.storage?.markdown) {
      mdRef.current = ed.storage.markdown.getMarkdown();
    }
  }, []);

  /* 选区/流式桥（同笔记页模式），供父级 AI 编排使用 */
  const sel = useCallback(() => {
    const ed = edRef.current;
    if (!ed || ed.isDestroyed) return null;
    const { from, to, empty } = ed.state.selection;
    const text = empty ? '' : ed.state.doc.textBetween(from, to, '\n\n');
    let streamPos = null;
    let clearBackup = null;   // 整章替换清场前的原稿（插入失败就还原）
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
      stream(md, replaceAll) {
        if (!ed || ed.isDestroyed) return false;
        // 每块落成独立段落：字符串直插会被并进当前段，段界全丢（存回库是一整坨）。
        // 一次只传一个节点——tiptap 对「数组」会走 nodeFromJSON，收到真 Node 对象
        // 直接抛错并被它的 try/catch 吞掉，表现为只有第一句写得进去。
        const parts = String(md || '').split(/\n+/)
          .map((s) => s.replace(/\r/g, '')).filter((s) => s.trim());
        if (!parts.length) return false;
        const schema = ed.state.schema;
        if (streamPos == null && replaceAll) {
          // 写整章/自检重写：首块落地这一刻才清空旧正文。
          // 记下清空前的原稿：万一一个字都插不进去就还原——
          // 留下「空白 + 脏」的编辑器，下一次 flush 会把空正文写回库。
          clearBackup = mdRef.current;
          ed.chain().setContent('').run();
          mdRef.current = '';
          streamPos = 1;   // 空文档：首个段落内部即有效插入点
        }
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
        if (!ok && clearBackup != null) {
          // 一块都没插进去：还原清空前的原稿，脏缓冲一起还原（别留下空白+脏）
          ed.chain().setContent(clearBackup).run();
          mdRef.current = clearBackup;
          streamPos = null;
          clearBackup = null;
          return false;
        }
        // 真写进去了才算脏：否则「清场失败」也会被当成用户改动存出去
        if (ok) {
          clearBackup = null;
          dirtyRef.current = true; setDirty(true); onDirty?.();
          scheduleRef.current();   // AI 边写边存，别只等整轮跑完那一次 flush
          // 流式跟写：这一块是直接插进 Tiptap 文档的（不经过 val），
          // 所以在这里跟着往下滚——AI 写到哪，视野跟到哪（用户上滚即停）
          if (aiFollowingRef.current && stickRef.current) {
            requestAnimationFrame(() => toBottomRef.current(false));
          }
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
    // 文本下标 → 文档坐标；落不进任何文本段（如结尾压在段间换行上）返回 null
    const mapToDoc = (idx, endIdx) => {
      let from = null; let to = null;
      for (const sp of spans) {
        if (from === null && idx < sp.start + sp.len && idx >= sp.start) {
          from = sp.pos + (idx - sp.start);
        }
        if (to === null && endIdx <= sp.start + sp.len && endIdx > sp.start) {
          to = sp.pos + (endIdx - sp.start);
        }
      }
      return from !== null && to !== null && from < to ? [from, to] : null;
    };
    // ① 先按原文精确匹配；② 精确命中但映射不上、或压根没命中，
    // 都退回「去空白」定位（审查引用回来的空白/换行常与正文不一致）。
    // 之前精确命中后映射失败会直接放弃，丢了这条兜底 →「定位不到原句」
    let mapped = null;
    const hit = full.indexOf(original);
    if (hit >= 0) mapped = mapToDoc(hit, hit + original.length);
    if (!mapped) {
      let nfull = '';
      const map = [];
      for (let i = 0; i < full.length; i += 1) {
        if (!/\s/.test(full[i])) { nfull += full[i]; map.push(i); }
      }
      const nq = original.replace(/\s+/g, '');
      const ni = nq ? nfull.indexOf(nq) : -1;
      if (ni >= 0) mapped = mapToDoc(map[ni], map[ni + nq.length - 1] + 1);
    }
    if (!mapped) return false;
    const [from, to] = mapped;
    const paras = String(newText || '').split(/\n+/)
      .map((t) => t.trim()).filter(Boolean);
    const insNodes = paras.map((t) => ({
      type: 'paragraph',
      content: [{ type: 'text', text: t, marks: [{ type: 'fixIns' }] }],
    }));
    // 同一事务里完成插入 + 光标落在修复处 + 滚动到位（预览一出现就看得到）
    ed.chain().focus()
      .insertContentAt({ from, to }, [
        { type: 'text', text: original, marks: [{ type: 'fixDel' }] },
        ...insNodes,
      ])
      .setTextSelection(from + 1)
      .scrollIntoView()
      .run();
    syncMdFromEditor();
    dirtyRef.current = true; setDirty(true); onDirty?.(); schedule();
    return true;
  }, [onDirty, schedule, syncMdFromEditor]);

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
    if (!del.length && !ins.length) return false;   // 标记已不在（被撤销/改动）：别假报「已采纳」
    // 定位点 = 最靠前的修复处（下方删除不影响它的坐标）
    const target = Math.min(...[...del, ...ins].map((r) => r[0]));
    let ch = ed.chain().focus();
    ins.sort((a, b) => b[0] - a[0]).forEach(([f, t]) => {
      ch = ch.setTextSelection({ from: f, to: t }).unsetMark('fixIns');
    });
    del.sort((a, b) => b[0] - a[0]).forEach(([f, t]) => {
      ch = ch.deleteRange({ from: f, to: t });
    });
    ch = ch.setTextSelection(target).scrollIntoView();   // 替换完自动定位到修复处
    ch.run();
    syncMdFromEditor();
    dirtyRef.current = true; setDirty(true); onDirty?.(); schedule();
    return true;
  }, [collectFixRanges, onDirty, schedule, syncMdFromEditor]);

  const revertFix = useCallback(() => {
    const ed = edRef.current;
    if (!ed || ed.isDestroyed) return false;
    const { del, ins } = collectFixRanges();
    if (!del.length && !ins.length) return false;
    const target = Math.min(...[...del, ...ins].map((r) => r[0]));
    let ch = ed.chain().focus();
    ins.sort((a, b) => b[0] - a[0]).forEach(([f, t]) => {
      ch = ch.deleteRange({ from: f, to: t });
    });
    del.sort((a, b) => b[0] - a[0]).forEach(([f, t]) => {
      ch = ch.setTextSelection({ from: f, to: t }).unsetMark('fixDel');
    });
    ch = ch.setTextSelection(target).scrollIntoView();
    ch.run();
    syncMdFromEditor();
    dirtyRef.current = true; setDirty(true); onDirty?.(); schedule();
    return true;
  }, [collectFixRanges, onDirty, schedule, syncMdFromEditor]);

  useImperativeHandle(apiRef, () => ({
    flush,
    sel,
    isDirty: () => dirtyRef.current,
    markdown: () => {
      const ed = edRef.current;
      return (ed && !ed.isDestroyed && ed.storage?.markdown)
        ? ed.storage.markdown.getMarkdown() : mdRef.current;
    },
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
    reset: (md, opts = {}) => {   // 恢复快照正文；fromRemote=服务端已是此内容
      mdRef.current = md;
      setVal(md);
      try { edRef.current?.commands.setContent(md); } catch { /* ignore */ }
      if (opts.fromRemote) {
        // 服务端刚写入的正文：不再回写——PUT 会顺手清掉刚落库的审查结论
        clearTimeout(timerRef.current); timerRef.current = null;
        dirtyRef.current = false; setDirty(false); setSavedAt(Date.now());
        return;
      }
      dirtyRef.current = true; setDirty(true); onDirty?.();
      schedule();
    },
    /* 「跟随生成」药丸：恢复贴底跟随并跳到最新一行 */
    follow: () => {
      stickRef.current = true;
      onFollowState?.(false);
      toBottom(true);
    },
  }), [flush, sel, schedule, onDirty, toBottom, onFollowState]);

  /* 卸载兜底：还有没落盘的正文就立即写回——只清计时器会把自动保存窗口内
     （1.5 秒）的输入整段丢掉，这正是「写着写着没保存上」的来源。 */
  const flushOnUnmountRef = useRef(flush);
  flushOnUnmountRef.current = flush;
  useEffect(() => () => {
    clearTimeout(timerRef.current);
    if (dirtyRef.current) flushOnUnmountRef.current();
  }, []);

  /* 关窗/切后台兜底：窗口没了的时候把没落盘的一并写回 */
  useEffect(() => {
    const onHide = () => { if (dirtyRef.current) flushOnUnmountRef.current(); };
    window.addEventListener('pagehide', onHide);
    document.addEventListener('visibilitychange', onHide);
    return () => {
      window.removeEventListener('pagehide', onHide);
      document.removeEventListener('visibilitychange', onHide);
    };
  }, []);

  const status = saving ? '保存中…' : dirty ? '有改动未保存'
    : savedAt ? `已保存 ${fmtAgo(savedAt)}` : '';

  return (
    <>
      {status && <span className="nw-status">{status}</span>}
      <TiptapEditor
        value={val}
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
  const { message, modal, notification } = AntApp.useApp();
  const [novel, setNovel] = useState(null);
  const [chapters, setChapters] = useState([]);
  const [bible, setBible] = useState([]);
  const [change, setChange] = useState(null);   // AI 变更条（看过可关）
  const [flash, setFlash] = useState({});       // 原位闪烁：{[章节id]: {delta, score}}
  const [currentId, setCurrentId] = useState(null);
  const [loading, setLoading] = useState(true);
  const [aiOpen, setAiOpen] = useState(false);
  const [undoBody, setUndoBody] = useState(null);  // AI 写入前的正文快照（供撤销）
  const [followOff, setFollowOff] = useState(false); // AI 跟写时用户上滚了（显示「跟随生成」）
  const [aiLive, setAiLive] = useState(null);        // 当前 AI 调用的实时思考/输出
  const [chatOpen, setChatOpen] = useState(false);
  const [dockCmd, setDockCmd] = useState(null);       // 外部指令 → 对话框自动执行
  const [aiRunning, setAiRunning] = useState(false);
  const [archiveData, setArchiveData] = useState(null);
  const [issues, setIssues] = useState(null);
  const [selPreview, setSelPreview] = useState(null);
  const [selVariants, setSelVariants] = useState([]);   // 重新生成的旧版本（可切回）
  const [fixPreview, setFixPreview] = useState(null); // Git 式内联修复预览（标记在编辑器里）
  const [exportOpen, setExportOpen] = useState(false);
  const [chgOpen, setChgOpen] = useState(false);   // 正文改动历史（diff/回滚）
  /* 左栏两块（作品章节 / 作品总览）各自折叠；都收起时整栏隐藏、正文占满。*/
  const [hideCh, setHideCh] = useState(() => {
    try { return localStorage.getItem('nwx.hideCh') === '1'; } catch { return false; }
  });
  const [hideOv, setHideOv] = useState(() => {
    try { return localStorage.getItem('nwx.hideOv') === '1'; } catch { return false; }
  });
  useEffect(() => {
    try { localStorage.setItem('nwx.hideCh', hideCh ? '1' : ''); } catch { /* 隐私模式等 */ }
  }, [hideCh]);
  useEffect(() => {
    try { localStorage.setItem('nwx.hideOv', hideOv ? '1' : ''); } catch { /* 隐私模式等 */ }
  }, [hideOv]);
  const [savedAt, setSavedAt] = useState(0);        // 上次保存时间（底栏）
  const [chatFocus, setChatFocus] = useState(0);    // 聚焦右栏对话输入
  const [agentStatus, setAgentStatus] = useState(null);  // 右栏助手状态
  /* 会话选择收进右栏头部（省一行 chrome）：聊天组件把会话表/当前会话/忙态报上来，
     选择与新建通过 apiRef 回传执行 */
  const chatApiRef = useRef(null);
  const [chatSess, setChatSess] = useState({ sessions: [], sid: null, busy: false });
  /* 参考风格库：书籍卡上可切换，选中的风格卡会进每次生成的 system */
  const [styles, setStyles] = useState([]);
  const [styleLib, setStyleLib] = useState(false);
  const coverInputRef = useRef(null);               // 封面选择（书籍卡点击触发）
  /* 右栏聊天窗头的「模型 / 思考」快捷选择（写手角色，落 ai.novel 场景设置） */
  const [connList, setConnList] = useState([]);
  const [aiConnId, setAiConnId] = useState('');
  const [aiThink, setAiThink] = useState('auto');
  const [health, setHealth] = useState(null);       // 全局健康卡（左栏）
  const [bookTab, setBookTab] = useState(null);     // 作品总览面板（null=关）
  const [bibleSuggestions, setBibleSuggestions] = useState(null);  // AI 提炼建议
  const [noKey, setNoKey] = useState(false);
  const [chQuery, setChQuery] = useState('');
  const [chSwQ, setChSwQ] = useState('');   // 底栏「切换章节」弹层的搜索词
  const [collapsedVols, setCollapsedVols] = useState(new Set());
  const [planJob, setPlanJob] = useState(null);   // {volume_idx, running, done, error, created}
  const [fillJob, setFillJob] = useState(null);   // 设定字段补全：{running, done, error, summary}
  const [skipWizard, setSkipWizard] = useState(false);
  const [genesisOpen, setGenesisOpen] = useState(false);   // 工作台里重新打开「从简述生成全书」
  // 搭建视图粘性：空书进来后由你点「进入工作台」才退出——
  // 不能靠 isEmpty 判渲染，否则 AI 一写总纲就自动跳走
  const [setupView, setSetupView] = useState(null);
  const setupDecidedRef = useRef(false);
  const edApiRef = useRef(null);       // ChapterEditor 暴露的编辑器 API
  const rootRef = useRef(null);        // 工作台根容器（AI 悬浮球定位）
  const aiBarRef = useRef(null);
  const navListRef = useRef(null);     // 章节目录：切章自动滚到当前项
  const editorScrollRef = useRef(null); // 正文滚动容器（切章回顶）
  const stopAiRef = useRef(false);
  const planPollRef = useRef(null);
  const fillPollRef = useRef(null);     // 设定字段补全任务轮询
  const chainTimersRef = useRef([]);   // 链式触发器统一登记，卸载时清干净
  const verifyRoundRef = useRef(0);    // 评审轮次（修稿轮不清零）
  const loopRoundsRef = useRef(3);     // 评审轮次上限（POST /api/novels/ai 响应下发）
  const autoPolishRef = useRef(true);  // 过检后是否自动润色（场景设置下发）
  const polishRanRef = useRef(false);  // 本轮生成是否已跑过润色（防链路打环）
  const verdictMissesRef = useRef(null); // 本轮评审缺口（存档后随结论落库）
  const verdictScoreRef = useRef(null);  // 本轮评审的模型自评分（一并落库，只做交叉校验）
  const selHistRef = useRef([]);         // 选区改写的历史版本（重生成不丢，最多 4 版）
  const pendingGenRef = useRef(false); // 细纲补全后是否接着写正文
  const chaptersRef = useRef([]);
  chaptersRef.current = chapters;
  // 链式触发（评审→润色→存档…）：定时器统一登记，卸载后不再发请求
  const later = (fn, ms) => {
    const t = setTimeout(() => {
      chainTimersRef.current = chainTimersRef.current.filter((x) => x !== t);
      fn();
    }, ms);
    chainTimersRef.current.push(t);
    return t;
  };
  useEffect(() => () => {
    chainTimersRef.current.forEach(clearTimeout);
    clearInterval(planPollRef.current);
    clearInterval(fillPollRef.current);
  }, []);

  /* ---------- 加载 ----------
     正文按需拉取：列表是轻量行（?chapter= 只带指定章正文），刷新/切章才取正文。
     remoteBodyRef 是「服务端正文基线」，用来发现 AI 写入 vs 本地未保存的撞车。 */
  const snapshotRef = useRef(null);
  const flashTimerRef = useRef(null);
  const currentIdRef = useRef(null);
  currentIdRef.current = currentId;
  const remoteBodyRef = useRef({ id: 0, body: '' });
  const [conflict, setConflict] = useState(null);   // {id, remote, local}
  const setRemoteBody = (id, body) => {
    remoteBodyRef.current = { id, body: body || '' };
  };

  /* 「去查看」一律走新版作品总览面板（阅读优先）；旧抽屉只留给
     NovelBookPanel 的「去编辑 ›」——那是改设定的地方，不是看结果的地方。
     抽屉页签名 → 总览页签名，两边词汇表不同，在这里收一次口。 */
  const DRAWER_TAB_TO_BOOK = {
    overview: 'health', health: 'health', synopsis: 'synopsis',
    bible: 'bible', plot: 'plot', foreshadow: 'plot', timeline: 'timeline',
    outline: 'outline', card: 'card', archive: 'archive',
  };
  const openBook = (tab) => setBookTab(DRAWER_TAB_TO_BOOK[tab] || tab || 'health');

  /* AI 变更跳转：章节 → 打开章节；tab → 作品总览直达（细纲/设定/存档） */
  const goChange = (go) => {
    if (!go) return;
    if (go.chapter) switchChapter(go.chapter);
    if (go.tab) openBook(go.tab);
  };

  const loadSeqRef = useRef(0);      // 响应序号：旧响应晚到就丢，别盖掉新状态
  /* AI 变更提醒用到的三个 ref：
     - goChangeRef：load 定义在 goChange 之前，用 ref 取，别进 deps 制造 TDZ；
     - changeRef：收尾时要把「已完成」那张通知补上，需要最新一份变更；
     - aiBusyRef：load 的闭包看不到最新 aiRunning/chatWriting，用它读实时值。 */
  const goChangeRef = useRef(goChange);
  goChangeRef.current = goChange;
  const changeRef = useRef(null);
  const aiBusyRef = useRef(false);

  /* 同一张通知就地更新（key 固定）：跟写每 ~2.5s 一拍，弹一串会把右上角刷爆。
     跑着的时候 duration=0（不自动关，跟着更新）；空闲时才自动淡出。
     唯一提醒入口——原来纸面上那条第变更条已删除（重复 + 压正文）。 */
  const notifyChange = useCallback((chg) => {
    const busy = aiBusyRef.current;
    notification.open({
      key: 'ai-chg',
      message: <AiNoticeTitle busy={busy} />,
      className: `ai-notify-card${busy ? ' is-busy' : ''}`,
      duration: busy ? 0 : 6,
      placement: 'topRight',
      description: (
        <AiUpdateNotice change={chg}
                        onGo={(go) => goChangeRef.current?.(go)}
                        onClose={() => notification.destroy('ai-chg')} />
      ),
    });
  }, [notification]);

  /* opts.quiet = 后台静默刷新（对话写正文时的实时跟写）：
     不弹冲突提示；但变更检测照做（AI 边写边就要看见改了什么）。 */
  const load = useCallback(async (focusId, opts = {}) => {
    const quiet = !!opts.quiet;
    const seq = ++loadSeqRef.current;
    const want = focusId ?? currentIdRef.current ?? '';
    try {
      const d = await api('GET', `/api/novels/${uid}?chapter=${want || ''}`);
      if (seq !== loadSeqRef.current) return;   // 已被更新的一次 load 取代
      const list = d.chapters || [];
      setNovel(d.novel);
      // 只有「本次 ?chapter= 指定的那一章」才真的带回了正文，其余行一律当没带：
      // 老后端给轻量行填空串，分不清「没带」和「正文是空的」，会被当成空正文
      // 把编辑器清空——下一次 flush 就把空正文写回库，整章写没。没带就沿用已知正文。
      const loadedId = want ? String(want) : '';
      const bodyLoaded = (c) => !!loadedId && String(c.id) === loadedId
        && typeof c.body === 'string';
      setChapters((old) => {
        const byId = new Map(old.map((c) => [c.id, c]));
        return list.map((c) => (bodyLoaded(c)
          ? c : { ...c, body: byId.get(c.id)?.body ?? null }));
      });
      setBible(d.bible || []);
      const chosen = focusId ?? currentIdRef.current ?? list[0]?.id ?? null;
      const row = chosen ? list.find((c) => c.id === chosen) : null;
      // 同样只信本次请求那章的正文：轻量行的 body 不能当真相（老后端是空串）
      const rowBody = bodyLoaded(row) ? row.body : null;
      if (chosen !== currentIdRef.current) {
        // 切章/首次落位：远程正文在同一次响应里，直接当基线
        if (rowBody != null) setRemoteBody(chosen, rowBody);
        setCurrentId(chosen ?? null);
      } else if (rowBody != null) {
        // 刷新当前章：AI 可能刚写过正文，与本地未保存改动撞车就问人
        const dirty = !!edApiRef.current?.isDirty?.();
        const local = edApiRef.current?.markdown?.() ?? '';
        const base = remoteBodyRef.current;
        if (dirty && !quiet && (base.id !== chosen || base.body !== rowBody)
            && rowBody !== local) {
          setConflict({ id: chosen, remote: rowBody, local });
        } else if (!dirty) {
          // 本地没改动 → 直接跟上服务端正文（对话写正文时页面就在实时长）
          setRemoteBody(chosen, rowBody);
        }
      }
      if (!want && chosen) {
        // 首次请求不带 chapter 参数 → 该章正文没随列表回来，补一跳取正文。
        // **必须 await**：外层 finally 里的 setLoading(false) 会在「返回表达式求值后」
        // 立刻执行，不等这一跳——骨架于是提前撤掉，页面先空着、正文再补进来，
        // 看起来就是「进了两次、还闪一下」（真实反馈）。
        return await load(chosen, opts);
      }
      // 变更感知：与上次快照 diff → 变更条 + 原位闪烁 + 通知
      // **跟写刷新（quiet）也要做**：AI 边写边就能看到「刚刚改了什么」，
      // 不能攒到收尾/切章那一跳才一次抖出来（真实反馈：只有最后或切章才提醒）。
      const snap = takeSnapshot(d.novel, list, d.bible || []);
      const prev = snapshotRef.current;
      snapshotRef.current = snap;
      if (prev) {
        const chg = diffSnapshots(prev, snap);
        if (chg.items.length) {
          setChange(chg);
          setFlash(chg.flash);
          clearTimeout(flashTimerRef.current);
          flashTimerRef.current = setTimeout(() => setFlash({}), 4200);
          notifyChange(chg);
        }
      }
      // 首次数据就绪时判定是否进搭建视图（此后粘住，AI 写入产物不再跳走）
      if (!setupDecidedRef.current) {
        setupDecidedRef.current = true;
        const empty = !(d.novel && d.novel.synopsis)
          && !list.length && !(d.bible || []).length;
        setSetupView(empty);
      }
      api('GET', '/api/ai/status').then((r) => setNoKey(!r.has_key)).catch(() => {});
    } catch (e) { message.error(e.message); } finally { setLoading(false); }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [uid, message, notification, notifyChange]);
  /* 换书/首次进入先把骨架屏拉起来；之后的刷新（AI 写入、存档等）走 load 不再闪 */
  useEffect(() => { setLoading(true); }, [uid]);
  useEffect(() => { load(); }, [load]);

  /* 参考风格库：进工作台读一次（书籍卡上的风格切换与「管理风格库」用） */
  useEffect(() => {
    api('GET', '/api/novel-styles')
      .then((d) => setStyles(d.items || []))
      .catch(() => {});
  }, []);

  const styleName = useCallback((refUid) => (
    (styles.find((s) => s.uid === refUid) || {}).name || ''
  ), [styles]);

  const setStyleRef = useCallback(async (ref) => {
    try {
      const d = await api('PUT', `/api/novels/${uid}`, { style_ref: ref || '' });
      if (d.novel) setNovel((o) => ({ ...o, style_ref: d.novel.style_ref }));
    } catch (e) { message.error(e.message); }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [uid, message]);

  /* 书籍卡封面：点一下选图 → base64 上传（后端落盘）→ 就地换图，不用整页刷新 */
  const onCoverPicked = useCallback(async (e) => {
    const file = (e.target.files || [])[0];
    e.target.value = '';
    if (!file) return;
    try {
      const n = await uploadCover(uid, file);
      setNovel((o) => ({ ...o, cover: n.cover }));
      message.success('封面已更新');
    } catch (err) { message.error(err.message); }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [uid, message]);

  /* 聊天窗头的模型/思考快捷选择：进工作台读一次（连接列表 + 小说写手当前值） */
  useEffect(() => {
    api('GET', '/api/settings').then((d) => {
      setConnList(d.llm?.connections || []);
      setAiConnId(d.ai?.novel?.connection_id || '');
      setAiThink(d.ai?.novel?.thinking || 'auto');
    }).catch(() => { /* 读不到就停在默认连接占位 */ });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [uid]);

  /** 选中的连接（含其默认模型）写进小说写手设置；model 覆盖一并清掉跟连接走。
      与「设置 → 小说 AI」同一份配置：聊天、写整章、批量都跟着变。 */
  const pickModel = async (cid) => {
    const prev = aiConnId;
    setAiConnId(cid || '');
    try {
      await api('POST', '/api/settings',
                { ai: { novel: { connection_id: cid || '', model: '' } } });
    } catch (e) {
      setAiConnId(prev);
      message.error(e.message);
    }
  };
  const pickThinking = async (v) => {
    const prev = aiThink;
    setAiThink(v);
    try {
      await api('POST', '/api/settings', { ai: { novel: { thinking: v } } });
    } catch (e) {
      setAiThink(prev);
      message.error(e.message);
    }
  };

  /* 模型 / 思考选择器：工作台主视图与「生成向导」共用同一份节点、同一条配置
     （都写 ai.novel，就是「设置 → 小说 AI」里那份） */
  const thinkingPicker = (
    <Select size="small" style={{ width: 84 }} value={aiThink}
            options={[
              { value: 'auto', label: '思考·自动' },
              { value: 'on', label: '思考·开' },
              { value: 'off', label: '思考·关' },
            ]}
            onChange={pickThinking} />
  );
  const modelPicker = (
    <Select size="small" allowClear style={{ width: 100 }}
            popupMatchSelectWidth={false}
            value={aiConnId || undefined}
            placeholder={connList.length ? '模型' : '未配置'}
            disabled={!connList.length}
            options={connList.map((c) => ({
              value: c.id,
              label: `${c.name || c.provider}${c.model ? ` · ${c.model}` : ''}`,
            }))}
            onChange={(v) => pickModel(v || '')} />
  );
  const aiSettingBtn = (
    <Tooltip title="更多 AI 设置（写手/评审模型、提示词、温度…）">
      <Button size="small" type="text" icon={<SettingOutlined />}
              onClick={() => go?.('#/settings?section=ai-novel')} />
    </Tooltip>
  );

  /* 对话写整章实时跟写：会话智能体在服务端写正文（工具一批批写库）时，
     页面定时把库里的正文拉进编辑器，不用等整轮对话结束才看到字。
     本地有未保存改动时不碰编辑器（那一次留给收尾的冲突提示）。
     这一拍用 quiet：只压掉冲突弹窗——**变更提醒照发**（AI 边写边就要看见改了
     什么，攒到收尾/切章才提醒是旧行为，被反馈过）。 */
  const chatWriting = !!agentStatus;
  changeRef.current = change;
  aiBusyRef.current = !!(chatWriting || aiRunning);

  /* 收尾那一跳：把「AI 正在更新」那张换成「已完成」并重新起自动淡出计时
     （跟写期间它是不自动关的，不然一收尾就消失，用户根本没看见） */
  useEffect(() => {
    if (chatWriting || aiRunning) return;
    const chg = changeRef.current;
    if (!chg || !chg.items?.length) return;
    notification.destroy('ai-chg');
    notification.open({
      key: 'ai-chg',
      message: <AiNoticeTitle busy={false} />,
      className: 'ai-notify-card',
      duration: 6,
      placement: 'topRight',
      description: (
        <AiUpdateNotice change={chg}
                        onGo={(go) => goChangeRef.current?.(go)}
                        onClose={() => notification.destroy('ai-chg')} />
      ),
    });
  }, [chatWriting, aiRunning, notification]);
  useEffect(() => {
    if (!chatWriting || !currentId) return undefined;
    const timer = setInterval(() => {
      load(currentIdRef.current, { quiet: true });
    }, 2500);
    return () => clearInterval(timer);
  }, [chatWriting, currentId, load]);

  // 全局健康卡（左栏）：章节/设定变化后刷新，轻量接口
  useEffect(() => {
    api('GET', `/api/novels/${uid}/health`)
      .then(setHealth).catch(() => {});
  }, [uid, chapters, bible]);

  /* 正文改动后服务端会静默重评一次（防抖 ~15s）：分数陈旧期间短轮询几次，
     把刷新后的分带回来，保证最终显示的是最新分。最多 6 次，不做无限轮询。
     注意：这里**不能**用 `chapter`——它在下面才声明（渲染期引用＝TDZ：
     Cannot access 'chapter' before initialization，整页白屏/报错，别改回去）。 */
  const matchStale = !!(chapters.find((c) => c.id === currentId)
                        ?.card?.match_score_stale);
  useEffect(() => {
    if (!matchStale || aiRunning || chatWriting) return undefined;
    let n = 0;
    const timer = setInterval(() => {
      n += 1;
      load(currentIdRef.current, { quiet: true });
      if (n >= 6) clearInterval(timer);
    }, 8000);
    return () => clearInterval(timer);
  }, [matchStale, aiRunning, chatWriting, load]);

  /* 远端/本地正文冲突二选一（AI 写入 vs 未保存输入） */
  const resolveConflict = (useRemote) => {
    const c = conflict;
    setConflict(null);
    if (!c) return;
    if (useRemote) {
      setRemoteBody(c.id, c.remote);
      edApiRef.current?.reset(c.remote, { fromRemote: true });
      message.success('已载入服务端新稿，本地未保存的改动已放弃');
    } else {
      // 保留本地：以编辑器为准，下一次自动保存会覆盖服务端版本
      setRemoteBody(c.id, c.local);
      message.info('已保留你的版本，自动保存时会覆盖服务端正文');
    }
  };

  const chapter = chapters.find((c) => c.id === currentId) || null;
  // 审查结论三态：null=从未审查，[]=通过，[{...}]=有问题。
  // 本次跑出来的优先（含刚点「忽略」的现场编辑），否则读库里持久化那版
  const reviewList = issues !== null ? issues : (chapter?.issues ?? null);
  const chNo = (ch) => chapters.findIndex((c) => c.id === ch.id) + 1;
  /* 章节标题常自带「第N章」前缀：显示时剥掉，避免「第 2 章 · 第2章 下一位」 */
  const chTitle = (ch) => String(ch?.title || '')
    .replace(/^第\s*\d+\s*章[\s·:：.-]*/, '').trim() || '未命名';
  const filteredChapters = chapters.filter((c) => !chQuery.trim()
    || (c.title || '').includes(chQuery.trim())
    || (c.outline || '').includes(chQuery.trim()));
  const bubbleLive = aiRunning ? aiLive : null;
  const bubbleMsgs = [];
  const bubbleLabel = 'AI 的思考与输出';

  const onChapterSaved = useCallback((ch) => {
    // ch 为服务端返回的完整章节（含 word_count/status/card），全字段同步
    if (ch?.id) remoteBodyRef.current = { id: ch.id, body: ch.body || '' };
    setChapters((old) => old.map((c) => (c.id === ch.id ? { ...c, ...ch } : c)));
    // 自己打的字不是「AI 刚刚完成」：把这次保存并进基线快照，
    // 变更条只报服务端写入（AI 生成/工具写），切章存稿不再弹「AI 更新」。
    const s = snapshotRef.current;
    if (s && ch?.id && s.chapters.has(ch.id)) {
      s.chapters.set(ch.id, {
        wc: ch.word_count || 0,
        score: typeof ch.card?.match_score === 'number' ? ch.card.match_score : null,
        issues: Array.isArray(ch.issues) ? ch.issues.length : -1,
        title: ch.title || '未命名',
      });
    }
  }, []);
  const onDirty = useCallback(() => {}, []);

  const switchChapter = async (id) => {
    if (id === currentId) return;
    await edApiRef.current?.flush();
    setArchiveData(null); setIssues(null);
    setSelPreview(null); setUndoBody(null);
  selHistRef.current = []; setSelVariants(0);
    await load(id);      // 正文按需拉取：带上该章正文再挂载编辑器
  };

  // 切章 / 列表更新后，目录滚到当前项（不用用户手动翻）
  useEffect(() => {
    const el = navListRef.current?.querySelector?.('li.on .nwc-row');
    el?.scrollIntoView?.({ block: 'nearest', behavior: 'smooth' });
    if (editorScrollRef.current) editorScrollRef.current.scrollTop = 0;
  }, [currentId, chapters.length]);

  // 上一章 / 下一章
  const goChapter = async (delta) => {
    const list = chaptersRef.current;
    const idx = list.findIndex((c) => c.id === currentId);
    const nxt = list[idx + delta];
    if (nxt) await switchChapter(nxt.id);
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

  /* ---------- AI 动作编排 ----------
     分块/归一/裁元信息/细纲质检/抠 JSON 都在 novelRules.js（与后端同口径）。 */

  const runAi = async (action, opts = {}) => {
    if (aiRunning) return;
    if (noKey) { message.warning('未配置 AI：请到「设置 → AI 设置」填写 API Key'); return; }
    const aiSel = opts.aiSel ?? edApiRef.current?.sel() ?? null;
    const selection = (opts.selection ?? (aiSel?.text || '')).trim();
    const needsChapter = ['gen_chapter', 'continue', 'archive', 'review',
      'chapter_card', 'fix_issue', 'verify_chapter'].includes(action);
    if (needsChapter && !currentId) { message.warning('先选择一章'); return; }
    if (action === 'review' && archiveData) {
      // 存档没写回 → 新角色还没进名册，审查会把他们当"名册外人物"报出来
      message.warning('本章还有未写回的存档：建议先「确认写回」再审查，否则新人物会被误报');
    }
    // C：开写前细纲质检——缺项先自动补全细纲再回来写正文（只拦首版）
    if (action === 'gen_chapter' && !opts.prompt && !opts.cardGated) {
      verifyRoundRef.current = 0;
      const gaps = cardGaps(chapter);
      if (gaps.length) {
        pendingGenRef.current = true;
        message.info(`本章细纲不完整（缺${gaps.join('、')}），先自动起草细纲再开写`);
        runAi('chapter_card');
        return;
      }
    }
    stopAiRef.current = false;
    setAiLive(null);
    setAiRunning(true);
    const streaming = action === 'gen_chapter' || action === 'continue';
    const bodyBefore = streaming ? edApiRef.current?.markdown() : null;
    // 写整章 = 整章替换（含自检打回的重写轮）。流式本身是往光标处插入，
    // 不走替换会把新版追加在旧正文之后；交给 stream(replace) 首块落地时清场。
    const replaceDoc = streaming && action === 'gen_chapter' && !opts.aiSel;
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
        revise: !!opts.revise,        // 修稿轮：附上一版正文定向修正
      });
      if (typeof r0.loop_rounds === 'number') {
        loopRoundsRef.current = r0.loop_rounds;
      }
      if (typeof r0.auto_polish === 'boolean') {
        autoPolishRef.current = r0.auto_polish;
      }
      if (action === 'gen_chapter') polishRanRef.current = false;
      let fails = 0;
      for (;;) {
        if (stopAiRef.current) break;
        await sleep(POLL_MS);
        if (stopAiRef.current) break;
        let r;
        try {
          r = await api('GET',
            `/api/ai/chat/result?job_id=${encodeURIComponent(r0.job_id)}`);
          fails = 0;
        } catch (e) {
          // 本地瞬时抖动：连续 3 次失败才认断链，单次不丢整个任务
          fails += 1;
          if (fails >= 3) { failed = e.message; break; }
          continue;
        }
        if (stopAiRef.current) break;
        const t = r.text || '';
        const think = r.reasoning || '';
        const events = r.events || [];
        setAiLive({
          label: ACTION_LABELS[action] || action,
          text: t, reasoning: think, events,
          thinking: r.thinking || [], activity: r.activity || null,
        });
        if (streaming) {
          if (t.length > sent) {
            buffer += t.slice(sent); sent = t.length;
            const { blocks, rest } = splitBlocks(buffer);
            for (const b of blocks) {
              // 只去尾部空白：trim() 会吃掉段首两个全角空格（网文缩进）
              const piece = b.replace(/\r/g, '').replace(/\s+$/, '');
              if (piece && aiSel?.stream?.(piece, replaceDoc)) streamed = true;
            }
            buffer = rest;
          }
        } else { full = t; }
        if (r.done) { if (r.error) failed = r.error; break; }
      }
      if (stopAiRef.current) {
        // 停止要传到服务端：agent 线程别再继续改正文/落工具写
        try {
          await api('POST', '/api/ai/chat/stop', { job_id: r0.job_id });
        } catch { /* 任务可能已自然结束 */ }
        message.info('已请求停止（服务端收尾后不再继续）');
      }
    } catch (e) { failed = e.message; }
    setAiRunning(false);
    if (streaming) {
      const tail = buffer.replace(/\r/g, '').replace(/\s+$/, '');
      if (tail && aiSel?.stream?.(tail, replaceDoc)) streamed = true;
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
      if (verifyRoundRef.current === 0) setUndoBody(bodyBefore);
      if (failed) { message.warning('AI 提前中断，仅写入收到的部分'); return; }
      // 与批量同链路：正文 → 评审循环（缺口带证据定向修）→ 润色 → 存档写回。
      // 评审结论在存档之后落库（写正文会清 issues）
      if (action === 'gen_chapter' && !stopAiRef.current) {
        message.success('本章已写入，正在评审…');
        showGenResult({
          kind: 'gen_chapter', title: '正文已写入编辑器',
          summary: `第 ${chNo(chapter) || '?'} 章 · ${stripMetaTail(cur).length} 字`,
          preview: stripMetaTail(cur).slice(0, 160) + '…',
          actions: [{
            key: 'und', label: '撤销本次写入',
            onClick: () => {
              if (undoBody) edApiRef.current?.reset(undoBody);
              setUndoBody(null);
              sendFeedback('reject', 'agent_write', '撤销本次写入');
            },
          }],
        });
        later(() => {
          if (aiRunRef.current) return;
          runAiRef.current('verify_chapter');
        }, 600);
      }
      return;
    }
    if (!full) {
      if (action === 'chapter_card') pendingGenRef.current = false;
      if (action === 'polish_chapter') {
        // 润色失败不卡链路：按原稿归档
        message.warning('润色未返回内容，按原稿归档…');
        later(() => {
          if (aiRunRef.current) return;
          runAiRef.current('archive', { autoApply: true });
        }, 400);
        return;
      }
      if (failed) message.error(`AI 出错了：${failed}`);
      return;
    }
    if (['polish', 'shorten', 'expand', 'restyle', 'translate', 'fix_issue',
         'polish_chapter'].includes(action)) {
      full = normParagraphs(full);   // 单换行升级双换行，防 Markdown 合并段落
    }
    handleStructured(action, full, { ...opts, aiSel: opts.aiSel ?? aiSel ?? null });
  };

  /* 必须经 ref 调最新版 runAi——否则闭包里的 aiRunning 还是旧值，会把自己挡在门外。 */
  const runAiRef = useRef(runAi);
  const aiRunRef = useRef(aiRunning);
  useEffect(() => { runAiRef.current = runAi; aiRunRef.current = aiRunning; });

  /* ---------- 切页回来重新挂上进行中的 AI 动作 ----------
     服务端 job 还在跑（带 meta 归属），回来接上 /api/ai/chat/result
     就能看到同样的实时气泡；完成后按动作把结果落地。
     注意：中途切页那段时间没有实时写进编辑器，完成时统一落地——
     工具写库的（body_writes>0）只刷新编辑器，纯文本的写正文/交结构化处理。 */
  const attachAiJob = async (jobId, action) => {
    if (aiRunRef.current) return;
    setChatOpen(true);
    setAiOpen(false);
    setAiRunning(true);
    const label = ACTION_LABELS[action] || action;
    setAiLive({ label, text: '', reasoning: '', events: [], thinking: [], activity: null });
    let fails = 0;
    let r = null;
    try {
      for (;;) {
        await sleep(POLL_MS);
        try {
          r = await api('GET',
            `/api/ai/chat/result?job_id=${encodeURIComponent(jobId)}`);
          fails = 0;
        } catch (e) {
          fails += 1;
          if (fails >= 3) throw e;
          continue;
        }
        setAiLive({
          label,
          text: r.text || '', reasoning: r.reasoning || '', events: r.events || [],
          thinking: r.thinking || [], activity: r.activity || null,
        });
        if (r.done) break;
      }
    } catch (e) {
      setAiRunning(false);
      message.error(`任务状态查询失败：${e.message}`);
      return;
    }
    setAiRunning(false);
    if (r?.error) { message.error(`AI 出错了：${r.error}`); return; }
    await load(currentIdRef.current, { quiet: true });
    const text = String(r?.text || '').trim();
    if (!text) return;
    if ((r?.body_writes || 0) > 0) {
      message.success(`${label}完成（内容已写入）`);
      return;
    }
    if (action === 'gen_chapter') {
      edApiRef.current?.reset(text);
      await edApiRef.current?.flush();
      message.success('正文已写入编辑器');
    } else if (action === 'continue') {
      const cur = edApiRef.current?.markdown() ?? '';
      if (!cur.includes(text.slice(0, 80))) {
        edApiRef.current?.reset(`${cur.replace(/\s+$/, '')}\n\n${text}`);
        await edApiRef.current?.flush();
        message.success('续写已写入文末');
      }
    } else {
      handleStructured(action, text, {});
    }
  };

  /* ---------- 唯一 AI 入口：顶栏按钮与快捷指令都发进右下对话框执行 ----------
     智能体一条龙（细纲→正文→评审→修稿→润色→存档）在服务端跑完，
     onChanged → load() 后编辑器自动灌入新正文。 */
  const chLabel = chapter
    ? `第${chNo(chapter)}章《${chapter.title || '未命名'}》` : '';
  const agentCommands = {
    gen: `用完整闭环写整章：${chLabel}（按细纲成文，写完自动评审、按缺口修稿、润色、终审、存档写回）`,
    review: `审查${chLabel}：对照细纲、人物名册、硬规则、伏笔账本逐项核对，把发现的硬伤用 review_chapter 工具落库（findings 传入），出细纲匹配度；回复里讲重点`,
    archive: `把${chLabel}存档写回设定集（摘要/关键事实/时间线/人物状态/伏笔）`,
    polish: `润色${chLabel}：只改句式与措辞，不改情节事实与对话语义`,
    rewrite: `已清场，重新生成${chLabel}的完整正文（按细纲来，写完自动评审、润色、存档）`,
  };
  /* 斜杠指令表：每一条都对应 novels_agent 里真实存在的工具，
     没有工具支撑的功能不许往这张表里放（不做假入口）。
     章节级指令只在选中章节时出现；书级指令任何时候都在。 */
  const chapterCommands = chapter ? [
    { key: 'ch-gen', group: '本章', label: '写整章', hint: '细纲→正文→评审→存档',
      command: agentCommands.gen },
    { key: 'ch-cont', group: '本章', label: '续写', hint: '顺着当前剧情往下写',
      command: `续写${chLabel}：顺着当前剧情自然往下写一段，先给我看再落库` },
    { key: 'ch-polish', group: '本章', label: '润色', hint: '只改句式措辞',
      command: agentCommands.polish },
    { key: 'ch-expand', group: '本章', label: '扩写', hint: '补细节，不加情节',
      command: `扩写${chLabel}：补充感官细节与人物微表情，不改情节事实，单独给我看` },
    { key: 'ch-rewrite', group: '本章', label: '重写', hint: '按细纲重来一遍',
      command: agentCommands.rewrite },
    { key: 'ch-review', group: '本章', label: '审查', hint: '一致性核对并落库',
      command: agentCommands.review },
    { key: 'ch-archive', group: '本章', label: '存档', hint: '摘要/状态/伏笔写回',
      command: agentCommands.archive },
    { key: 'ch-card', group: '本章', label: '起草细纲', hint: '给本章排细纲卡',
      command: `给${chLabel}起草细纲卡：章纲、冲突与转折、出场人物、场景与时间地点、`
        + '悬念强度、逐拍施工表，落库后我再看' },
  ] : [];
  const bookCommands = [
    { key: 'bk-synopsis', group: '全书', label: '生成总纲', hint: '先补一句简述',
      /* fill: 选中后把模板填进输入框（占位句会被选中，直接打字替换），不立刻执行 */
      fill: true, select: SYNOPSIS_SLOT,
      command: `为《${novel?.title || '本书'}》生成全书总纲。\n`
        + `一句话简述：\n${SYNOPSIS_SLOT}\n`
        + '如果上面还是方括号占位、或者空着，就只回我一句问我简述，'
        + '先不要生成；拿到简述后按'
        + `${lengthLabel(novel?.length_type) || '长篇'}档位给出核心悬念问句、世界观、`
        + '人物弧线、结构分段与结局落点，并直接落库。' },
    { key: 'bk-volumes', group: '全书', label: '分卷大纲', hint: '分卷并落位章节',
      command: `给《${novel?.title || '本书'}》做分卷大纲：每卷给目标与转折，`
        + '并把章节落位（卷纲与各章细纲卡一起落）' },
    { key: 'bk-bible', group: '全书', label: '人物设定', hint: '人物/世界观/剧情线/时间线',
      command: `补齐《${novel?.title || '本书'}》的设定集：主要人物的定位与动机、`
        + '世界观与硬规则、主要剧情线、故事内时间基准（含硬时间死线）' },
    { key: 'bk-fb', group: '全书', label: '规划伏笔', hint: '长线伏笔账本',
      command: `为《${novel?.title || '本书'}》规划全书长线伏笔账本：埋设与回收画面、`
        + '强度分级，登记进设定集' },
    { key: 'bk-replan', group: '全书', label: '结构复盘', hint: '装不下就插章、拖沓就删章',
      command: '对全书做一次结构复盘：对照总纲、剧情线进度与未收伏笔，'
        + '判断剩余章数装不装得下——装不下就插章、拖沓就删章，删章先列清单等我确认' },
    { key: 'bk-review', group: '全书', label: '全书审读', hint: '跨章一致性复盘',
      command: '跑一次全书审读（跨章一致性复盘）：核对总纲、时间线、人物状态与伏笔回收，'
        + '把问题清单落库' },
    { key: 'bk-autorun', group: '流程', label: '自动续写', hint: '逐章闭环推进 5 章',
      command: '自动续写：从下一章开始推进 5 章，逐章闭环（细纲→正文→评审→存档），'
        + '额度用满自己停，跑完汇报' },
  ];
  const commands = [...chapterCommands, ...bookCommands];
  const askAgent = (text) => {
    setChatFocus((f) => f + 1);           // 聚焦右栏对话
    setDockCmd({ text, seq: Date.now() });
  };

  /* AI 结果提示（统一通知卡）：右上浮出，可带操作按钮。
     旧的「生成结果常驻卡」浮层已废除——数据变化由顶部变更条承载，
     结果说明与跳转动作由这张通知卡承载（不使用 emoji）。 */
  const showGenResult = useCallback((r) => {
    const acts = (r.actions || []).filter((a) => a && a.onClick);
    notification.open({
      message: r.title || 'AI 完成',
      description: [r.summary, r.preview].filter(Boolean).join(' · '),
      duration: 10,
      placement: 'topRight',
      ...(acts.length ? {
        btn: (
          <div className="ai-notify-acts">
            {acts.map((a) => (
              <Button key={a.key || a.label} size="small"
                      type={a.primary ? 'primary' : 'default'}
                      danger={!!a.danger}
                      onClick={a.onClick}>
                {a.label}
              </Button>
            ))}
          </div>
        ),
      } : {}),
    });
  }, [notification]);

  const handleStructured = (action, text, opts = {}) => {
    const data = tryJson(text);
    if (['polish', 'shorten', 'expand', 'restyle', 'translate'].includes(action)) {
      if (opts.issue) {           // 审查修复：改写方案走 diff 弹窗
        setFixPreview({ original: opts.issue.quote || '', text, issue: opts.issue });
        return;
      }
      // 选区改写：预览确认（替换/插入由用户决定）
      // 重新生成不丢上一版：旧方案进历史，可切回来比对（多方案挑选）
      if (selPreview && selPreview.text) {
        selHistRef.current = [...selHistRef.current, selPreview].slice(-4);
      }
      setSelVariants(selHistRef.current.length);
      setSelPreview({ aiSel: opts.aiSel ?? null, text, action });
      return;
    }
    if (action === 'archive') {
      if (!data || !data.summary) { message.error('存档 JSON 解析失败，可在 AI 面板重试'); return; }
      if (opts.autoApply) {
        applyArchive(data);   // 写整章后的自动链路：自动写回（评审结论已随评审落库）
        return;
      }
      setArchiveData(data);
      message.success('存档已生成，请到右侧「存档」确认写回');
      showGenResult({
        kind: 'archive', title: '存档草稿已就绪',
        summary: (data.summary || '').slice(0, 120),
        preview: `人物 ${(data.character_updates || []).length + (data.new_characters || []).length} · `
          + `伏笔 ${(data.foreshadow_planted || []).length + (data.foreshadow_paid || []).length}`,
        actions: [{
          key: 'go', label: '去作品总览「存档」确认写回', primary: true,
          onClick: () => openBook('archive'),
        }],
      });
    } else if (action === 'polish_chapter') {
      // 自动润色（去 AI 味）：整章替换润色结果（只改措辞），随后继续归档
      const clean = normParagraphs(text || '');
      if (clean && edApiRef.current) {
        edApiRef.current.reset(clean);
        edApiRef.current.flush?.();
      }
      message.success('润色完成，正在归档…');
      later(() => {
        if (aiRunRef.current) return;
        runAiRef.current('archive', { autoApply: true });
      }, 400);
    } else if (action === 'review') {
      if (!data) { message.error('审查结果解析失败'); return; }
      const list = data.issues || [];
      setIssues(list);
      // 落库：刷新 / 退出应用后，「存档」页签仍能看到这章的问题。
      // 细纲匹配度由服务端随结论一起算进章节卡（口径只留一份）
      if (currentId) {
        // 评审模型的自评分一并回传：服务端仍按清单核算分数，自评只做交叉校验
        const aiScore = typeof data.score === 'number' ? data.score : undefined;
        api('PUT', `/api/novels/chapters/${currentId}`,
            { issues: list, match_score_ai: aiScore })
          .then((d) => setChapters((old) => old.map(
            (c) => (c.id === currentId ? { ...c, ...d.chapter } : c))))
          .catch((e) => message.warning(`审查结果未能保存：${e.message}`));
      }
      message.success(list.length
        ? `发现 ${list.length} 个问题` : '审查通过，未发现问题');
      showGenResult({
        kind: 'review',
        title: list.length ? `审查发现 ${list.length} 个问题` : '审查通过',
        tone: list.length ? 'warn' : 'ok',
        summary: list.length
          ? list.slice(0, 3).map((x) => x.detail || x.type).join('；')
          : '本章未发现一致性问题',
        preview: null,
        actions: [{
          key: 'go', label: '去作品总览「存档」看问题清单', primary: true,
          onClick: () => openBook('archive'),
        }],
      });
    } else if (action === 'verify_chapter') {
      // 写手→评审→修稿循环：misses 必须带 evidence；过检 → 润色（可关）→ 归档
      if (stopAiRef.current) return;
      const misses = (Array.isArray(data?.misses) ? data.misses : [])
        .filter((m) => m && (m.detail || m.item) && m.evidence);
      const passed = !!data && data.ok === true;
      // 结论暂存：正文（润色）会清 issues，存档之后才落库
      verdictMissesRef.current = passed ? [] : misses.map((m) => ({
        type: m.type || 'text',
        detail: String(m.detail || m.item || ''),
        quote: String(m.evidence || ''),
      }));
      // 模型自评分也暂存（只做交叉校验，服务端仍按清单核算）
      verdictScoreRef.current = typeof data?.score === 'number' ? data.score : null;
      // 放行口径（与后端 novels._BLOCKING_ISSUE_TYPES 同口径，契约测试锁住）：
      // 只有时间断裂/违反硬规则/名册外人物/细纲大转折缺失才拦；
      // 语病、套话、伏笔小缺口都直接放行——套话交给后面的「润色（去 AI 味）」。
      const blocking = misses.filter(
        (m) => BLOCKING_TYPES.includes(String(m.type || '').trim()));
      if (passed || !blocking.length
          || verifyRoundRef.current >= loopRoundsRef.current) {
        verifyRoundRef.current = 0;
        const willPolish = autoPolishRef.current && !polishRanRef.current;
        if (passed) message.success(`评审通过，${willPolish ? '正在润色…' : '正在归档…'}`);
        else if (blocking.length) message.warning('评审轮次用尽，已放行，正在归档…');
        else message.success(`评审只剩 ${misses.length} 处小问题，按现状放行`
          + `${willPolish ? '，正在润色…' : '，正在归档…'}`);
        later(() => {
          if (aiRunRef.current) return;
          if (willPolish) {
            polishRanRef.current = true;
            runAiRef.current('polish_chapter');
          } else {
            runAiRef.current('archive', { autoApply: true });
          }
        }, 600);
        return;
      }
      verifyRoundRef.current += 1;
      // 修正清单：拦放行的硬伤 + 套话（套话本来由润色收拾，既然要改就一起改）
      const fixList = misses.filter((m) => blocking.includes(m)
        || String(m.type || '') === 'ai_cliche');
      const prompt = '上一版正文未通过评审，基于【上一版正文】定向修正，'
        + '逐条修复以下缺口，其余情节保持连贯：\n'
        + fixList.slice(0, 8)
          .map((m, i) => `${i + 1}. [${m.type || 'outline'}] ${m.item || ''}`
            + `——${m.detail || ''}\n   证据：${String(m.evidence).slice(0, 200)}`)
          .join('\n');
      message.warning(`评审发现 ${blocking.length} 处硬伤，正在定向修正…`);
      later(() => {
        if (aiRunRef.current || stopAiRef.current) return;
        runAiRef.current('gen_chapter', { prompt, revise: true });
      }, 400);
    } else if (action === 'chapter_card') {
      if (!data || !data.characters) {
        pendingGenRef.current = false;
        message.error('章节卡解析失败');
        return;
      }
      applyCard(data);
      if (pendingGenRef.current && !stopAiRef.current) {
        pendingGenRef.current = false;
        message.success('细纲已补全，开始写正文…');
        later(() => {
          if (aiRunRef.current) return;
          runAiRef.current('gen_chapter', { cardGated: true });
        }, 400);
      }
    } else if (action === 'extract_bible') {
      if (!data?.suggestions) { message.error('提炼结果解析失败'); return; }
      setBibleSuggestions(data.suggestions);
      openBook('bible');
    } else if (action === 'bible_from_synopsis') {
      // 从总纲生成设定集：人物（含驱动力）/世界观逐卡落库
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
                suggest_pos: String(f.suggest_pos || '').slice(0, 200),
                plant_beat: String(f.plant_beat || '').slice(0, 500),
                pay_beat: String(f.pay_beat || '').slice(0, 500) } });
          }
          // 剧情线 / 时间线：设定集另两类（与 ingest_bible_json 同口径）
          for (const [key, cat] of [['plotlines', 'plotline'],
                                    ['timelines', 'timeline']]) {
            for (const p of data[key] || []) {
              if (!p.name) continue;
              const extras = {};
              if (cat === 'plotline' && p.progress) {
                extras.progress = String(p.progress).slice(0, 500);
              }
              if (cat === 'timeline' && Array.isArray(p.anchors)) {
                extras.anchors = p.anchors.slice(0, 8)
                  .filter((a) => a && a.name)
                  .map((a) => ({ name: String(a.name).slice(0, 100),
                    deadline: String(a.deadline || '').slice(0, 200),
                    by_chapter: Number(a.by_chapter) || 0, done: false }));
              }
              await mk({ category: cat, name: String(p.name).slice(0, 100),
                content: String(p.content || p.desc || '').slice(0, 4000),
                extras });
            }
          }
          setBible((old) => [...old, ...created]);
          const nChar = (data.characters || []).length;
          const nWorld = (data.worlds || []).length;
          const nFb = (data.foreshadows || []).length;
          const nPl = (data.plotlines || []).length;
          const nTl = (data.timelines || []).length;
          message.success(`设定集已生成：人物 ${nChar} · 世界观 ${nWorld} · `
            + `伏笔 ${nFb} · 剧情线 ${nPl} · 时间线 ${nTl}`);
          showGenResult({
            kind: 'bible', title: '设定集已写入',
            summary: `人物 ${nChar} · 世界观 ${nWorld} · 伏笔 ${nFb} · `
              + `剧情线 ${nPl} · 时间线 ${nTl}`,
            preview: (data.characters || []).slice(0, 4)
              .map((c) => `· ${c.name}（${c.role || '配角'}）`).join('\n'),
            actions: [{
              key: 'go', label: '去作品总览「人设」查看', primary: true,
              onClick: () => openBook('bible'),
            }],
          });
          // 设定里若没有伏笔，接着跑独立的「规划长线伏笔」（账本在 设定→伏笔）
          if (!nFb && !aiRunRef.current) {
            later(() => runAiRef.current('foreshadow_plan'), 400);
          }
        } catch (e) { message.error(e.message); }
      })();
    } else if (action === 'foreshadow_plan') {
      // 独立的长线伏笔规划 → 写入设定集「伏笔」账本
      const list = (data?.foreshadows) || [];
      if (!list.length) { message.error('伏笔规划解析失败，可重试'); return; }
      (async () => {
        try {
          const created = [];
          for (const f of list) {
            if (!f.name) continue;
            const d = await api('POST', `/api/novels/${uid}/bible`, {
              category: 'foreshadow',
              name: String(f.name).slice(0, 100),
              content: String(f.content || '').slice(0, 2000),
              extras: {
                status: 'planned',
                strength: Math.max(1, Math.min(10, Number(f.strength) || 5)),
                suggest_pos: String(f.suggest_pos || '').slice(0, 200),
                plant_beat: String(f.plant_beat || '').slice(0, 500),
                pay_beat: String(f.pay_beat || '').slice(0, 500),
              },
            });
            created.push(d.card);
          }
          setBible((old) => [...old, ...created]);
          message.success(`长线伏笔账本已建：${created.length} 条（作品总览 → 剧情）`);
          openBook('plot');
          showGenResult({
            kind: 'foreshadows', title: '伏笔账本已建',
            summary: `${created.length} 条长线伏笔`,
            preview: created.slice(0, 5).map((c) => `· ${c.name}`).join('\n'),
            actions: [{
              key: 'go', label: '去作品总览「剧情」', primary: true,
              onClick: () => openBook('plot'),
            }],
          });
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
          showGenResult({
            kind: 'volumes', title: '分卷与细纲已落位',
            summary: `共 ${n} 章，可在左侧目录查看`,
            preview: (data.chapters || []).slice(0, 5)
              .map((c) => `· ${c.title || '未命名'}`).join('\n'),
            actions: [{
              key: 'go', label: '写第一章', primary: true,
              onClick: () => runAiRef.current('gen_chapter'),
            }],
          });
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
            showGenResult({
              kind: 'fix', title: `已登记新人物「${data.name}」`,
              summary: String(data.desc || '').slice(0, 120),
              actions: [{
                key: 'go', label: '去作品总览「人设」查看', primary: true,
                onClick: () => openBook('bible'),
              }],
            });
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
            showGenResult({
              kind: 'fix', title: `已登记伏笔「${data.name}」`,
              summary: '已入账本，后续章节可排期埋设/回收',
              actions: [{
                key: 'go', label: '去作品总览「剧情」看伏笔账本', primary: true,
                onClick: () => openBook('plot'),
              }],
            });
          } else if (data.kind === 'rewrite' && data.original && data.text) {
            const ok = edApiRef.current?.applyFixPreview(
              data.original, normParagraphs(data.text));
            if (!ok) {
              showGenResult({
                kind: 'fix', title: '修复未能内联预览',
                summary: '未能在正文中定位原句，正文保持原样；可在「审查」里手动处理',
              });
              return;
            }
            setFixPreview({ issue });
            showGenResult({
              kind: 'fix', title: '修复预览已就绪',
              summary: '正文上方是 Git 式对比（原文 → 改写），确认后采纳或撤销',
            });
          } else if (data.kind === 'unfixable') {
            showGenResult({
              kind: 'fix', title: '无法自动修复',
              summary: `${data.reason || '需要人工处理'}（正文保持原样）`,
              actions: [{
                key: 'go', label: '去作品总览「存档」看问题清单', primary: true,
                onClick: () => openBook('archive'),
              }],
            });
          } else {
            showGenResult({
              kind: 'fix', title: '修复方案不完整',
              summary: '没有可执行的修复动作，正文保持原样，可重试',
            });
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

  const applyArchive = async (data) => {
    const payload = data || archiveData;
    if (!payload) return;
    try {
      const d = await api('POST', '/api/novels/ai/archive', {
        novel_uid: uid, chapter_id: currentId, data: payload,
      });
      setBible(d.bible);
      setChapters((old) => old.map((c) => (c.id === currentId ? d.chapter : c)));
      setArchiveData(null);
      const applied = d.applied || {};
      message.success(`已写回：人物 ${(applied.characters || []).length} · `
        + `新人物 ${(applied.new_characters || []).length} · `
        + `埋伏笔 ${(applied.planted || []).length} · `
        + `收伏笔 ${(applied.paid || []).length}`);
      // 评审结论随存档落库（写 body/存档后才落，防被就地清空）；
      // 匹配度由服务端按最终结论算
      if (currentId && verdictMissesRef.current) {
        const its = verdictMissesRef.current;
        const aiScore = verdictScoreRef.current;
        verdictMissesRef.current = null;
        verdictScoreRef.current = null;
        api('PUT', `/api/novels/chapters/${currentId}`,
            { issues: its, match_score_ai: aiScore ?? undefined })
          .then((r) => {
            setChapters((old) => old.map(
              (c) => (c.id === currentId ? { ...c, ...r.chapter } : c)));
            setIssues(its.length ? its : []);
          })
          .catch((e) => message.warning(`评审结论未能保存：${e.message}`));
      }
    } catch (e) { message.error(e.message); }
  };

  const acceptFixPreview = async () => {
    if (!fixPreview) return;
    if (!edApiRef.current?.acceptFix()) {
      // 标记被 Ctrl+Z / 编辑弄丢了：不能假报成功
      message.warning('未找到待采纳的修改标记（可能已被撤销），已退出预览');
      setFixPreview(null);
      return;
    }
    await edApiRef.current?.flush();   // 正文落库 → 服务端就地清空本章 issues
    setIssues(null);                   // 旧结论对应的是改之前的正文，已失效
    setFixPreview(null);
    sendFeedback('accept', 'fix_preview', fixPreview?.issue?.detail || '');
    message.success('已采纳修复，正在按新正文重新审查…');
    // 修复采纳改了正文：手动链保留一次复查（自动链的评审结论不覆盖这种情况）
    later(() => {
      if (aiRunRef.current) return;
      runAiRef.current('review');
    }, 900);
  };
  const revertFixPreview = () => {
    if (!fixPreview) return;
    if (!edApiRef.current?.revertFix()) {
      message.warning('未找到待撤销的修改标记（可能已被处理），已退出预览');
    }
    sendFeedback('reject', 'fix_preview', fixPreview?.issue?.detail || '');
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
      setRemoteBody(d.chapter.id, d.chapter.body || '');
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
      setRemoteBody(d.chapter.id, d.chapter.body || '');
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
  /* 细纲生成轮询：planVolume 与「切页回来重新挂上」共用 */
  const startPlanPoll = (volumeIdx) => {
    clearInterval(planPollRef.current);
    let inflight = false;
    planPollRef.current = setInterval(async () => {
      if (inflight) return;
      inflight = true;
      try {
        const st = await api('GET', `/api/novels/${uid}/gen-status`);
        setPlanJob((o) => ({ ...o, ...st }));
        if (st.done) {
          clearInterval(planPollRef.current);
          await load();
          if (st.error) message.error(`细纲生成失败：${st.error}`);
          else message.success(`${volumeIdx ? `第 ${volumeIdx} 卷` : '分卷'}已生成 ${st.created || 0} 个新章节`);
        }
      } catch (e) {
        // 状态查询失败不能静默吞掉：否则按钮永久禁用且无提示
        clearInterval(planPollRef.current);
        setPlanJob((o) => ({ ...o, running: false,
                             error: `状态查询失败：${e.message}` }));
        message.error(`细纲进度查询失败：${e.message}`);
      } finally { inflight = false; }
    }, 1500);
  };

  const planVolume = useCallback(async (volumeIdx) => {
    if (planJob?.running) return;
    try {
      message.info(`正在生成第 ${volumeIdx} 卷的章节细纲…`);
      await api('POST', `/api/novels/${uid}/plan-volume`,
        { volume_idx: volumeIdx, count: 12 });
      setPlanJob({ volume_idx: volumeIdx, running: true, done: false, created: 0 });
      startPlanPoll(volumeIdx);
    } catch (e) { message.error(e.message); }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [uid, planJob, message, load]);

  /* ---------- 设定字段补全（人物性别/年龄、剧情线节拍、时间线死线） ---------- */
  const startFillPoll = () => {
    clearInterval(fillPollRef.current);
    let inflight = false;
    fillPollRef.current = setInterval(async () => {
      if (inflight) return;
      inflight = true;
      try {
        const st = await api('GET', `/api/novels/${uid}/gen-status`);
        setFillJob((o) => ({ ...(o || {}), ...st }));
        if (st.done) {
          clearInterval(fillPollRef.current);
          await load();
          if (st.error) message.error(`设定补全失败：${st.error}`);
          else message.success(st.summary || '设定字段已补全');
        }
      } catch (e) {
        // 查询失败不能静默吞：否则按钮永久转圈还没提示
        clearInterval(fillPollRef.current);
        setFillJob({ running: false, error: e.message });
        message.error(`补全进度查询失败：${e.message}`);
      } finally { inflight = false; }
    }, 1500);
  };

  const fillBible = useCallback(async () => {
    if (fillJob?.running) return;
    try {
      const d = await api('POST', `/api/novels/${uid}/bible-fill`, {});
      if (d.nothing) { message.info(d.summary || '设定字段已经齐了'); return; }
      setFillJob({ running: true, done: false, summary: '' });
      message.info('正在让 AI 补全缺失的设定字段…');
      startFillPoll();
    } catch (e) { message.error(e.message); }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [uid, fillJob, message, load]);

  /* ---------- 重写本章（回滚存档 → 清空 → 重新生成链） ---------- */
  const rewriteChapter = () => {
    if (!chapter || aiRunning) return;
    modal.confirm({
      title: `重写《${chapter.title || `第${chNo(chapter)}章`}》？`,
      content: '将回滚本章已写回的设定（人物状态 / 埋点 / 回收），丢弃当前正文并重新生成。旧正文可在生成后点「撤销本次写入」恢复。',
      okText: '重写', okButtonProps: { danger: true },
      onOk: async () => {
        try {
          await edApiRef.current?.flush();
          await api('POST', `/api/novels/chapters/${chapter.id}/rewrite`);
          await load();
          message.success('已清场，开始重写…');
          askAgent(agentCommands.rewrite);
        } catch (e) { message.error(e.message); }
      },
    });
  };

  /* 向导页 → 写作台：4/4 完成后的主出口（左栏 CTA 与右栏对话共用） */
  const goWorkspace = () => {
    setSetupView(false);
    setGenesisOpen(false);
    setSkipWizard(true);
    load();
  };

  /* 还原「生成前的正文」：生成中每 2.5s 写库，崩溃/强退后库里可能只是半章。
     服务端 body ↔ body_prev 互换，所以再点一次就换回来。 */
  const restorePrevBody = async () => {
    if (!chapter) return;
    try {
      await edApiRef.current?.flush();
      const d = await api('POST',
        `/api/novels/chapters/${chapter.id}/restore-prev`);
      const next = (d.chapter || {}).body || '';
      edApiRef.current?.reset(next, { fromRemote: true });
      setChapter((c) => ({ ...c, body: next,
                           has_prev: Boolean((d.chapter || {}).body_prev) }));
      message.success('已还原上一版正文（再点一次可换回来）');
      load();
    } catch (e) { message.error(e.message); }
  };

  /* ---------- 切页回来重新挂上流程任务（分卷细纲 / 设定补齐） ---------- */
  const attachFlowsRef = useRef(() => {});
  useEffect(() => {
    if (!uid) return undefined;
    let dead = false;
    attachFlowsRef.current = async () => {
      if (dead) return;
      try {
        const d = await api('GET',
          `/api/novels/ai/active?uid=${encodeURIComponent(uid)}`);
        if (dead) return;
        // 1) 单次 AI 动作（会话回合由右栏聊天窗自己挂）
        const j = (d.jobs || []).find((x) => x.meta?.kind === 'novel_ai');
        if (j) attachAiJob(j.job_id, j.meta.action || '');
        // 2) 后台流程：分卷细纲 → 细纲进度；设定补齐 → 补齐进度
        //    （批量/续写/审读的入口已下线，它们只从对话框快捷命令走）
        const f = d.flow;
        if (!f?.running) return;
        if (f.kind === 'plan') {
          setPlanJob({ volume_idx: 0, running: true, done: false, created: 0 });
          startPlanPoll(0);
        } else if (f.kind === 'fill') {
          // 设定补齐（与分卷细纲同为后台 job，但面板完全不同——别挂错）
          setFillJob({ running: true, done: false, summary: '' });
          startFillPoll();
        }
      } catch { /* 静默：读不到就不挂，不影响正常操作 */ }
    };
    attachFlowsRef.current();
    return () => { dead = true; attachFlowsRef.current = () => {}; };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [uid]);

  /* 对话回合结束时再看一眼：智能体可能在对话里用 auto_write 起了续写/批量，
     这时前端没有 job 可挂，不主动查一次就看不到进度面板（用户以为没在写） */
  const chatBusyRef = useRef(false);
  useEffect(() => {
    const busy = !!chatSess?.busy;
    if (chatBusyRef.current && !busy) attachFlowsRef.current?.();
    chatBusyRef.current = busy;
  }, [chatSess?.busy]);

  /* 偏好沉淀：采纳/撤销都是信号，攒进 agent_prefs（写作时带上） */
  const sendFeedback = (kind, scope, note = '') => {
    api('POST', '/api/novels/feedback',
      { novel_uid: uid, kind, scope, note }).catch(() => {});
  };

  /* ---------- 导出（NovelExportModal 内完成，这里只落盘前 flush） ---------- */
  const exportBook = async () => {
    await edApiRef.current?.flush();
    setExportOpen(true);
  };

  /* 骨架屏防闪：本地库几十毫秒就返回，骨架会出现一帧就消失（看着像闪故障）。
     ① 一旦铺出来至少停 460ms，不再眨眼；② 换书时（数据还是上一本的 uid）也当加载，
     免得先闪一下旧书正文再切。 */
  const showSkel = useSkeleton(
    loading || !!(novel && novel.uid && novel.uid !== uid), { minShow: 460 });
  if (showSkel || !novel) {
    /* 骨架屏按真实三栏布局铺（左章节树 / 中纸面 / 右对话），
       进工作台先给结构而不是白板——微光动画见 novel.css 的 .nwsk-* */
    return (
      <div className={`page-screen novel-work nwx nwx-skel${hideCh && hideOv ? ' folded' : ''}`}>
        {!hideCh && (
        <aside className="nwx-left">
          <div className="nwsk-head">
            <span className="nwsk-bar" style={{ width: 76 }} />
            <span className="nwsk-bar" style={{ width: 58 }} />
          </div>
          <div className="nwsk-book">
            <span className="nwsk-cover" />
            <div className="nwsk-lines">
              <span className="nwsk-bar" style={{ width: '72%' }} />
              <span className="nwsk-bar" style={{ width: '46%' }} />
            </div>
          </div>
          <span className="nwsk-bar nwsk-search" />
          {[92, 84, 76, 88, 70].map((w, i) => (
            <div key={i} className="nwsk-row">
              <span className="nwsk-dot" />
              <span className="nwsk-bar" style={{ width: `${w}%` }} />
            </div>
          ))}
        </aside>
        )}

        <main className="nwx-main">
          <div className="nwsk-mhead">
            <span className="nwsk-bar" style={{ width: 180, height: 15 }} />
            <span className="nwsk-bar" style={{ width: 62 }} />
            <span className="nwsk-bar" style={{ width: 74 }} />
          </div>
          <div className="nwsk-paper">
            {[92, 97, 74, 94, 66, 88, 80, 95, 61, 84].map((w, i) => (
              <span key={i} className="nwsk-line" style={{ width: `${w}%` }} />
            ))}
            <div className="nwsk-tip">
              <LoadingOutlined spin /> 正在打开工作台…
            </div>
          </div>
        </main>

        <aside className="nwx-right">
          <div className="nwsk-assist">
            <div className="nwsk-head">
              <span className="nwsk-bar" style={{ width: 92, height: 13 }} />
              <span className="nwsk-bar" style={{ width: 44 }} />
            </div>
            <div className="nwsk-msgs">
              <span className="nwsk-bubble" style={{ width: '62%' }} />
              <span className="nwsk-bubble nwsk-right" style={{ width: '74%' }} />
              <span className="nwsk-bubble nwsk-tall" style={{ width: '84%' }} />
              <span className="nwsk-bubble nwsk-right" style={{ width: '52%' }} />
            </div>
            <span className="nwsk-input" />
          </div>
        </aside>
      </div>
    );
  }

  /* 参考风格入口（气泡里切 + 进风格库）：书籍卡与「生成向导」页共用同一份。
     生成走的都是 build_messages，风格卡实时拼进 system——这里显示的就是
     这一步生成实际会用的风格，未启用时明确写出来。 */
  const styleChip = (
    <Popover trigger="click" placement="bottomRight"
             title="参考风格（范文提炼，选后每次生成都生效）"
             content={(
               <div className="nwx-style-pop">
                 <Select style={{ width: 250 }} allowClear
                         placeholder="不用参考风格"
                         value={novel.style_ref || undefined}
                         options={styles.map((s) => ({
                           value: s.uid, label: s.name || '未命名',
                         }))}
                         onChange={(v) => setStyleRef(v || '')} />
                 <Button size="small" type="link"
                         onClick={() => setStyleLib(true)}>管理风格库</Button>
               </div>
             )}>
      <button type="button"
              className={`nwx-style-chip${novel.style_ref ? ' on' : ''}`}>
        <BgColorsOutlined /> {styleName(novel.style_ref) || '参考风格：未启用'}
      </button>
    </Popover>
  );

  /* 空书 → 生成向导：一段简述生成整本书框架（总纲→人物/世界观→伏笔→大纲细纲→章节）；
     有内容的书改框架走右栏对话（生成总纲 / 分卷大纲 / 人物设定 等真实工具） */
  const isEmpty = !novel.synopsis && !chapters.length && !bible.length;
  if (genesisOpen || (setupView && !skipWizard)) {
    const fromWorkspace = genesisOpen && !(setupView && !skipWizard);
    return (
      <div className="page-screen novel-work nw-genesis">
        <div className="nwx-mhead">
          <Tooltip title={fromWorkspace ? '返回工作台' : '返回书架'}>
            <Button type="text" size="small" icon={<ArrowLeftOutlined />}
                    onClick={() => {
                      if (fromWorkspace) setGenesisOpen(false);
                      else go?.('#/novel');
                    }} />
          </Tooltip>
          <input className="nwx-mtitle" key={`nt-${uid}`} defaultValue={novel.title}
                 maxLength={100} placeholder="书名"
                 onBlur={(e) => {
                   const t = e.target.value.trim();
                   setNovel((o) => ({ ...o, title: t }));
                   if (t) api('PUT', `/api/novels/${uid}`, { title: t }).catch(() => {});
                 }} />
          <span className="nwx-mhead-right">{styleChip}</span>
        </div>
        <div className="nwg-two">
          <GenesisProgress
            uid={uid} novel={novel} bible={bible} chapters={chapters}
            onChanged={load} onGoWorkspace={goWorkspace} />
          <NovelSessionChat
            uid={uid}
            mode="panel"
            aiAvatar={coverUrl(novel)}
            suggestions={(health?.risks || []).map((r) => r.text)}
            onChanged={() => load()}
            extras={thinkingPicker}
            extrasRight={(
              <>
                {modelPicker}
                {aiSettingBtn}
              </>
            )}
            onGoWorkspace={goWorkspace} />
        </div>
        <StyleLibrary open={styleLib} onClose={() => setStyleLib(false)}
                      onSaved={setStyles} />
      </div>
    );
  }

  return (
    <div className={`page-screen novel-work nwx pg-in${hideCh && hideOv ? ' folded' : ''}`}
         ref={rootRef}>
      {/* ========== 左栏：作品章节 ========== */}
      <aside className="nwx-left">
        <div className="nwx-left-head">
          <Tooltip title="返回书架">
            <Button type="text" size="small" icon={<ArrowLeftOutlined />}
                    onClick={async () => {
                      await edApiRef.current?.flush();
                      go?.('#/novel');
                    }} />
          </Tooltip>
          <b>作品章节</b>
          <Tooltip title={hideCh ? '展开章节列表' : '收起章节列表'}>
            <Button type="text" size="small" aria-expanded={!hideCh}
                    icon={hideCh ? <DownOutlined /> : <UpOutlined />}
                    onClick={() => setHideCh((v) => !v)} />
          </Tooltip>
          <Button size="small" icon={<PlusOutlined />}
                  onClick={() => setChModal({
                    title: `第${chapters.length + 1}章`,
                    volume_idx: chapter?.volume_idx ?? 1, outline: '' })}>
            新建章节
          </Button>
        </div>
        {!hideCh && (
        <div className="nwx-book">
          <div className="nwx-cover" role="button" tabIndex={-1}
               title={coverUrl(novel) ? '点击更换封面' : '点击上传封面'}
               onClick={() => coverInputRef.current?.click()}>
            {coverUrl(novel)
              ? <img src={coverUrl(novel)} alt="" />
              : (novel.title || '书').slice(0, 2)}
            <span className="nwx-cover-mask">
              <PictureOutlined /> {coverUrl(novel) ? '换封面' : '加封面'}
            </span>
          </div>
          <div className="nwx-book-meta">
            <input className="nwx-book-title" key={`nt-${uid}`}
                   defaultValue={novel.title} maxLength={100} placeholder="书名"
                   onBlur={(e) => {
                     const t = e.target.value.trim();
                     setNovel((o) => ({ ...o, title: t }));
                     if (t) api('PUT', `/api/novels/${uid}`, { title: t }).catch(() => {});
                   }} />
            <span>{[novel.genre, styleLabel(novel.style)].filter(Boolean)
              .join(' · ') || '未设定题材'}</span>
            <span>{chapters.length} 章 ·{' '}
              {chapters.reduce((n, c) => n + (c.word_count || 0), 0)
                .toLocaleString()} 字</span>
            {styleChip}
          </div>
        </div>
        )}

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
              <Select
                style={{ width: '100%' }}
                value={chModal?.volume_idx ?? chapter?.volume_idx ?? 1}
                options={[
                  ...((novel.volumes || []).length === 0
                    ? [{ value: 1, label: '第一卷（默认）' }] : []),
                  ...(novel.volumes || []).map((v) => ({
                    value: v.idx, label: v.title || `第${v.idx}卷`,
                  })),
                ]}
                onChange={(v) => setChModal((o) => ({ ...o, volume_idx: Number(v) }))}
              />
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
        {!hideCh && (
        <aside className="nw-chapters" ref={navListRef}>
          <SearchInput size="small" className="nwc-search"
                       placeholder="搜索章节…" value={chQuery}
                       onChange={(e) => setChQuery(e.target.value)} />
          {/* 新建章节只在头部保留一个入口，列表里不再重复 */}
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
                                      flash={flash[ch.id]}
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
              <li key={ch.id}
                  className={`${ch.id === currentId ? 'on' : ''}${flash[ch.id] ? ' flash' : ''}`}>
                <button className="nwc-row" onClick={() => switchChapter(ch.id)}>
                  <span className={`nwc-dot ${ch.status || 'empty'}`}
                        title={DOT_TITLE[ch.status] || '未写'} />
                  <span className="nwc-no">{chNo(ch)}</span>
                  <span className="nwc-title">{ch.title || '未命名'}</span>
                  {(ch.card?.suspense ?? 0) >= 8 && <span className="nwc-badge hot">悬念</span>}
                  {['大', '重大'].includes(ch.card?.turn) && (
                    <span className="nwc-badge turn">转折</span>)}
                  {flash[ch.id]?.delta ? (
                    <span className="nwc-delta">
                      {flash[ch.id].delta > 0 ? '+' : ''}
                      {flash[ch.id].delta.toLocaleString()} 字
                    </span>
                  ) : null}
                  {flash[ch.id]?.score != null && (
                    <span className="nwc-delta score">匹配 {flash[ch.id].score}%</span>
                  )}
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
        )}

        {/* 作品总览（左栏）：全局健康卡 + 总纲/人设/剧情/时间线/章纲/细纲/存档 点击显示 */}
        <Collapse
          ghost
          className="nwx-ovfold"
          activeKey={hideOv ? [] : ['ov']}
          onChange={(keys) => setHideOv(!(keys || []).includes('ov'))}
          items={[{
            key: 'ov',
            label: '作品总览',
            children: (
              <div className="nwx-ov">
                <div className="nwx-hc">
                  <div className="nwx-hc-stats">
                    <span><b>{health?.stats?.chapters ?? chapters.length}</b>章</span>
                    <span><b>{((health?.stats?.words
                      ?? chapters.reduce((n, c) => n + (c.word_count || 0), 0))
                      || 0).toLocaleString()}</b>字</span>
                    <span><b>{health?.stats?.match_avg ?? '—'}</b>匹配</span>
                    <span className="nwx-hc-spacer" />
                    {(health?.risks || []).length > 0 ? (
                      <em className="nwx-hc-badge warn"
                          title={(health.risks || []).map((r) => r.text).join('\n')}>
                        {(health.risks || []).length} 项待关注
                      </em>
                    ) : <em className="nwx-hc-badge ok">一切正常</em>}
                    <button type="button" className="nwx-hc-more"
                            onClick={() => setBookTab('health')}>
                      详情 ›
                    </button>
                  </div>
                </div>
                <div className="nwx-entries">
                  {BOOK_ENTRIES.map(([label, desc, key, icon], i) => (
                    <button key={key} type="button" className="nwx-entry"
                            style={{ '--i': i }}
                            onClick={() => setBookTab(key)}>
                      <span className="nwx-entry-ico">
                        {React.createElement(icon)}
                      </span>
                      <span className="nwx-entry-txt">
                        <b>{label}</b><i>{desc}</i>
                      </span>
                    </button>
                  ))}
                </div>
              </div>
            ),
          }]}
        />
      </aside>

      {/* ========== 中栏：写作区 ========== */}
      <main className="nwx-main">
        <div className="nwx-mhead">
          {hideCh && hideOv && (
            <Tooltip title="展开作品章节与作品总览">
              <Button size="small" type="text" icon={<MenuUnfoldOutlined />}
                      onClick={() => { setHideCh(false); setHideOv(false); }} />
            </Tooltip>
          )}
          <input className="nwx-mtitle" placeholder="本章标题" maxLength={200}
                 key={`t-${chapter?.id || 0}`}
                 defaultValue={chapter?.title || ''} disabled={!chapter}
                 onBlur={(e) => {
                   const t = e.target.value;
                   setChapters((old) => old.map(
                     (c) => (c.id === chapter.id ? { ...c, title: t } : c)));
                   api('PUT', `/api/novels/chapters/${chapter.id}`,
                       { title: t }).catch(() => {});
                 }} />
          <span className="nwx-spacer" />
          {(aiRunning) && (
            <span className="nw-ai-state busy">
              <i />
              {aiRunning ? 'AI 生成中' : '批量生成中'}
            </span>
          )}
          <Button size="small" type="text" icon={<HistoryOutlined />}
                  title="正文改动历史（对比与回滚）"
                  onClick={() => setChgOpen(true)}>
            改动历史
          </Button>
          <Dropdown trigger={['click']} menu={{
            items: MORE_ITEMS.map((it) => (it.key === 'restore'
              // 没有上一版就置灰：生成中被 2.5s 暂存覆盖前会留一份
              ? { ...it, disabled: !chapter?.has_prev } : it)),
            onClick: ({ key }) => {
              // 「更多」只留两个：还原上一版正文 / 导出 TXT。
              // 批量生成/批量重写/自动续写/全书审读/结构复盘已下线，
              // 这些能力全部从右栏对话框的快捷命令走（那里还能看到工具轨迹）。
              if (key === 'restore') {
                restorePrevBody();
              } else if (key === 'export') setExportOpen(true);
            },
          }}>
            <Button size="small" type="text" icon={<MoreOutlined />}
                    title="更多（还原上一版正文 / 导出 TXT）" />
          </Dropdown>
        </div>


        {fixPreview && (
          <div className="nai-chip nw-fixchip" role="status">
            <span>Git 式修复预览：<del>原文</del> → <ins>AI 改写</ins>（已在正文原位标出）</span>
            <button onClick={acceptFixPreview}><CheckOutlined /> 采纳</button>
            <button onClick={revertFixPreview}><CloseOutlined /> 撤销</button>
          </div>
        )}

        <section className="nwx-paper" ref={editorScrollRef}>
          {chapter ? (
            <>
              <ChapterEditor
                key={`ce-${chapter.id}`}
                chapterId={chapter.id}
                initialBody={chapter.body}
                scrollRef={editorScrollRef}
                aiFollowing={chatWriting || aiRunning}
                onFollowState={setFollowOff}
                onDirty={onDirty}
                onSaved={(ch) => {
                  onChapterSaved(ch);
                  setSavedAt(Date.now());
                }}
                apiRef={edApiRef}
              />
                {selPreview && (
                  <div className="nwx-air">
                    <div className="nwx-air-head">
                      <b>AI 的生成修改结果（局部）</b>
                      <span className="nwx-badge gen">
                        {ACTION_LABELS[selPreview.action] || '改写'}
                      </span>
                      {selVariants > 0 && (
                        <span className="nvc-hint" style={{ display: 'inline-flex',
                                                            gap: 6, alignItems: 'center' }}>
                          <button type="button" className="nws-chip"
                                  title="切回上一版（旧方案不会丢）"
                                  onClick={() => {
                                    const prevV = selHistRef.current[
                                      selHistRef.current.length - 1];
                                    selHistRef.current = selHistRef.current.slice(0, -1);
                                    setSelVariants(selHistRef.current.length);
                                    setSelPreview(prevV);
                                  }}>
                            ‹ 上一版
                          </button>
                          共 {selVariants + 1} 版
                        </span>
                      )}
                      <i>让文字更有画面感和情绪感</i>
                    </div>
                    <div className="nwx-air-cols">
                      <div className="nwx-air-col">
                        <span>原文</span>
                        <p>{((selPreview.aiSel && selPreview.aiSel.text)
                          || '（未选中原文）').slice(0, 800)}</p>
                      </div>
                      <div className="nwx-air-col ins">
                        <span>修改后<em>AI 生成</em></span>
                        <p>{String(selPreview.text || '').slice(0, 800)}</p>
                      </div>
                    </div>
                    <div className="nwx-air-ops">
                      <button type="button" className="ok"
                              onClick={() => {
                                applySel(selPreview.aiSel ? 'replace' : 'after');
                                selHistRef.current = []; setSelVariants(0);
                                sendFeedback('accept', 'selection');
                              }}>
                        <CheckOutlined /> 接受修改
                      </button>
                      <button type="button"
                              onClick={() => {
                                sendFeedback('reject', 'selection');
                                setSelPreview(null);
                                selHistRef.current = []; setSelVariants(0);
                              }}>
                        <CloseOutlined /> 拒绝
                      </button>
                      <button type="button"
                              onClick={() => {
                                const s = selPreview;
                                setSelPreview(null);
                                sendFeedback('reject', 'selection', '重新生成');
                                runAi(s.action, { aiSel: s.aiSel });
                              }}>
                        <ReloadOutlined /> 重新生成
                      </button>
                    </div>
                  </div>
                )}
              </>
            ) : (
              <div className="nw-empty">
                <div>{chapters.length
                  ? '在左侧选一章，或新建一章开始写作'
                  : '这本书还没有章节'}</div>
                <Button type="primary" icon={<PlusOutlined />}
                        onClick={() => setChModal({
                          title: `第${chapters.length + 1}章`, volume_idx: 1, outline: '' })}>
                  {chapters.length ? '新建章节' : '新建第一章'}
                </Button>
              </div>
            )}
          </section>
        {/* 看正文时的「返回顶部」：与全站同一个 .back-to-top 样式（滚过一段才浮出） */}
        <BackToTop containerRef={editorScrollRef} threshold={160} />
        {/* AI 跟写时用户上滚读上文了：给一个回到最新进度的入口 */}
        {chatWriting && followOff && (
          <button type="button" className="nwx-follow"
                  onClick={() => edApiRef.current?.follow()}>
            跟写中 · 回到最新
          </button>
        )}
        {!chatWriting && aiRunning && followOff && (
          <button type="button" className="nwx-follow"
                  onClick={() => edApiRef.current?.follow()}>
            AI 写正文 · 回到最新
          </button>
        )}
        <div className="nwx-foot">
          <span className="nwx-foot-nav">
            <Button size="small" type="text" title="上一章" icon={<LeftOutlined />}
                    disabled={!chapter || chNo(chapter) <= 1}
                    onClick={() => goChapter(-1)} />
            {/* 切换章节：不用下拉「选择框」，点当前章名弹出章节目录（带字数/待写） */}
            <Popover trigger="click" placement="top" destroyOnClose
                     onOpenChange={(o) => { if (!o) setChSwQ(''); }}
                     content={(
                       <div className="nwx-chsw">
                         <div className="nwx-chsw-head">
                           共 {chapters.length} 章 · 点任意一章切换
                         </div>
                         {chapters.length > 12 && (
                           <SearchInput size="small" value={chSwQ}
                                  placeholder="搜索章节"
                                  onChange={(e) => setChSwQ(e.target.value)} />
                         )}
                         <div className="nwx-chsw-list">
                           {chapters
                             .map((c) => ({ c, no: chNo(c) }))
                             .filter(({ c, no }) => {
                               const q = chSwQ.trim();
                               return !q || `第${no}章${c.title || ''}`.includes(q);
                             })
                             .map(({ c, no }) => (
                               <button type="button" key={c.id}
                                       className={`nwx-chsw-row${c.id === currentId ? ' on' : ''}`}
                                       onClick={() => {
                                         setChSwQ('');
                                         switchChapter(c.id);
                                       }}>
                                 <b>第 {no} 章</b>
                                 <span className="nwx-chsw-title">
                                   {chTitle(c)}
                                 </span>
                                 <span className="nwx-chsw-wc">
                                   {c.word_count ? `${c.word_count} 字` : '待写'}
                                 </span>
                               </button>
                             ))}
                         </div>
                       </div>
                     )}>
              <Button size="small" type="text" className="nwx-chsw-btn"
                      disabled={!chapters.length}
                      title={chapter
                        ? `切换章节（当前：第 ${chNo(chapter)} 章 · ${chTitle(chapter)}）`
                        : '切换章节'}>
                <span className="nwx-chsw-btn-t">
                  {chapter
                    ? `第 ${chNo(chapter)} 章 · ${chTitle(chapter)}`
                    : '切换章节'}
                </span>
                <DownOutlined className="nwx-chsw-caret" />
              </Button>
            </Popover>
            <Button size="small" type="text" title="下一章" icon={<RightOutlined />}
                    disabled={!chapter || chNo(chapter) >= chapters.length}
                    onClick={() => goChapter(1)} />
          </span>
          <span>{chapter ? `第 ${chNo(chapter)} / ${chapters.length} 章` : ''}</span>
          <span>正文 {(chapter?.word_count || 0).toLocaleString()} 字</span>
        </div>
      </main>

        {/* ========== 右栏：AI 助手 / 总览 / 快捷工具 ========== */}
        <aside className="nwx-right">
          <div className="nwx-assist">
            <div className="nwx-assist-head">
              <b>✦ AI 写作助手</b>
              <Select size="small" variant="borderless" className="nwx-sess"
                      popupMatchSelectWidth={false}
                      value={chatSess.sid || undefined}
                      placeholder={chatSess.sessions.length ? '选择会话' : '新会话'}
                      disabled={chatSess.busy || !chatSess.sessions.length}
                      options={chatSess.sessions.map((s) => ({
                        value: s.id, label: s.title || '会话',
                      }))}
                      onChange={(v) => chatApiRef.current?.selectSession(Number(v))} />
              <Button size="small" type="text" title="新会话" icon={<PlusOutlined />}
                      disabled={chatSess.busy}
                      onClick={() => chatApiRef.current?.newSession()} />
              <span className="nwx-head-right">
                <span className="online">{agentStatus ? agentStatus.text : '已连接'}</span>
                <Tooltip title="更多 AI 设置（写手/评审模型、提示词、温度…）">
                  <Button size="small" type="text" icon={<SettingOutlined />}
                          onClick={() => go?.('#/settings?section=ai-novel')} />
                </Tooltip>
              </span>
            </div>
            <NovelSessionChat uid={uid} mode="panel"
                              apiRef={chatApiRef}
                              showSessionBar={false}
                              aiAvatar={coverUrl(novel)}
                              suggestions={(health?.risks || []).map((r) => r.text)}
                              externalBusy={aiRunning}
                              onStopExternal={() => { stopAiRef.current = true; }}
                              onSessionsChange={setChatSess}
                              onChanged={() => load()}
                              commands={commands}
                              command={dockCmd}
                              onCommandUsed={() => setDockCmd(null)}
                              onStatus={setAgentStatus}
                              focusSignal={chatFocus}
                              placeholder="告诉我你想怎么修改这段文字……"
                              extras={thinkingPicker}
                              extrasRight={modelPicker} />
          </div>
        </aside>

      <NovelAiBar
        ref={aiBarRef}
        open={aiOpen} uid={uid} chapterId={currentId}
        getAiSelection={() => edApiRef.current?.sel() ?? null}
        noKey={noKey} running={aiRunning}
        preview={null}
        onApplySel={applySel}
        onDiscardSel={() => setSelPreview(null)}
        onRun={runAi}
        onClose={() => setAiOpen(false)}
        go={go}
      />

      {/* 生成结果已并入右上通知卡 + 顶部变更条 + 中栏 AI 结果卡（旧悬浮球已废除） */}

      {/* AI 过程浮窗：只在有 AI 动作或对话开着时出现 */}
      {(aiRunning || chatOpen) && (
        <AiChatBubble
          open={chatOpen} onToggle={() => setChatOpen((o) => !o)}
          live={bubbleLive} messages={bubbleMsgs}
          running={aiRunning}
          onStop={aiRunning ? () => { stopAiRef.current = true; } : undefined}
          onUndo={aiRunning ? undefined : () => {
            if (undoBody) edApiRef.current?.reset(undoBody);
            setUndoBody(null);
            sendFeedback('reject', 'agent_write', '撤销本次写入');
          }}
          label={bubbleLabel} />
      )}

      <NovelExportModal
        open={exportOpen} novel={novel} chapters={chapters}
        onClose={() => setExportOpen(false)}
        onExported={(ok, err) => {
          if (ok) message.success(ok);
          else if (err) message.error(err);
        }} />

      <NovelChangeHistory
        open={chgOpen}
        onClose={() => setChgOpen(false)}
        chapterId={currentId}
        chapterTitle={chapter?.title}
        onChanged={(ch) => {
          if (!ch) return;
          setChapters((old) => old.map((c) => (c.id === ch.id ? { ...c, ...ch } : c)));
          setRemoteBody(ch.id, ch.body || '');
          edApiRef.current?.reset(ch.body || '');
          setIssues(null);   // 回滚后旧审查结论作废
        }}
      />

      {/* 作品总览：唯一「看 + 改」面板（左栏入口 / AI 变更条 / 通知卡都落到这里） */}
      <NovelBookPanel
        open={!!bookTab}
        tab={bookTab}
        uid={uid}
        novel={novel || {}}
        chapters={chapters}
        bible={bible}
        chapter={chapter}
        currentNo={chapter ? chNo(chapter) : 0}
        health={health}
        aiRunning={aiRunning}
        issues={reviewList}
        archiveData={archiveData}
        planJob={planJob}
        suggestions={bibleSuggestions}
        onDismissSuggestion={(s) => setBibleSuggestions(
          (old) => (old || []).filter((x) => x !== s))}
        onRunAi={runAi}
        onNovelReload={(n) => setNovel(n)}
        onBibleReload={(cards) => setBible(cards)}
        onApplyArchive={applyArchive}
        onFixIssue={fixIssue}
        onDismissIssue={dismissIssue}
        onPlanVolume={planVolume}
        fillJob={fillJob}
        onFillBible={fillBible}
        onClose={() => setBookTab(null)}
        /* 面板里点章不关面板：接着看这一章的细纲/存档就是本意 */
        onSwitchChapter={switchChapter}
      />

      <StyleLibrary open={styleLib} onClose={() => setStyleLib(false)}
                    onSaved={setStyles} />
      <input ref={coverInputRef} type="file" hidden accept={COVER_ACCEPT}
             onChange={onCoverPicked} />

      {/* 正文冲突二选一：AI 写入 vs 本地未保存输入（谁也不默默吞谁） */}
      <Modal open={!!conflict} title="本章正文有冲突" width={520}
             okText="载入 AI 新稿" okButtonProps={{ danger: true }}
             cancelText="保留我的版本"
             onOk={() => resolveConflict(true)}
             onCancel={() => resolveConflict(false)}>
        <p>本章正文刚被 AI 更新，而你有未保存的改动。两边内容不一致，请选一边：</p>
        <p><b>载入 AI 新稿</b>：放弃本地未保存的改动，编辑器显示服务端最新正文。</p>
        <p><b>保留我的版本</b>：以当前编辑器内容为准，下一次自动保存会覆盖服务端正文。</p>
      </Modal>
    </div>
  );
}


/* 章节行（目录风：序号 + 标题 + 徽标 + 字数 + 悬停操作；AI 改过的行原位闪烁） */
function ChapterRow({ ch, no, current, onOpen, onMove, onRemove, flash }) {
  return (
    <li className={`${current ? 'on' : ''}${flash ? ' flash' : ''}`}>
      <button className="nwc-row" onClick={onOpen}>
        <span className={`nwc-dot ${ch.status || 'empty'}`}
              title={DOT_TITLE[ch.status] || '未写'} />
        <span className="nwc-no">{no}</span>
        <span className="nwc-title">{ch.title || '未命名'}</span>
        {(ch.card?.suspense ?? 0) >= 8 && (
          <span className="nwc-dotb hot" title="悬念强度 ≥ 8" />)}
        {['大', '重大'].includes(ch.card?.turn) && (
          <span className="nwc-dotb turn" title={`转折量级：${ch.card.turn}`} />)}
        {flash?.delta ? (
          <span className="nwc-delta">
            {flash.delta > 0 ? '+' : ''}{flash.delta.toLocaleString()} 字
          </span>
        ) : null}
        {flash?.score != null && (
          <span className="nwc-delta score">匹配 {flash.score}%</span>
        )}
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
