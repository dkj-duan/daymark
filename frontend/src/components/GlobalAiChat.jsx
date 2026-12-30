/**
 * 全局 AI 对话工作台（右停靠常驻侧栏 + 宽屏沉浸双形态 + 多会话持久化）。
 * 支持：12 源本机知识库与按项目过滤、当前页内容感知、拖入本地文档临时分析、
 * 个人长期记忆、/ 斜杠指令与 Prompt 片段库、正文 [1] 角标悬停预览、
 * 答完一键存笔记 / 转待办 / 进收件箱、会话搜索/置顶/导出与智能流式滚底。
 */
import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { App as AntApp, Button, Input, Modal, Popover, Select, Switch, Tooltip } from 'antd';
import {
  ArrowDownOutlined, ArrowRightOutlined, ArrowUpOutlined, BookOutlined, BorderOutlined,
  BulbOutlined, CheckSquareOutlined, CloseOutlined, CodeOutlined, CompressOutlined,
  CopyOutlined, DatabaseOutlined, DeleteOutlined, DownloadOutlined, DownOutlined,
  ExpandOutlined, FileAddOutlined, FileTextOutlined, FolderOpenOutlined,
  FundProjectionScreenOutlined, GithubOutlined, GlobalOutlined, HistoryOutlined,
  InboxOutlined, LoadingOutlined, PaperClipOutlined, PlusOutlined, PushpinFilled,
  PushpinOutlined, ReloadOutlined, RightOutlined, RobotOutlined, SearchOutlined,
  SettingOutlined, SnippetsOutlined, StarOutlined,
} from '@ant-design/icons';
import { api } from '../lib/api.js';
import { AI_ATTACHMENT_ACCEPT, clipboardFilesFromEvent, extractAiAttachments } from '../lib/aiAttachments.js';
import { Markdown } from '../lib/markdown.jsx';
import { PAGES } from '../lib/routes.js';
import {
  ALL_SCOPES, closeGlobalChat, consumePendingGlobalAttachment, CORE_SCOPES,
  deleteGlobalChatSession, exportGlobalChatMarkdown, hydrateGlobalChatFromDb,
  newGlobalChatSession, selectGlobalChatSession, sendGlobalChatMessage,
  setGlobalChatMode, setGlobalChatRetrieval, setGlobalChatWidth,
  stopGlobalChatStream, togglePinGlobalChatSession,
  updateGlobalChatProposalState, useGlobalChat,
} from '../lib/globalChatStore.js';
import AiModelControl from './AiModelControl.jsx';
import AiErrorBox from './AiErrorBox.jsx';
import CopilotActionCard from './CopilotActionCard.jsx';

const CORE_SCOPE_ITEMS = [
  { key: 'notes', label: '笔记', icon: <FileTextOutlined /> },
  { key: 'devlog', label: '开发日志', icon: <BookOutlined /> },
  { key: 'report', label: '周期报告', icon: <FundProjectionScreenOutlined /> },
  { key: 'inbox', label: '收件箱', icon: <InboxOutlined /> },
  { key: 'todo', label: '待办', icon: <CheckSquareOutlined /> },
  { key: 'git', label: 'Git/随手记', icon: <GithubOutlined /> },
];

const EXTRA_SCOPE_ITEMS = [
  { key: 'github_favs', label: 'GitHub 收藏', icon: <StarOutlined /> },
  { key: 'ssh_ops', label: 'SSH 运维', icon: <CodeOutlined /> },
  { key: 'clipboard', label: '剪贴板', icon: <SnippetsOutlined /> },
  { key: 'monitors', label: '站点监控', icon: <GlobalOutlined /> },
  { key: 'memory', label: '屏幕记忆', icon: <HistoryOutlined /> },
  { key: 'local_files', label: '本机文档', icon: <FolderOpenOutlined /> },
];

const ALL_SCOPE_ITEMS = [...CORE_SCOPE_ITEMS, ...EXTRA_SCOPE_ITEMS];

const TIME_OPTIONS = [
  { value: 0, label: '全部时间' },
  { value: 30, label: '近 30 天' },
  { value: 90, label: '近 90 天' },
  { value: 365, label: '近一年' },
];

const QUICK_PROMPTS = [
  { label: '实时查本机端口', q: '帮我查一下本机现在有哪些常见开发端口（如 8080/3000/5173/8686）在监听？' },
  { label: '今日提交与待办', q: '我今天写了多少条提交、还有几个高优先级或即将到期的待办？' },
  { label: '站点与证书巡检', q: '帮我实时检查一下监控站点状态，有没有故障或 30 天内快到期的证书？' },
  { label: '整理并建待办', q: '结合我最近的工作记录，提炼 3 条最该优先跟进的待办并生成确认卡片。' },
];

const BUILTIN_SLASH = [
  { id: 'sl-page', cmd: '/总结当前页', desc: '提炼当前正在查看页面的核心结论与待办项', text: '请帮我总结当前页面内容的核心要点，并列出需要注意的风险或后续行动项：' },
  { id: 'sl-week', cmd: '/本周复盘', desc: '汇总近期开发日志、提交与完成待办', text: '请结合我最近一周的开发日志、Git 提交和待办，帮我整理一份结构化工作复盘（成果、阻塞与下周重点）。' },
  { id: 'sl-ops', cmd: '/排障复盘', desc: '梳理历史故障根因与可执行命令', text: '请结合历史记录与 SSH 运维笔记，梳理以下故障的根因、排查命令和彻底解决方案：' },
  { id: 'sl-todo', cmd: '/提炼待办', desc: '把零散信息拆解为可执行任务清单', text: '请从以下内容中提炼出清晰的待办清单（按优先级排序，每条可落地执行）：\n' },
  { id: 'sl-polish', cmd: '/润色改写', desc: '优化表达为专业、简洁的书面稿', text: '请帮我把下面这段文字润色得更专业、简洁且重点突出：\n' },
];

const SOURCE_TONE = {
  notes: 'blue',
  devlog: 'teal',
  report: 'purple',
  inbox: 'amber',
  todo: 'green',
  git: 'indigo',
  github_favs: 'amber',
  ssh_ops: 'cyan',
  clipboard: 'blue',
  monitors: 'rose',
  memory: 'purple',
  local_files: 'teal',
};

function fmtRelTime(ts) {
  const diff = Math.max(0, Math.floor((Date.now() - (Number(ts) || 0)) / 1000));
  if (diff < 60) return '刚刚';
  if (diff < 3600) return `${Math.floor(diff / 60)} 分钟前`;
  if (diff < 86400) return `${Math.floor(diff / 3600)} 小时前`;
  const d = new Date(ts);
  return `${d.getMonth() + 1}/${d.getDate()}`;
}

function buildActivePageInfo(route) {
  if (!route || !route.page) return null;
  if (route.page === 'notes' && route.uid) {
    return { page: 'notes', uid: route.uid, label: '当前笔记' };
  }
  if (route.page === 'records') {
    const day = route.day || new Date().toISOString().slice(0, 10);
    return { page: 'records', day, label: `${day} 记录` };
  }
  if (route.page === 'reports' && route.kind && route.period) {
    return { page: 'reports', kind: route.kind, period: route.period, label: `报告 ${route.period}` };
  }
  if (route.page === 'inbox' && route.id) {
    return { page: 'inbox', id: route.id, label: '当前收件' };
  }
  if (route.page === 'monitor' && route.monitorId) {
    return { page: 'monitor', monitor_id: route.monitorId, label: '当前站点' };
  }
  if (route.page === 'git' && route.projectId) {
    return { page: 'git', project_id: route.projectId, label: '当前项目' };
  }
  return null;
}

export default function GlobalAiChat({ route = null, currentPage = 'home', go }) {
  const { message } = AntApp.useApp();
  const chat = useGlobalChat();
  const [input, setInput] = useState('');
  const [expandedCites, setExpandedCites] = useState({});
  const [expandedReason, setExpandedReason] = useState({});
  const [expandedTools, setExpandedTools] = useState({});
  const [historyOpen, setHistoryOpen] = useState(false);
  const [sessionQuery, setSessionQuery] = useState('');
  const [kbOpen, setKbOpen] = useState(false);
  const [memOpen, setMemOpen] = useState(false);
  const [memories, setMemories] = useState([]);
  const [memDraft, setMemDraft] = useState('');
  const [projects, setProjects] = useState([]);
  const [snippets, setSnippets] = useState([]);
  const [attachments, setAttachments] = useState([]);
  const [extracting, setExtracting] = useState(false);
  const [draggingFile, setDraggingFile] = useState(false);
  const [imgPreview, setImgPreview] = useState(null);
  const [slashIndex, setSlashIndex] = useState(0);
  const [hoverCite, setHoverCite] = useState(null);
  const [resizing, setResizing] = useState(false);
  const [showJumpBottom, setShowJumpBottom] = useState(false);
  const [mounted, setMounted] = useState(chat.open);
  const [closing, setClosing] = useState(false);

  useEffect(() => {
    if (chat.open) {
      setMounted(true);
      setClosing(false);
      return undefined;
    }
    if (!mounted) return undefined;
    setClosing(true);
    const t = window.setTimeout(() => {
      setMounted(false);
      setClosing(false);
    }, 220);
    return () => window.clearTimeout(t);
  }, [chat.open, mounted]);

  const scrollRef = useRef(null);
  const inputRef = useRef(null);
  const fileInputRef = useRef(null);
  const stickToBottomRef = useRef(true);
  const autoScrollingRef = useRef(false);

  const activeSession = useMemo(
    () => chat.sessions.find((s) => s.id === chat.activeId) || chat.sessions[0],
    [chat.sessions, chat.activeId],
  );
  const turns = activeSession?.turns || [];
  const isBusy = !!chat.busyJobId;
  const pageKey = route?.page || currentPage;
  const pageLabel = PAGES[pageKey]?.tip || PAGES[pageKey]?.label || pageKey;
  const activePage = useMemo(() => buildActivePageInfo(route), [route]);

  // 打开面板时拉取数据库会话、项目列表、长期记忆与 Prompt 片段库
  useEffect(() => {
    if (!chat.open) return;
    hydrateGlobalChatFromDb();
    let alive = true;
    api('GET', '/api/report/projects')
      .then((res) => {
        if (!alive) return;
        const list = Array.isArray(res) ? res : (res?.items || res?.projects || []);
        setProjects(list);
      })
      .catch(() => { /* ignore */ });
    api('GET', '/api/ai/global-memory')
      .then((res) => { if (alive) setMemories(res?.items || []); })
      .catch(() => { /* ignore */ });
    api('GET', '/api/ai/prompts')
      .then((res) => { if (alive) setSnippets(res?.items || []); })
      .catch(() => { /* ignore */ });
    return () => { alive = false; };
  }, [chat.open]);

  // 消费来自截图工具条 / 钉图 / 截图页「问 AI」的待附带截图
  useEffect(() => {
    if (!chat.open || !chat.pendingAttachment) return;
    const item = consumePendingGlobalAttachment();
    if (!item?.attachment) return;
    const att = item.attachment;
    setAttachments((prev) => [
      ...prev.filter((a) => a.name !== att.name),
      {
        id: item.id || `${Date.now().toString(36)}`,
        kind: att.kind === 'image' ? 'image' : 'file',
        name: att.name || '截图.png',
        text: att.text || att.ocr_text || '',
        chars: Number(att.chars || 0),
        data_url: att.data_url || '',
        ocr_text: att.ocr_text || '',
        width: Number(att.width || 0),
        height: Number(att.height || 0),
        mime: att.mime || '',
      },
    ].slice(-4));
    if (item.prompt) {
      setInput((prev) => prev || item.prompt);
    }
    window.setTimeout(() => inputRef.current?.focus(), 80);
  }, [chat.open, chat.pendingAttachment]);

  // 打开面板或切换会话时自动聚焦输入框
  useEffect(() => {
    if (!chat.open) return;
    const t = window.setTimeout(() => inputRef.current?.focus(), 60);
    return () => window.clearTimeout(t);
  }, [chat.open, chat.activeId, chat.mode]);

  // 宽屏模式按 Esc 收回侧栏模式
  useEffect(() => {
    if (!chat.open || chat.mode !== 'wide') return undefined;
    const onKey = (e) => {
      if (e.key === 'Escape') {
        e.preventDefault();
        setGlobalChatMode('dock');
      }
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [chat.open, chat.mode]);

  const scrollToLatest = useCallback((smooth = false) => {
    const el = scrollRef.current;
    if (!el) return;
    stickToBottomRef.current = true;
    setShowJumpBottom(false);
    autoScrollingRef.current = true;
    if (smooth) {
      el.scrollTo({ top: el.scrollHeight, behavior: 'smooth' });
      window.setTimeout(() => { autoScrollingRef.current = false; }, 320);
    } else {
      el.scrollTop = el.scrollHeight;
      window.requestAnimationFrame(() => { autoScrollingRef.current = false; });
    }
  }, []);

  const handleStreamScroll = useCallback(() => {
    const el = scrollRef.current;
    if (!el || autoScrollingRef.current) return;
    setHoverCite(null);
    const dist = el.scrollHeight - el.scrollTop - el.clientHeight;
    if (dist <= 44) {
      stickToBottomRef.current = true;
      setShowJumpBottom(false);
    } else if (dist > 72) {
      stickToBottomRef.current = false;
      setShowJumpBottom(true);
    }
  }, []);

  const handleStreamWheel = useCallback((e) => {
    if (e.deltaY < 0) {
      const el = scrollRef.current;
      if (el && el.scrollHeight > el.clientHeight + 24) {
        stickToBottomRef.current = false;
        setShowJumpBottom(true);
      }
    }
  }, []);

  useEffect(() => {
    if (!chat.open) return;
    const t = window.setTimeout(() => scrollToLatest(false), 30);
    return () => window.clearTimeout(t);
  }, [chat.open, chat.activeId, scrollToLatest]);

  const lastTurn = turns[turns.length - 1];
  useEffect(() => {
    if (!chat.open || !stickToBottomRef.current) return;
    const raf = window.requestAnimationFrame(() => {
      const el = scrollRef.current;
      if (!el || !stickToBottomRef.current) return;
      autoScrollingRef.current = true;
      el.scrollTop = el.scrollHeight;
      window.requestAnimationFrame(() => { autoScrollingRef.current = false; });
    });
    return () => window.cancelAnimationFrame(raf);
  }, [
    chat.open, turns.length, lastTurn?.answer, lastTurn?.reasoning,
    lastTurn?.loading, lastTurn?.streaming, lastTurn?.citations?.length,
    lastTurn?.events?.length, lastTurn?.proposals?.length,
  ]);

  // 拖拽调节右停靠侧栏宽度
  const startResize = useCallback((e) => {
    e.preventDefault();
    setResizing(true);
    const startX = e.clientX;
    const startW = chat.width;
    const onMove = (ev) => setGlobalChatWidth(startW + (startX - ev.clientX));
    const onUp = () => {
      setResizing(false);
      window.removeEventListener('mousemove', onMove);
      window.removeEventListener('mouseup', onUp);
    };
    window.addEventListener('mousemove', onMove);
    window.addEventListener('mouseup', onUp);
  }, [chat.width]);

  // 斜杠指令候选（内置 + 用户的跨场景 Prompt 片段库）
  const slashItems = useMemo(() => {
    if (!input.startsWith('/') || input.includes('\n')) return [];
    const kw = input.slice(1).trim().toLowerCase();
    const userItems = snippets.map((s) => ({
      id: `sp-${s.id}`,
      cmd: `/${s.title}`,
      desc: s.category ? `片段 · ${s.category}` : '自定义 Prompt',
      text: s.content,
    }));
    const merged = [...BUILTIN_SLASH, ...userItems];
    if (!kw) return merged.slice(0, 8);
    return merged.filter((it) => (
      it.cmd.toLowerCase().includes(kw) || it.desc.toLowerCase().includes(kw)
    )).slice(0, 8);
  }, [input, snippets]);

  useEffect(() => { setSlashIndex(0); }, [slashItems.length, input]);

  const applySlashItem = (item) => {
    if (!item) return;
    setInput(item.text);
    window.requestAnimationFrame(() => {
      const el = inputRef.current;
      if (el) {
        el.focus();
        el.style.height = 'auto';
        el.style.height = `${Math.min(el.scrollHeight, 136)}px`;
      }
    });
  };

  // 粘贴、拖入或选择本地图片/文档解析
  const handleFiles = useCallback(async (fileList) => {
    const files = Array.from(fileList || []);
    if (!files.length) return;
    setExtracting(true);
    try {
      const parsed = await extractAiAttachments(files, {
        maxCount: 4,
        onWarning: (msg) => message.warning(msg),
        onError: (msg) => message.error(msg),
      });
      if (parsed.length) {
        setAttachments((prev) => [...prev, ...parsed].slice(-4));
      }
    } finally {
      setExtracting(false);
    }
  }, [message]);

  const handlePaste = useCallback((e) => {
    const files = clipboardFilesFromEvent(e);
    if (!files.length) return;
    e.preventDefault();
    handleFiles(files);
  }, [handleFiles]);

  const handleSend = useCallback((rawText, localOnly = false) => {
    const raw = String(rawText ?? input).trim();
    const attsToSend = attachments;
    const text = raw || (!localOnly && attsToSend.length ? '请查看并分析我附带的图片或文件。' : '');
    if (!text) return;
    setInput('');
    setAttachments([]);
    if (inputRef.current) inputRef.current.style.height = 'auto';
    stickToBottomRef.current = true;
    setShowJumpBottom(false);
    sendGlobalChatMessage(text, {
      localOnly,
      pageContext: pageLabel,
      activePage,
      attachments: attsToSend,
    });
    window.requestAnimationFrame(() => scrollToLatest(false));
  }, [input, attachments, pageLabel, activePage, scrollToLatest]);

  const handleTextareaChange = (e) => {
    setInput(e.target.value);
    const el = e.target;
    el.style.height = 'auto';
    el.style.height = `${Math.min(el.scrollHeight, 136)}px`;
  };

  const jumpToCitation = useCallback(async (cit) => {
    if (!cit) return;
    setHoverCite(null);
    if (cit.source === 'local_files' && cit.file_path) {
      try {
        await api('POST', '/api/files/reveal', { path: cit.file_path });
        message.success('已在资源管理器中定位文件');
        return;
      } catch {
        // 降级跳文件管理页
      }
    }
    if (!cit.href) return;
    if (chat.mode === 'wide') {
      setGlobalChatMode('dock');
    }
    go?.(cit.href);
  }, [chat.mode, go, message]);

  const handleMarkdownClick = useCallback((e, turn) => {
    const link = e.target?.closest?.('a.qa-cite-ref');
    if (!link) return;
    e.preventDefault();
    const idx = Number(link.getAttribute('data-cite'));
    const cit = (turn.citations || []).find((c) => c.index === idx);
    if (cit) jumpToCitation(cit);
  }, [jumpToCitation]);

  const handleMarkdownMouseOver = useCallback((e, turn) => {
    const link = e.target?.closest?.('a.qa-cite-ref');
    if (!link) return;
    const idx = Number(link.getAttribute('data-cite'));
    const cit = (turn.citations || []).find((c) => c.index === idx);
    if (!cit) return;
    const rect = link.getBoundingClientRect();
    setHoverCite({ cit, x: rect.left + rect.width / 2, y: rect.top });
  }, []);

  const handleMarkdownMouseOut = useCallback((e) => {
    if (e.target?.closest?.('a.qa-cite-ref')) {
      setHoverCite(null);
    }
  }, []);

  // ── 答完一键沉淀（存笔记 / 转待办 / 进收件箱） ──
  const saveTurnAsNote = async (turn) => {
    const title = String(turn.question || 'AI 对话整理').slice(0, 60);
    const refs = (turn.sourceChecked ? turn.citations || [] : []).map((c) => `- [${c.index}] ${c.source_label} · ${c.title}${c.date ? ` (${c.date})` : ''}`).join('\n');
    const body = `${turn.answer || ''}${refs ? `\n\n---\n### 参考来源\n${refs}` : ''}`;
    try {
      const res = await api('POST', '/api/notes', { title, body, tags: 'AI整理' });
      const uid = res?.note?.uid;
      window.dispatchEvent(new Event('vigil-badges-refresh'));
      message.success({
        content: (
          <span>
            已存为笔记
            {uid && (
              <button
                type="button"
                className="gchat-toast-link"
                onClick={() => { if (chat.mode === 'wide') setGlobalChatMode('dock'); go?.(`#/notes/${uid}`); }}
              >
                立即查看 →
              </button>
            )}
          </span>
        ),
        duration: 4,
      });
    } catch (err) {
      message.error(`存为笔记失败：${err.message}`);
    }
  };

  const saveTurnAsTodo = async (turn) => {
    const title = String(turn.question || 'AI 梳理待办').slice(0, 120);
    const notes = String(turn.answer || '').slice(0, 1800);
    try {
      await api('POST', '/api/todos', { title, notes, priority: 1, tags: 'AI' });
      window.dispatchEvent(new Event('vigil-badges-refresh'));
      message.success('已加入待办清单');
    } catch (err) {
      message.error(`转待办失败：${err.message}`);
    }
  };

  const saveTurnAsInbox = async (turn) => {
    const text = `【AI 问答】${turn.question}\n\n${turn.answer || ''}`;
    try {
      await api('POST', '/api/inbox', { source: 'quick', text });
      window.dispatchEvent(new Event('vigil-badges-refresh'));
      message.success('已存入统一收件箱');
    } catch (err) {
      message.error(`存入收件箱失败：${err.message}`);
    }
  };

  const handleExportMd = () => {
    const md = exportGlobalChatMarkdown(activeSession);
    if (!md) return;
    const blob = new Blob([md], { type: 'text/markdown;charset=utf-8' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = `${(activeSession?.title || 'daymark-chat').replace(/[\\/:*?"<>|]/g, '_')}.md`;
    a.click();
    URL.revokeObjectURL(url);
    message.success('已导出 Markdown 对话记录');
  };

  const handleAddMemory = async () => {
    const txt = memDraft.trim();
    if (!txt) return;
    try {
      const res = await api('POST', '/api/ai/global-memory', { text: txt });
      setMemories(res.items || []);
      setMemDraft('');
      message.success('已记住这条偏好');
    } catch (err) {
      message.error(err.message || '保存记忆失败');
    }
  };

  const handleDelMemory = async (id) => {
    try {
      const res = await api('DELETE', `/api/ai/global-memory/${encodeURIComponent(id)}`);
      setMemories(res.items || []);
    } catch (err) {
      message.error(err.message || '删除失败');
    }
  };

  const toggleScope = (key) => {
    const cur = chat.scopes;
    if (cur.includes(key)) {
      if (cur.length === 1) return;
      setGlobalChatRetrieval({ scopes: cur.filter((k) => k !== key) });
    } else {
      setGlobalChatRetrieval({ scopes: [...cur, key] });
    }
  };

  const copyText = (text) => {
    if (!text) return;
    navigator.clipboard.writeText(text).then(
      () => message.success('已复制到剪贴板'),
      () => message.error('复制失败'),
    );
  };

  const activeProject = useMemo(
    () => projects.find((p) => Number(p.id) === Number(chat.projectId)),
    [projects, chat.projectId],
  );

  const kbLabel = useMemo(() => {
    if (!chat.useHistory) return '纯对话';
    if (activeProject) return activeProject.name;
    if (chat.scopes.length === 1) {
      const single = ALL_SCOPE_ITEMS.find((s) => s.key === chat.scopes[0]);
      return `知识库 · ${single?.label || '1 源'}`;
    }
    if (chat.days > 0) return `知识库 · ${chat.scopes.length} 源 · 近${chat.days}天`;
    return `知识库 · ${chat.scopes.length} 源`;
  }, [chat.useHistory, chat.scopes, chat.days, activeProject]);

  const kbTooltip = useMemo(() => {
    if (!chat.useHistory) return '当前为纯对话模式，点击可开启本机知识库检索';
    const names = ALL_SCOPE_ITEMS.filter((s) => chat.scopes.includes(s.key)).map((s) => s.label);
    const parts = [`已启用 ${names.length} 个数据源：${names.join('、')}`];
    if (activeProject) parts.push(`限定项目：${activeProject.name}`);
    if (chat.days > 0) parts.push(`时间范围：近 ${chat.days} 天`);
    return parts.join(' ｜ ');
  }, [chat.useHistory, chat.scopes, chat.days, activeProject]);

  const filteredSessions = useMemo(() => {
    const kw = sessionQuery.trim().toLowerCase();
    if (!kw) return chat.sessions;
    return chat.sessions.filter((s) => (
      String(s.title || '').toLowerCase().includes(kw)
      || (s.turns || []).some((t) => (
        String(t.question || '').toLowerCase().includes(kw)
        || String(t.answer || '').toLowerCase().includes(kw)
      ))
    ));
  }, [chat.sessions, sessionQuery]);

  if (!mounted) return null;

  const isWide = chat.mode === 'wide';

  const sessionListNode = (
    <div className="gchat-sessions">
      <div className="gchat-sessions-head">
        <span>历史会话 ({chat.sessions.length})</span>
        <Button
          size="small"
          type="text"
          icon={<PlusOutlined />}
          onClick={() => { newGlobalChatSession(); setHistoryOpen(false); }}
        >
          新对话
        </Button>
      </div>
      <div className="gchat-sessions-search">
        <Input
          size="small"
          allowClear
          prefix={<SearchOutlined style={{ color: 'var(--muted)' }} />}
          value={sessionQuery}
          onChange={(e) => setSessionQuery(e.target.value)}
          placeholder="搜索会话标题或内容…"
        />
      </div>
      <div className="gchat-sessions-list">
        {filteredSessions.map((s) => {
          const active = s.id === activeSession?.id;
          return (
            <div
              key={s.id}
              className={`gchat-session-item${active ? ' is-active' : ''}`}
              onClick={() => { selectGlobalChatSession(s.id); setHistoryOpen(false); }}
              role="button"
              tabIndex={0}
              onKeyDown={(e) => { if (e.key === 'Enter') { selectGlobalChatSession(s.id); setHistoryOpen(false); } }}
            >
              <div className="gchat-session-main">
                <div className="gchat-session-title">
                  {s.pinned && <PushpinFilled className="gchat-pin-mark" />}
                  <span>{s.title || '新对话'}</span>
                </div>
                <div className="gchat-session-meta">
                  {s.turns.length ? `${s.turns.length} 轮` : '空会话'} · {fmtRelTime(s.updatedAt)}
                </div>
              </div>
              <div className="gchat-session-ops">
                <button
                  type="button"
                  className={`gchat-session-op${s.pinned ? ' is-pinned' : ''}`}
                  title={s.pinned ? '取消置顶' : '置顶会话'}
                  onClick={(e) => { e.stopPropagation(); togglePinGlobalChatSession(s.id); }}
                >
                  {s.pinned ? <PushpinFilled /> : <PushpinOutlined />}
                </button>
                {chat.sessions.length > 1 && (
                  <button
                    type="button"
                    className="gchat-session-op is-del"
                    title="删除会话"
                    onClick={(e) => { e.stopPropagation(); deleteGlobalChatSession(s.id); }}
                  >
                    <DeleteOutlined />
                  </button>
                )}
              </div>
            </div>
          );
        })}
        {filteredSessions.length === 0 && (
          <div className="gchat-sessions-empty">未找到匹配会话</div>
        )}
      </div>
    </div>
  );

  const memoryPopoverContent = (
    <div className="gchat-mem-pop">
      <div className="gchat-kb-t">个人长期记忆（{memories.length}/20）</div>
      <div className="gchat-kb-s">每次全局对话自动带入，记录你的技术栈、项目简称或回答偏好。</div>
      <div className="gchat-mem-add">
        <Input
          size="small"
          value={memDraft}
          onChange={(e) => setMemDraft(e.target.value)}
          onPressEnter={handleAddMemory}
          placeholder="例如：先给结论和可执行命令，使用 Python/React"
        />
        <Button size="small" type="primary" disabled={!memDraft.trim()} onClick={handleAddMemory}>添加</Button>
      </div>
      <div className="gchat-mem-list">
        {memories.length === 0 ? (
          <div className="gchat-sessions-empty">暂无长期记忆</div>
        ) : memories.map((m) => (
          <div key={m.id} className="gchat-mem-item">
            <span>{m.text}</span>
            <button type="button" onClick={() => handleDelMemory(m.id)} title="删除">
              <CloseOutlined />
            </button>
          </div>
        ))}
      </div>
    </div>
  );

  const kbPopoverContent = (
    <div className="gchat-kb-pop">
      <div className="gchat-kb-row">
        <div>
          <div className="gchat-kb-t">实时工具与行动审批</div>
          <div className="gchat-kb-s">允许查本机端口/站点/提交/待办，写操作一律先出确认卡</div>
        </div>
        <Switch
          size="small"
          checked={chat.enableTools !== false}
          onChange={(v) => setGlobalChatRetrieval({ enableTools: v })}
        />
      </div>

      <div className="gchat-kb-row">
        <div>
          <div className="gchat-kb-t">结合本机知识库</div>
          <div className="gchat-kb-s">支持文本/PDF/Word/Excel 召回并自动脱敏，屏蔽 .env 与密码库</div>
        </div>
        <Switch
          size="small"
          checked={chat.useHistory}
          onChange={(v) => setGlobalChatRetrieval({ useHistory: v })}
        />
      </div>

      {chat.useHistory && (
        <>
          <div className="gchat-kb-sec-row">
            <span className="gchat-kb-sec">核心工作流（默认）</span>
            <div className="gchat-kb-quick">
              <button type="button" onClick={() => setGlobalChatRetrieval({ scopes: [...CORE_SCOPES] })}>核心</button>
              <button type="button" onClick={() => setGlobalChatRetrieval({ scopes: [...ALL_SCOPES] })}>全选</button>
            </div>
          </div>
          <div className="gchat-kb-chips">
            {CORE_SCOPE_ITEMS.map((s) => {
              const on = chat.scopes.includes(s.key);
              return (
                <button
                  key={s.key}
                  type="button"
                  className={`gchat-kb-chip${on ? ' is-active' : ''}`}
                  onClick={() => toggleScope(s.key)}
                >
                  {s.icon}
                  <span>{s.label}</span>
                </button>
              );
            })}
          </div>

          <div className="gchat-kb-sec">扩展数据源（按需开启）</div>
          <div className="gchat-kb-chips">
            {EXTRA_SCOPE_ITEMS.map((s) => {
              const on = chat.scopes.includes(s.key);
              return (
                <button
                  key={s.key}
                  type="button"
                  className={`gchat-kb-chip${on ? ' is-active' : ''}`}
                  onClick={() => toggleScope(s.key)}
                >
                  {s.icon}
                  <span>{s.label}</span>
                </button>
              );
            })}
          </div>

          <div className="gchat-kb-filters">
            <div className="gchat-kb-filter-col">
              <div className="gchat-kb-sec">限定项目</div>
              <Select
                size="small"
                value={chat.projectId || 0}
                onChange={(v) => setGlobalChatRetrieval({ projectId: v || 0 })}
                style={{ width: '100%' }}
                options={[
                  { value: 0, label: '全部项目' },
                  ...projects.map((p) => ({ value: Number(p.id), label: p.name })),
                ]}
              />
            </div>
            <div className="gchat-kb-filter-col">
              <div className="gchat-kb-sec">时间范围</div>
              <Select
                size="small"
                value={chat.days}
                onChange={(v) => setGlobalChatRetrieval({ days: v })}
                options={TIME_OPTIONS}
                style={{ width: '100%' }}
              />
            </div>
          </div>
        </>
      )}
    </div>
  );

  return (
    <aside
      className={`gchat-panel${isWide ? ' is-wide' : ' is-dock'}${closing ? ' is-closing' : ''}${resizing ? ' is-resizing' : ''}`}
      style={!isWide ? { width: closing ? 0 : chat.width } : undefined}
      aria-label="全局 AI 对话"
      aria-hidden={closing || undefined}
    >
      {!isWide && (
        <div
          className="gchat-resizer"
          onMouseDown={startResize}
          title="拖动调整对话栏宽度"
          role="separator"
          aria-orientation="vertical"
        />
      )}

      {isWide && <div className="gchat-wide-rail">{sessionListNode}</div>}

      <div className="gchat-main">
        <header className="gchat-head">
          <div className="gchat-head-l">
            {!isWide ? (
              <Popover
                trigger="click"
                placement="bottomLeft"
                open={historyOpen}
                onOpenChange={setHistoryOpen}
                content={sessionListNode}
                overlayClassName="gchat-popover"
              >
                <button type="button" className="gchat-title-btn" title="切换或搜索历史会话">
                  <HistoryOutlined />
                  <span className="gchat-title-text">{activeSession?.title || 'AI 对话'}</span>
                  <DownOutlined className="gchat-title-chev" />
                </button>
              </Popover>
            ) : (
              <div className="gchat-wide-title">
                <RobotOutlined />
                <span>{activeSession?.title || '新对话'}</span>
              </div>
            )}
          </div>

          <div className="gchat-head-r">
            <Popover
              trigger="click"
              placement="bottomRight"
              open={memOpen}
              onOpenChange={setMemOpen}
              content={memoryPopoverContent}
              overlayClassName="gchat-popover"
            >
              <Tooltip title={`个人长期记忆（${memories.length} 条）`}>
                <button
                  type="button"
                  className={`gchat-ico-btn${memories.length ? ' is-lit' : ''}`}
                  aria-label="个人长期记忆"
                >
                  <BulbOutlined />
                </button>
              </Tooltip>
            </Popover>
            {turns.length > 0 && (
              <Tooltip title="导出当前会话为 Markdown">
                <button
                  type="button"
                  className="gchat-ico-btn"
                  onClick={handleExportMd}
                  aria-label="导出 Markdown"
                >
                  <DownloadOutlined />
                </button>
              </Tooltip>
            )}
            <Tooltip title="新建对话">
              <button
                type="button"
                className="gchat-ico-btn"
                onClick={() => newGlobalChatSession()}
                aria-label="新建对话"
              >
                <PlusOutlined />
              </button>
            </Tooltip>
            <Tooltip title={isWide ? '收回为右侧栏（Esc）' : '展开宽屏对话'}>
              <button
                type="button"
                className="gchat-ico-btn"
                onClick={() => setGlobalChatMode(isWide ? 'dock' : 'wide')}
                aria-label={isWide ? '收回侧栏' : '展开宽屏'}
              >
                {isWide ? <CompressOutlined /> : <ExpandOutlined />}
              </button>
            </Tooltip>
            <Tooltip title="关闭对话栏（Ctrl+Shift+L 随时呼出）">
              <button
                type="button"
                className="gchat-ico-btn"
                onClick={closeGlobalChat}
                aria-label="关闭"
              >
                <CloseOutlined />
              </button>
            </Tooltip>
          </div>
        </header>

        <div className="gchat-stream-shell">
          <div
            className="gchat-stream"
            ref={scrollRef}
            onScroll={handleStreamScroll}
            onWheel={handleStreamWheel}
          >
            <div className="gchat-stream-inner">
              {turns.length === 0 ? (
                <div className="gchat-empty">
                  <div className="gchat-empty-ico"><RobotOutlined /></div>
                  <h3>有什么我可以帮你的？</h3>
                  <p>
                    支持 12 源本机知识库、读取当前页、拖入文档提问与输入 <code>/</code> 呼出指令；
                    快捷键 <code>Ctrl+Shift+L</code> 随时展开或收起。
                  </p>
                  <div className="gchat-prompts">
                    {QUICK_PROMPTS.map((item) => (
                      <button
                        key={item.label}
                        type="button"
                        className="gchat-prompt-chip"
                        onClick={() => handleSend(item.q, false)}
                      >
                        <span className="gchat-prompt-tag">{item.label}</span>
                        <span className="gchat-prompt-text">{item.q}</span>
                      </button>
                    ))}
                  </div>
                </div>
              ) : (
                <div className="gchat-turns">
                  {turns.map((turn) => {
                    const cites = turn.citations || [];
                    const isSearch = turn.localOnly || turn.noAiKey || turn.legacySources;
                    const sourceLabel = turn.legacySources ? '历史检索候选' : isSearch ? '本地检索结果' : '本轮引用';
                    const events = turn.events || [];
                    const proposals = turn.proposals || [];
                    const showAllCites = !!expandedCites[turn.id];
                    const showReason = !!expandedReason[turn.id];
                    const showTools = !!expandedTools[turn.id];
                    return (
                      <div key={turn.id} className="gchat-turn">
                        <div className="gchat-user-row">
                          <div className="gchat-user-col">
                            {(turn.pageDocLabel || turn.attachmentNames?.length > 0 || turn.attachmentPreviews?.length > 0) && (
                              <div className="gchat-user-ctx">
                                {turn.pageDocLabel && <span><FileTextOutlined /> {turn.pageDocLabel}</span>}
                                {(turn.attachmentPreviews || []).map((img, idx) => (
                                  <button
                                    key={`${img.name}-${idx}`}
                                    type="button"
                                    className="gchat-user-img-btn"
                                    title={`点击查看大图：${img.name}`}
                                    onClick={() => setImgPreview(img)}
                                  >
                                    <img src={img.data_url} alt={img.name} />
                                  </button>
                                ))}
                                {(turn.attachmentNames || [])
                                  .filter((n) => !(turn.attachmentPreviews || []).some((p) => p.name === n))
                                  .map((n) => (
                                    <span key={n}><PaperClipOutlined /> {n}</span>
                                  ))}
                              </div>
                            )}
                            <div className="gchat-user-bubble">{turn.question}</div>
                          </div>
                        </div>

                        <div className="gchat-ai-row">
                          <div className="gchat-ai-head">
                            <span className="gchat-ai-avatar"><RobotOutlined /></span>
                            {turn.loading || turn.streaming ? (
                              <span className="gchat-ai-status is-busy">
                                <LoadingOutlined spin />
                                {turn.activity
                                  ? turn.activity
                                  : turn.loading
                                    ? (turn.useHistory ? '正在检索本机历史…' : '正在连接模型…')
                                    : (cites.length > 0 ? `参考 ${cites.length} 条记录生成中…` : '生成中…')}
                              </span>
                            ) : (
                              <span className="gchat-ai-status">
                                {turn.localOnly
                                  ? `仅本地检索 · 命中 ${cites.length} 条`
                                  : (turn.model || 'AI 助手')}
                                {!isSearch && turn.useHistory && cites.length > 0
                                  ? ` · 引用 ${cites.length} 条历史` : ''}
                              </span>
                            )}

                            {turn.reasoning && (
                              <button
                                type="button"
                                className="gchat-inline-btn"
                                onClick={() => setExpandedReason((p) => ({ ...p, [turn.id]: !p[turn.id] }))}
                              >
                                {showReason ? <DownOutlined /> : <RightOutlined />}
                                <span>思考过程</span>
                              </button>
                            )}
                          </div>

                          {showReason && turn.reasoning && (
                            <div className="gchat-reasoning">{turn.reasoning}</div>
                          )}

                          {events.length > 0 && (
                            <div className="gchat-tools-box">
                              <button
                                type="button"
                                className="gchat-tools-toggle"
                                onClick={() => setExpandedTools((p) => ({ ...p, [turn.id]: !showTools }))}
                              >
                                {showTools ? <DownOutlined /> : <RightOutlined />}
                                <span>
                                  {events.some((ev) => ev.status === 'running')
                                    ? `正在执行实时查证 (${events.length})…`
                                    : `已调用 ${events.length} 项本机工具`}
                                </span>
                              </button>
                              {showTools && (
                                <div className="gchat-tools-list">
                                  {events.map((ev) => (
                                    <div key={ev.id} className="gchat-tool-row">
                                      <span className={`gchat-tool-st is-${ev.status || 'ok'}`}>
                                        {ev.status === 'running' ? <LoadingOutlined spin /> : ev.status === 'error' ? '!' : '✓'}
                                      </span>
                                      <span className="gchat-tool-label">{ev.label}</span>
                                      {ev.summary && <span className="gchat-tool-sum">{ev.summary}</span>}
                                      {typeof ev.ms === 'number' && <span className="gchat-tool-ms">{ev.ms}ms</span>}
                                    </div>
                                  ))}
                                </div>
                              )}
                            </div>
                          )}

                          {turn.error && <AiErrorBox text={turn.error} className="gchat-err" />}

                          {turn.noAiKey && (
                            <div className="gchat-nokey">
                              <span>{turn.answer}</span>
                              <Button
                                size="small"
                                type="primary"
                                icon={<SettingOutlined />}
                                onClick={() => go?.('#/settings?section=ai')}
                              >
                                去配置 AI
                              </Button>
                            </div>
                          )}

                          {!turn.noAiKey && !turn.localOnly && (turn.answer || turn.streaming) && (
                            <div
                              className="gchat-prose md-body"
                              onClick={(e) => handleMarkdownClick(e, turn)}
                              onMouseOver={(e) => handleMarkdownMouseOver(e, turn)}
                              onMouseOut={handleMarkdownMouseOut}
                            >
                              <Markdown text={turn.answer} citations={isSearch ? [] : cites} />
                              {turn.streaming && <span className="ai-cursor">▍</span>}
                            </div>
                          )}

                          {proposals.length > 0 && (
                            <div className="gchat-ac-wrap">
                              <CopilotActionCard
                                proposals={proposals}
                                proposalState={turn.proposalState}
                                onUpdateState={(st) => updateGlobalChatProposalState(activeSession.id, turn.id, st)}
                                onNavigate={(href) => {
                                  if (chat.mode === 'wide') setGlobalChatMode('dock');
                                  go?.(href);
                                }}
                              />
                            </div>
                          )}

                          {!turn.loading && cites.length > 0 && (
                            <div className="gchat-cites">
                              <div className="gchat-ai-status">{sourceLabel} · 本机资料快照{turn.legacySources ? '，请重试以核对引用' : ''}</div>
                              {!showAllCites ? (
                                <div className="gchat-cite-pills">
                                  {cites.slice(0, isWide ? 4 : 3).map((cit) => (
                                    <Tooltip key={cit.index} title={`${cit.source_label} · ${cit.title}${cit.date ? ` (${cit.date})` : ''}`}>
                                      <button
                                        type="button"
                                        className="gchat-cite-pill"
                                        onClick={() => jumpToCitation(cit)}
                                      >
                                        <span className={`gchat-cite-dot is-${SOURCE_TONE[cit.source] || 'blue'}`} />
                                        <span className="gchat-cite-idx">[{cit.index}]</span>
                                        <span className="gchat-cite-name">{cit.title}</span>
                                      </button>
                                    </Tooltip>
                                  ))}
                                  <button
                                    type="button"
                                    className="gchat-cite-more"
                                    onClick={() => setExpandedCites((p) => ({ ...p, [turn.id]: true }))}
                                  >
                                    {cites.length > (isWide ? 4 : 3)
                                      ? `+${cites.length - (isWide ? 4 : 3)} 查看全部`
                                      : '查看摘要'}
                                    <DownOutlined />
                                  </button>
                                </div>
                              ) : (
                                <div className="gchat-cite-drawer">
                                  <div className="gchat-cite-drawer-head">
                                    <span>{sourceLabel}（{cites.length}）{turn.at ? ' · ' + new Date(turn.at).toLocaleString('zh-CN', { hour12: false }) : ''} · 点击打开原文</span>
                                    <button
                                      type="button"
                                      className="gchat-inline-btn"
                                      onClick={() => setExpandedCites((p) => ({ ...p, [turn.id]: false }))}
                                    >
                                      收起
                                    </button>
                                  </div>
                                  <div className="gchat-cite-rows">
                                    {cites.map((cit) => (
                                      <button
                                        key={cit.index}
                                        type="button"
                                        className="gchat-cite-row"
                                        onClick={() => jumpToCitation(cit)}
                                      >
                                        <div className="gchat-cite-row-top">
                                          <span className="gchat-cite-idx">[{cit.index}]</span>
                                          <span className={`gchat-cite-tag is-${SOURCE_TONE[cit.source] || 'blue'}`}>
                                            {cit.source_label}
                                          </span>
                                          <span className="gchat-cite-row-title">{cit.title}</span>
                                          {cit.date && <span className="gchat-cite-date">{cit.date}</span>}
                                          <ArrowRightOutlined className="gchat-cite-arrow" />
                                        </div>
                                        {cit.snippet && (
                                          <div className="gchat-cite-row-snip">{cit.snippet}</div>
                                        )}
                                      </button>
                                    ))}
                                  </div>
                                </div>
                              )}
                            </div>
                          )}

                          {!turn.loading && !turn.streaming && turn.localOnly && cites.length === 0 && (
                            <div className="gchat-empty-note">当前范围与时间段内未检索到相关本机记录。</div>
                          )}

                          {!turn.loading && !turn.streaming && !turn.noAiKey && (
                            <div className="gchat-ai-acts">
                              {turn.answer && (
                                <>
                                  <button type="button" className="gchat-act-btn" onClick={() => copyText(turn.answer)}>
                                    <CopyOutlined /> 复制
                                  </button>
                                  <button type="button" className="gchat-act-btn" onClick={() => saveTurnAsNote(turn)}>
                                    <FileAddOutlined /> 存笔记
                                  </button>
                                  <button type="button" className="gchat-act-btn" onClick={() => saveTurnAsTodo(turn)}>
                                    <CheckSquareOutlined /> 转待办
                                  </button>
                                  <button type="button" className="gchat-act-btn" onClick={() => saveTurnAsInbox(turn)}>
                                    <InboxOutlined /> 进收件箱
                                  </button>
                                </>
                              )}
                              <button
                                type="button"
                                className="gchat-act-btn"
                                onClick={() => handleSend(turn.question, turn.localOnly)}
                              >
                                <ReloadOutlined /> 重试
                              </button>
                            </div>
                          )}
                        </div>
                      </div>
                    );
                  })}
                </div>
              )}
            </div>
          </div>

          {showJumpBottom && turns.length > 0 && (
            <button
              type="button"
              className={`gchat-jump-btn${isBusy ? ' is-streaming' : ''}`}
              onClick={() => scrollToLatest(true)}
            >
              {isBusy && <span className="gchat-jump-dot" />}
              <ArrowDownOutlined />
              <span>{isBusy ? '正在生成 · 回到底部' : '返回最新消息'}</span>
            </button>
          )}
        </div>

        {/* 正文 [1] 角标悬停摘要浮层 */}
        {hoverCite && (
          <div
            className="gchat-cite-hover-card"
            style={{
              left: Math.min(window.innerWidth - 300, Math.max(12, hoverCite.x - 140)),
              top: Math.max(12, hoverCite.y - 10),
            }}
          >
            <div className="gchat-cite-row-top">
              <span className="gchat-cite-idx">[{hoverCite.cit.index}]</span>
              <span className={`gchat-cite-tag is-${SOURCE_TONE[hoverCite.cit.source] || 'blue'}`}>
                {hoverCite.cit.source_label}
              </span>
              <span className="gchat-cite-row-title">{hoverCite.cit.title}</span>
            </div>
            {hoverCite.cit.snippet && (
              <div className="gchat-hover-snip">{hoverCite.cit.snippet}</div>
            )}
            <div className="gchat-hover-foot">
              <span>{hoverCite.cit.meta}</span>
              <span>点击打开原文 →</span>
            </div>
          </div>
        )}

        <footer className="gchat-composer-wrap">
          {slashItems.length > 0 && (
            <div className="gchat-slash-menu" role="listbox" aria-label="斜杠快捷指令">
              {slashItems.map((it, idx) => (
                <button
                  key={it.id}
                  type="button"
                  className={`gchat-slash-item${idx === slashIndex ? ' is-active' : ''}`}
                  onMouseDown={(e) => { e.preventDefault(); applySlashItem(it); }}
                >
                  <span className="gchat-slash-cmd">{it.cmd}</span>
                  <span className="gchat-slash-desc">{it.desc}</span>
                </button>
              ))}
            </div>
          )}

          <div
            className={`gchat-composer${draggingFile ? ' is-drag' : ''}`}
            onDragOver={(e) => {
              if (Array.from(e.dataTransfer?.types || []).includes('Files')) {
                e.preventDefault();
                e.stopPropagation();
                setDraggingFile(true);
              }
            }}
            onDragLeave={() => setDraggingFile(false)}
            onDrop={(e) => {
              if (e.dataTransfer?.files?.length) {
                e.preventDefault();
                e.stopPropagation();
                setDraggingFile(false);
                handleFiles(e.dataTransfer.files);
              }
            }}
          >
            {(activePage || attachments.length > 0 || extracting) && (
              <div className="gchat-ctx-strip">
                {activePage && (
                  <Tooltip title={chat.attachPage ? '发送时将自动附带当前打开页面的脱敏正文，点击可取消' : '点击开启：发送时附带当前页面正文'}>
                    <button
                      type="button"
                      className={`gchat-ctx-chip${chat.attachPage ? ' is-on' : ''}`}
                      onClick={() => setGlobalChatRetrieval({ attachPage: !chat.attachPage })}
                    >
                      <FileTextOutlined />
                      <span>{chat.attachPage ? `附带${activePage.label}` : `未附带${activePage.label}`}</span>
                    </button>
                  </Tooltip>
                )}
                {attachments.map((att) => (
                  att.kind === 'image' && att.data_url ? (
                    <span key={att.id || att.name} className="gchat-att-chip is-img">
                      <button
                        type="button"
                        className="gchat-att-thumb-btn"
                        title={`点击放大预览：${att.name}${att.ocr_text ? '（已提取 OCR 文字）' : ''}`}
                        onClick={() => setImgPreview(att)}
                      >
                        <img src={att.data_url} alt={att.name} className="gchat-att-thumb" />
                        <span className="gchat-att-name">{att.name}</span>
                      </button>
                      <button
                        type="button"
                        onClick={() => setAttachments((p) => p.filter((x) => (x.id || x.name) !== (att.id || att.name)))}
                        aria-label="移除图片"
                      >
                        <CloseOutlined />
                      </button>
                    </span>
                  ) : (
                    <span key={att.id || att.name} className="gchat-att-chip">
                      <PaperClipOutlined />
                      <span className="gchat-att-name">{att.name}</span>
                      <button
                        type="button"
                        onClick={() => setAttachments((p) => p.filter((x) => (x.id || x.name) !== (att.id || att.name)))}
                        aria-label="移除附件"
                      >
                        <CloseOutlined />
                      </button>
                    </span>
                  )
                ))}
                {extracting && (
                  <span className="gchat-att-chip">
                    <LoadingOutlined spin /> 正在解析附件…
                  </span>
                )}
              </div>
            )}

            <textarea
              ref={inputRef}
              className="gchat-input"
              rows={1}
              value={input}
              onChange={handleTextareaChange}
              onPaste={handlePaste}
              onKeyDown={(e) => {
                if (slashItems.length > 0) {
                  if (e.key === 'ArrowDown') {
                    e.preventDefault();
                    setSlashIndex((i) => (i + 1) % slashItems.length);
                    return;
                  }
                  if (e.key === 'ArrowUp') {
                    e.preventDefault();
                    setSlashIndex((i) => (i - 1 + slashItems.length) % slashItems.length);
                    return;
                  }
                  if (e.key === 'Enter' || e.key === 'Tab') {
                    e.preventDefault();
                    applySlashItem(slashItems[slashIndex] || slashItems[0]);
                    return;
                  }
                  if (e.key === 'Escape') {
                    e.preventDefault();
                    setInput('');
                    return;
                  }
                }
                if (e.key === 'Enter' && !e.shiftKey && !e.nativeEvent?.isComposing) {
                  e.preventDefault();
                  if (!isBusy && !extracting) handleSend(input, false);
                }
              }}
              placeholder={chat.useHistory
                ? '提问、输入 / 指令，或 Ctrl+V 粘贴截图 / 拖入文件分析…'
                : '输入问题、Ctrl+V 粘贴截图或拖入文件…（Enter 发送，Shift+Enter 换行）'}
            />

            <input
              ref={fileInputRef}
              type="file"
              hidden
              multiple
              accept={AI_ATTACHMENT_ACCEPT}
              onChange={(e) => {
                handleFiles(e.target.files);
                e.target.value = '';
              }}
            />

            <div className="gchat-composer-bar">
              <div className="gchat-composer-l">
                <Popover
                  trigger="click"
                  placement="topLeft"
                  open={kbOpen}
                  onOpenChange={setKbOpen}
                  content={kbPopoverContent}
                  overlayClassName="gchat-popover"
                >
                  <button
                    type="button"
                    className={`gchat-kb-btn${chat.useHistory ? ' is-on' : ''}`}
                    title={kbTooltip}
                  >
                    <DatabaseOutlined />
                    <span className="gchat-kb-btn-label">{kbLabel}</span>
                  </button>
                </Popover>
                <AiModelControl scene="notes" size="small" />
              </div>

              <div className="gchat-composer-r">
                <Tooltip title="附加图片或文档（支持 Ctrl+V 粘贴截图、拖入图片 / PDF / Word / Excel / 代码）">
                  <button
                    type="button"
                    className="gchat-ico-btn"
                    onClick={() => fileInputRef.current?.click()}
                    aria-label="附加图片或文档"
                  >
                    <PaperClipOutlined />
                  </button>
                </Tooltip>
                {chat.useHistory && !isBusy && (
                  <Tooltip title="不调用 AI，仅检索本机原文">
                    <button
                      type="button"
                      className="gchat-ico-btn"
                      disabled={!input.trim()}
                      onClick={() => handleSend(input, true)}
                      aria-label="仅本地检索"
                    >
                      <SearchOutlined />
                    </button>
                  </Tooltip>
                )}
                {isBusy ? (
                  <Tooltip title="停止生成">
                    <button
                      type="button"
                      className="gchat-send-btn is-stop"
                      onClick={stopGlobalChatStream}
                      aria-label="停止生成"
                    >
                      <BorderOutlined />
                    </button>
                  </Tooltip>
                ) : (
                  <Tooltip title="发送（Enter）">
                    <button
                      type="button"
                      className="gchat-send-btn"
                      disabled={extracting || (!input.trim() && !attachments.length)}
                      onClick={() => handleSend(input, false)}
                      aria-label="发送"
                    >
                      <ArrowUpOutlined />
                    </button>
                  </Tooltip>
                )}
              </div>
            </div>
          </div>
        </footer>
      </div>
      <Modal
        open={!!imgPreview}
        onCancel={() => setImgPreview(null)}
        footer={null}
        title={imgPreview ? `${imgPreview.name}${imgPreview.width ? ` (${imgPreview.width}×${imgPreview.height})` : ''}` : ''}
        width={760}
        centered
      >
        {imgPreview && (
          <div className="gchat-img-modal">
            <img src={imgPreview.data_url} alt={imgPreview.name} />
            {imgPreview.ocr_text && (
              <details className="gchat-img-ocr">
                <summary>本机 OCR 识别参考（{imgPreview.ocr_text.length} 字）</summary>
                <pre>{imgPreview.ocr_text}</pre>
              </details>
            )}
          </div>
        )}
      </Modal>
    </aside>
  );
}
