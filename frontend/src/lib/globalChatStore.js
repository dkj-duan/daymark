/**
 * 全局 AI 对话持久化状态存储（跨页面不中断 + 多会话历史 + 流式后台轮询）。
 * 切换页面或点击原文引用跳转时，会话与流式生成均保持运行。
 */
import { useSyncExternalStore } from 'react';
import { api } from './api.js';
import { attachmentToPayload } from './aiAttachments.js';

const STORAGE_KEY = 'daymark_global_chat_v1';
const MIGRATED_KEY = 'daymark_global_chat_sqlite_v1';
const WIDTH_KEY = 'daymark_global_chat_width';
const KB_KEY = 'daymark_global_chat_kb_v1';
const MAX_SESSIONS = 80;
export const CORE_SCOPES = ['notes', 'devlog', 'report', 'inbox', 'todo', 'git'];
export const EXTRA_SCOPES = ['github_favs', 'ssh_ops', 'clipboard', 'monitors', 'memory', 'local_files'];
export const ALL_SCOPES = [...CORE_SCOPES, ...EXTRA_SCOPES];

function makeId(prefix = 's') {
  return `${prefix}-${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 7)}`;
}

function createEmptySession() {
  const now = Date.now();
  return {
    id: makeId('chat'),
    title: '新对话',
    pinned: false,
    createdAt: now,
    updatedAt: now,
    turns: [],
  };
}

function sortSessions(list) {
  return [...list].sort((a, b) => {
    if (!!a.pinned !== !!b.pinned) return a.pinned ? -1 : 1;
    return (b.updatedAt || 0) - (a.updatedAt || 0);
  });
}

function loadSavedSessions() {
  try {
    const raw = localStorage.getItem(STORAGE_KEY);
    if (!raw) return [createEmptySession()];
    const parsed = JSON.parse(raw);
    if (!Array.isArray(parsed) || !parsed.length) return [createEmptySession()];
    return sortSessions(parsed.slice(0, MAX_SESSIONS).map((s) => ({
      id: String(s.id || makeId('chat')),
      title: String(s.title || '新对话'),
      pinned: !!s.pinned,
      createdAt: Number(s.createdAt) || Date.now(),
      updatedAt: Number(s.updatedAt) || Date.now(),
      turns: Array.isArray(s.turns) ? s.turns.map((t) => ({
        ...t,
        loading: false,
        streaming: false,
        // 旧会话保存的是全量候选，无法追溯哪些片段确实进了当时的上下文。
        legacySources: !!t.legacySources || (!t.sourceChecked && !t.localOnly && !t.noAiKey && !!t.citations?.length),
      })) : [],
    })));
  } catch {
    return [createEmptySession()];
  }
}

function loadSavedWidth() {
  try {
    const w = Number(localStorage.getItem(WIDTH_KEY));
    if (Number.isFinite(w) && w >= 360 && w <= 720) return w;
  } catch {
    /* ignore */
  }
  return 440;
}

function loadSavedKb() {
  try {
    const raw = localStorage.getItem(KB_KEY);
    if (!raw) return { useHistory: true, attachPage: true, enableTools: true, scopes: [...CORE_SCOPES], days: 0, projectId: 0 };
    const p = JSON.parse(raw);
    const valid = Array.isArray(p.scopes) ? p.scopes.filter((s) => ALL_SCOPES.includes(s)) : [];
    return {
      useHistory: p.useHistory !== false,
      attachPage: p.attachPage !== false,
      enableTools: p.enableTools !== false,
      scopes: valid.length ? valid : [...CORE_SCOPES],
      days: Number(p.days) || 0,
      projectId: Number(p.projectId) || 0,
    };
  } catch {
    return { useHistory: true, attachPage: true, enableTools: true, scopes: [...CORE_SCOPES], days: 0, projectId: 0 };
  }
}

const initialSessions = loadSavedSessions();
const initialKb = loadSavedKb();

let state = {
  open: false,
  mode: 'dock', // 'dock' | 'wide'
  width: loadSavedWidth(),
  sessions: initialSessions,
  activeId: initialSessions[0].id,
  useHistory: initialKb.useHistory,
  attachPage: initialKb.attachPage,
  enableTools: initialKb.enableTools,
  scopes: initialKb.scopes,
  days: initialKb.days,
  projectId: initialKb.projectId,
  busyJobId: null,
  busySessionId: null,
  hydrated: false,
  pendingAttachment: null, // { id, attachment, prompt } 来自截图/钉图一键问 AI
};

const listeners = new Set();
let pollTimer = null;
let hydratePromise = null;

function syncSessionToDb(session) {
  if (!session || !session.id) return;
  if (!(session.turns && session.turns.length)) return;
  api('POST', '/api/ai/global-chat/sessions/save', { session }).catch(() => {
    /* 网络或重启瞬间失败时下次交互会再次同步 */
  });
}

export async function hydrateGlobalChatFromDb() {
  if (state.hydrated) return state.sessions;
  if (hydratePromise) return hydratePromise;
  hydratePromise = (async () => {
    try {
      let migrated = false;
      try { migrated = localStorage.getItem(MIGRATED_KEY) === '1'; } catch { /* ignore */ }
      let dbSessions = [];
      if (!migrated) {
        const legacy = loadSavedSessions().filter((s) => (s.turns || []).length > 0);
        if (legacy.length) {
          const imp = await api('POST', '/api/ai/global-chat/sessions/import', { sessions: legacy });
          dbSessions = Array.isArray(imp?.sessions) ? imp.sessions : [];
        } else {
          const res = await api('GET', '/api/ai/global-chat/sessions');
          dbSessions = Array.isArray(res?.sessions) ? res.sessions : [];
        }
        try { localStorage.setItem(MIGRATED_KEY, '1'); } catch { /* ignore */ }
      } else {
        const res = await api('GET', '/api/ai/global-chat/sessions');
        dbSessions = Array.isArray(res?.sessions) ? res.sessions : [];
      }

      // 合并：若用户刚在拉取期间新建/正在流式对话，保留内存里进行中的会话
      const busySid = state.busySessionId;
      const inMemoryActive = state.sessions.find((s) => s.id === state.activeId);
      const mergedMap = new Map();
      for (const s of dbSessions) {
        mergedMap.set(s.id, s);
      }
      if (busySid) {
        const live = state.sessions.find((s) => s.id === busySid);
        if (live) mergedMap.set(live.id, live);
      }
      if (inMemoryActive && !(inMemoryActive.turns || []).length && !mergedMap.size) {
        mergedMap.set(inMemoryActive.id, inMemoryActive);
      }
      let merged = sortSessions(Array.from(mergedMap.values()));
      if (!merged.length) merged = [createEmptySession()];
      const nextActive = merged.some((s) => s.id === state.activeId) ? state.activeId : merged[0].id;
      emit({ sessions: merged, activeId: nextActive, hydrated: true }, true);
      return merged;
    } catch {
      emit({ hydrated: true }, false);
      return state.sessions;
    } finally {
      hydratePromise = null;
    }
  })();
  return hydratePromise;
}

function persistSessions(sessions) {
  try {
    const compact = sessions.slice(0, MAX_SESSIONS).map((s) => ({
      id: s.id,
      title: s.title,
      pinned: !!s.pinned,
      createdAt: s.createdAt,
      updatedAt: s.updatedAt,
      turns: (s.turns || []).slice(-30).map((t) => ({
        id: t.id,
        question: t.question,
        localOnly: !!t.localOnly,
        useHistory: t.useHistory !== false,
        pageDocLabel: t.pageDocLabel || '',
        attachmentNames: t.attachmentNames || [],
        answer: t.answer || '',
        reasoning: t.reasoning || '',
        citations: t.citations || [],
        sourceChecked: !!t.sourceChecked,
        legacySources: !!t.legacySources,
        events: t.events || [],
        proposals: t.proposals || [],
        proposalState: t.proposalState || null,
        totalScanned: t.totalScanned || 0,
        totalMatched: t.totalMatched || 0,
        noAiKey: !!t.noAiKey,
        error: t.error || '',
        model: t.model || '',
        at: t.at || Date.now(),
      })),
    }));
    localStorage.setItem(STORAGE_KEY, JSON.stringify(compact));
  } catch {
    /* ignore quota errors */
  }
}

function emit(next, save = false) {
  state = { ...state, ...next };
  if (save) persistSessions(state.sessions);
  listeners.forEach((fn) => fn());
}

function stopPoll() {
  if (pollTimer) {
    window.clearInterval(pollTimer);
    pollTimer = null;
  }
}

function updateTurn(sessionId, turnId, updater, save = false) {
  let touched = null;
  const nextSessions = state.sessions.map((s) => {
    if (s.id !== sessionId) return s;
    touched = {
      ...s,
      updatedAt: Date.now(),
      turns: s.turns.map((t) => (t.id === turnId ? updater(t) : t)),
    };
    return touched;
  });
  emit({ sessions: nextSessions }, save);
  if (save && touched) syncSessionToDb(touched);
}

export function subscribeGlobalChat(fn) {
  listeners.add(fn);
  return () => listeners.delete(fn);
}

export function getGlobalChatState() {
  return state;
}

export function useGlobalChat() {
  return useSyncExternalStore(subscribeGlobalChat, getGlobalChatState, getGlobalChatState);
}

export function openGlobalChat({ question = '', mode = null, sessionId = '', attachment = null, prompt = '' } = {}) {
  const patch = {
    open: true,
    ...(mode ? { mode } : null),
  };
  if (sessionId && state.sessions.some((s) => s.id === sessionId)) {
    patch.activeId = sessionId;
  }
  if (attachment) {
    patch.pendingAttachment = {
      id: makeId('att'),
      attachment,
      prompt: String(prompt || '').trim(),
    };
  }
  emit(patch);
  if (!state.hydrated) {
    hydrateGlobalChatFromDb().then((list) => {
      if (sessionId && list.some((s) => s.id === sessionId)) {
        emit({ activeId: sessionId });
      }
    });
  }
  const q = String(question || '').trim();
  if (q) {
    sendGlobalChatMessage(q, { localOnly: false });
  }
}

export function consumePendingGlobalAttachment() {
  const item = state.pendingAttachment;
  if (item) emit({ pendingAttachment: null });
  return item;
}

export function closeGlobalChat() {
  emit({ open: false });
}

export function toggleGlobalChat() {
  emit({ open: !state.open });
}

export function setGlobalChatMode(mode) {
  emit({ mode: mode === 'wide' ? 'wide' : 'dock' });
}

export function setGlobalChatWidth(width) {
  const w = Math.max(360, Math.min(720, Math.round(Number(width) || 440)));
  try { localStorage.setItem(WIDTH_KEY, String(w)); } catch { /* ignore */ }
  emit({ width: w });
}

export function setGlobalChatRetrieval({ useHistory, attachPage, enableTools, scopes, days, projectId }) {
  const patch = {};
  if (useHistory !== undefined) patch.useHistory = !!useHistory;
  if (attachPage !== undefined) patch.attachPage = !!attachPage;
  if (enableTools !== undefined) patch.enableTools = !!enableTools;
  if (Array.isArray(scopes) && scopes.length > 0) patch.scopes = scopes;
  if (days !== undefined) patch.days = Number(days) || 0;
  if (projectId !== undefined) patch.projectId = Number(projectId) || 0;
  emit(patch);
  try {
    localStorage.setItem(KB_KEY, JSON.stringify({
      useHistory: state.useHistory,
      attachPage: state.attachPage,
      enableTools: state.enableTools,
      scopes: state.scopes,
      days: state.days,
      projectId: state.projectId,
    }));
  } catch {
    /* ignore */
  }
}

export function updateGlobalChatProposalState(sessionId, turnId, proposalState) {
  updateTurn(sessionId, turnId, (t) => ({ ...t, proposalState }), true);
}

export function togglePinGlobalChatSession(id) {
  let touched = null;
  const next = sortSessions(state.sessions.map((s) => {
    if (s.id !== id) return s;
    touched = { ...s, pinned: !s.pinned };
    return touched;
  }));
  emit({ sessions: next }, true);
  if (touched) syncSessionToDb(touched);
}

export function exportGlobalChatMarkdown(session) {
  if (!session) return '';
  const lines = [`# ${session.title || 'AI 对话记录'}`, ''];
  for (const t of session.turns || []) {
    lines.push(`## 问：${t.question}`, '');
    if (t.answer) lines.push(t.answer, '');
    if (t.citations?.length) {
      lines.push(t.localOnly || t.noAiKey || t.legacySources ? '**本地检索结果**' : '**本轮引用**');
      for (const c of t.citations) {
        lines.push(`- [${c.index}] ${c.source_label} · ${c.title}${c.date ? ` (${c.date})` : ''}`);
      }
      lines.push('');
    }
    lines.push('---', '');
  }
  return lines.join('\n').trim() + '\n';
}

export function newGlobalChatSession() {
  const existingEmpty = state.sessions.find((s) => !s.turns.length);
  if (existingEmpty) {
    emit({ activeId: existingEmpty.id });
    return existingEmpty.id;
  }
  const fresh = createEmptySession();
  const next = [fresh, ...state.sessions].slice(0, MAX_SESSIONS);
  emit({ sessions: next, activeId: fresh.id }, true);
  return fresh.id;
}

export function selectGlobalChatSession(id) {
  if (state.sessions.some((s) => s.id === id)) {
    emit({ activeId: id });
  }
}

export function deleteGlobalChatSession(id) {
  if (state.busySessionId === id) {
    stopGlobalChatStream();
  }
  let next = state.sessions.filter((s) => s.id !== id);
  if (!next.length) next = [createEmptySession()];
  const activeId = state.activeId === id ? next[0].id : state.activeId;
  emit({ sessions: next, activeId }, true);
  api('DELETE', `/api/ai/global-chat/sessions/${encodeURIComponent(id)}`).catch(() => { /* ignore */ });
}

export async function stopGlobalChatStream() {
  const jid = state.busyJobId;
  const sid = state.busySessionId;
  stopPoll();
  if (!jid) return;
  const nextSessions = state.sessions.map((s) => (
    s.id !== sid ? s : {
      ...s,
      turns: s.turns.map((t) => (t.jobId === jid ? { ...t, streaming: false, stopped: true } : t)),
    }
  ));
  emit({ sessions: nextSessions, busyJobId: null, busySessionId: null }, true);
  try {
    await api('POST', '/api/ai/chat/stop', { job_id: jid });
  } catch {
    /* ignore */
  }
}

export async function sendGlobalChatMessage(
  rawText,
  { localOnly = false, pageContext = '', activePage = null, attachments = [] } = {},
) {
  const q = String(rawText || '').trim();
  if (!q) return;
  if (state.busyJobId) {
    await stopGlobalChatStream();
  }

  let session = state.sessions.find((s) => s.id === state.activeId);
  if (!session) {
    session = createEmptySession();
    emit({ sessions: [session, ...state.sessions], activeId: session.id });
  }
  const sessionId = session.id;
  const turnId = makeId('turn');
  const useHistory = localOnly ? true : state.useHistory;
  const cleanAtts = (attachments || []).filter((a) => a && (a.text || a.data_url)).slice(0, 4);
  const imagePreviews = cleanAtts
    .filter((a) => a.data_url)
    .map((a) => ({ name: a.name, data_url: a.data_url, ocr_text: a.ocr_text || '', width: a.width || 0, height: a.height || 0 }));

  const historyPayload = [];
  for (const t of session.turns.slice(-6)) {
    if (t.question) historyPayload.push({ role: 'user', content: t.question });
    if (t.answer) historyPayload.push({ role: 'assistant', content: t.answer });
  }

  const newTurn = {
    id: turnId,
    question: q,
    localOnly,
    useHistory,
    pageDocLabel: '',
    attachmentNames: cleanAtts.map((a) => a.name),
    attachmentPreviews: imagePreviews,
    loading: true,
    streaming: !localOnly,
    answer: '',
    reasoning: '',
    citations: [],
    events: [],
    activity: '',
    proposals: [],
    proposalState: null,
    totalScanned: 0,
    totalMatched: 0,
    noAiKey: false,
    error: '',
    model: '',
    jobId: null,
    at: Date.now(),
  };

  let savedSess = null;
  const nextSessions = sortSessions(state.sessions.map((s) => {
    if (s.id !== sessionId) return s;
    const nextTitle = s.turns.length === 0 ? q.slice(0, 26) : s.title;
    savedSess = {
      ...s,
      title: nextTitle,
      updatedAt: Date.now(),
      turns: [...s.turns, newTurn],
    };
    return savedSess;
  }));
  emit({ sessions: nextSessions }, true);
  if (savedSess) syncSessionToDb(savedSess);

  try {
    if (localOnly) {
      const res = await api('POST', '/api/ai/history-qa/retrieve', {
        question: q,
        scopes: state.scopes,
        days: state.days,
        project_id: state.projectId || 0,
        limit: 10,
      });
      updateTurn(sessionId, turnId, (t) => ({
        ...t,
        loading: false,
        streaming: false,
        citations: res.citations || [],
        totalScanned: res.total_scanned || 0,
        totalMatched: res.total_matched || 0,
      }), true);
      return;
    }

    const res = await api('POST', '/api/ai/history-qa/ask', {
      question: q,
      scopes: state.scopes,
      days: state.days,
      project_id: state.projectId || 0,
      limit: 8,
      use_history: useHistory,
      enable_tools: state.enableTools !== false,
      attach_page: !!state.attachPage && !!activePage,
      active_page: activePage || undefined,
      attachments: cleanAtts.map(attachmentToPayload).filter(Boolean),
      page_context: pageContext,
      history: historyPayload,
    });

    if (res.no_ai_key || !res.job_id) {
      updateTurn(sessionId, turnId, (t) => ({
        ...t,
        loading: false,
        streaming: false,
        noAiKey: !!res.no_ai_key,
        answer: res.message || '',
        citations: res.citations || [],
        totalScanned: res.total_scanned || 0,
        totalMatched: res.total_matched || 0,
      }), true);
      return;
    }

    const jid = res.job_id;
    emit({ busyJobId: jid, busySessionId: sessionId });
    updateTurn(sessionId, turnId, (t) => ({
      ...t,
      loading: false,
      streaming: true,
      jobId: jid,
      model: res.model || '',
      pageDocLabel: res.page_doc_label || '',
      citations: [],
      totalScanned: res.total_scanned || 0,
      totalMatched: res.total_matched || 0,
    }), false);

    stopPoll();
    let fetching = false;
    pollTimer = window.setInterval(async () => {
      if (fetching || state.busyJobId !== jid) return;
      fetching = true;
      try {
        const st = await api('GET', `/api/ai/chat/result?job_id=${encodeURIComponent(jid)}`);
        if (state.busyJobId !== jid) return;
        const done = !!st.done;
        const meta = st.meta || {};
        updateTurn(sessionId, turnId, (t) => ({
          ...t,
          answer: st.text ?? t.answer,
          reasoning: st.reasoning || t.reasoning,
          events: Array.isArray(st.events) ? st.events : (t.events || []),
          activity: st.activity?.text || '',
          proposals: Array.isArray(meta.proposals) ? meta.proposals : (t.proposals || []),
          sourceChecked: meta.source_checked === true,
          citations: meta.source_checked === true && Array.isArray(meta.citations) ? meta.citations : [],
          error: st.error || '',
          streaming: !done,
        }), done);
        if (done) {
          stopPoll();
          emit({ busyJobId: null, busySessionId: null });
        }
      } catch (err) {
        if (state.busyJobId !== jid) return;
        stopPoll();
        emit({ busyJobId: null, busySessionId: null });
        updateTurn(sessionId, turnId, (t) => ({
          ...t,
          streaming: false,
          error: `拉取回答中断：${err.message}`,
        }), true);
      } finally {
        fetching = false;
      }
    }, 220);
  } catch (err) {
    updateTurn(sessionId, turnId, (t) => ({
      ...t,
      loading: false,
      streaming: false,
      error: err.message || '请求失败',
    }), true);
  }
}
