import React, { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react';
import { App as AntApp, Button, Dropdown } from 'antd';
import {
  ApartmentOutlined, DeleteOutlined, DownloadOutlined, FileTextOutlined, FolderAddOutlined,
  MenuFoldOutlined, MoreOutlined, PlusOutlined, SnippetsOutlined,
} from '@ant-design/icons';
import dayjs from 'dayjs';
import { DOMParser as PMDOMParser, Slice } from '@tiptap/pm/model';
import { TextSelection } from '@tiptap/pm/state';
import { api } from '../lib/api.js';
import { useFocusScroll } from '../components/TabSearch.jsx';
import { debounce } from '../hooks/index.js';
import { BackToTop, useSkeleton } from '../lib/ui.jsx';
import { usePagePending, usePagePreparing } from '../components/PagePreparation.jsx';
import AiModelControl from '../components/AiModelControl.jsx';
import NoteAiBar from '../components/NoteAiBar.jsx';
import PageHead from '../components/PageHead.jsx';
import NotesRail from '../features/notes/NotesRail.jsx';
import NoteExport from '../features/notes/NoteExport.jsx';
import NoteQuickOpen from '../features/notes/NoteQuickOpen.jsx';
import NoteOutline from '../features/notes/NoteOutline.jsx';
import NoteHistory from '../features/notes/NoteHistory.jsx';
import NoteLinks from '../features/notes/NoteLinks.jsx';
import NoteTemplateModal from '../features/notes/NoteTemplateModal.jsx';
import NoteGraphModal from '../features/notes/NoteGraphModal.jsx';
import NoteToTodo from '../features/notes/NoteToTodo.jsx';
import DraftRecovery from '../features/notes/DraftRecovery.jsx';
import NotesBanners from '../features/notes/NotesBanners.jsx';
import NotesModals from '../features/notes/NotesModals.jsx';
import NoteEditorPane from '../features/notes/NoteEditorPane.jsx';
import {
  AUTOSAVE_MS, LIST_HASH, MAX_NOTE_CACHE, RAIL_DEFAULT, RAIL_MAX, RAIL_MIN,
  isImageFile, prefBool, prefNum, readLastNoteUid, useMediaQuery, writeLastNoteUid,
} from '../features/notes/notePrefs.js';
import { isSameNoteSnapshot } from '../features/notes/saveSnapshot.js';
import { hasNewNoteContent } from '../features/notes/newNote.js';
import { clearDraft, readDraft, writeDraft } from '../features/notes/drafts.js';
import { findInNote } from '../features/notes/findInNote.js';
import { markdownHeadings } from '../lib/markdownOutline.js';

/**
 * 笔记双栏工作台：左侧分组/列表栏 + 右侧 TipTap 编辑器与大纲。
 * 未保存改动由导航守卫 + 本地草稿兜底保护；AI 写入走 TipTap 块级命令。
 */
export default function NotesTab({ openUid = null, focus = null, hl = '', isNew = false, setGuard, onProceed }) {
  const { message, modal } = AntApp.useApp();
  const [items, setItems] = useState(null);
  const [listTotal, setListTotal] = useState(0);
  const [listPage, setListPage] = useState(1);
  const [listLoading, setListLoading] = useState(false);
  const [moreLoading, setMoreLoading] = useState(false);
  const [listHasMore, setListHasMore] = useState(false);
  const [listError, setListError] = useState('');
  const [tags, setTags] = useState([]);
  const [groups, setGroups] = useState([]);
  const [tag, setTag] = useState(null);
  const [folderFilter, setFolderFilter] = useState(null);
  const [ungrouped, setUngrouped] = useState(0);
  const [current, setCurrent] = useState(null);
  const [title, setTitle] = useState('');
  const [body, setBody] = useState('');
  const [noteTags, setNoteTags] = useState('');
  const [trash, setTrash] = useState(null);
  const [trashBusy, setTrashBusy] = useState(false);
  const [historyUid, setHistoryUid] = useState(null);
  const [linksOpen, setLinksOpen] = useState(false);
  const [templatesOpen, setTemplatesOpen] = useState(false);
  const [graphOpen, setGraphOpen] = useState(false);
  const [todoSelection, setTodoSelection] = useState(null);
  const [recovery, setRecovery] = useState(null);
  const [draftError, setDraftError] = useState('');
  const [saveError, setSaveError] = useState('');
  const [group, setGroup] = useState('');
  const [groupModalOpen, setGroupModalOpen] = useState(false);
  const [groupName, setGroupName] = useState('');
  const [groupAssignUid, setGroupAssignUid] = useState(null);
  const [groupBusy, setGroupBusy] = useState(false);
  const [renameGroupTarget, setRenameGroupTarget] = useState(null);
  const [renameGroupBusy, setRenameGroupBusy] = useState(false);
  const [newNoteDraft, setNewNoteDraft] = useState(null);
  const [newNoteBusy, setNewNoteBusy] = useState(false);
  const [inlineGroupOpen, setInlineGroupOpen] = useState(false);
  const [inlineGroupName, setInlineGroupName] = useState('');
  const [inlineGroupBusy, setInlineGroupBusy] = useState(false);
  const [railOpen, setRailOpen] = useState(() => prefBool('vigil_notes_rail_open', true));
  const [railWidth, setRailWidth] = useState(
    () => prefNum('vigil_notes_rail_width', RAIL_DEFAULT, RAIL_MIN, RAIL_MAX));
  const [outlineOpen, setOutlineOpen] = useState(
    () => prefBool('vigil_notes_outline', true));
  const [compactOutline, setCompactOutline] = useState(false);
  const wideOutline = useMediaQuery('(min-width: 1600px)');
  const [dirty, setDirty] = useState(false);
  const [saving, setSaving] = useState(false);
  const [savedAt, setSavedAt] = useState(0);
  const [syncInfo, setSyncInfo] = useState(null);
  const [syncStatusError, setSyncStatusError] = useState('');
  const [remoteChanged, setRemoteChanged] = useState(false);
  const [leaving, setLeaving] = useState(false);
  const [q, setQ] = useState('');
  const [editorUid, setEditorUid] = useState(null);
  const [findRequest, setFindRequest] = useState(null);
  const [aiOpen, setAiOpen] = useState(false);
  const [aiPos, setAiPos] = useState(null);

  const editorRef = useRef(null);
  const cardsRef = useRef(null);
  const editorScrollRef = useRef(null);
  const followRef = useRef(true);
  const autoScrollAtRef = useRef(0);
  const timerRef = useRef(null);
  const targetRef = useRef(null);
  const snapRef = useRef({ title: '', body: '', tags: '', folder: '' });
  const baseRef = useRef(null);
  const savedBasesRef = useRef(new Map());
  const curUidRef = useRef(null);
  const imgInputRef = useRef(null);
  const exportRef = useRef(null);
  const aiOpenRef = useRef(false);
  const noteAiRef = useRef(null);
  const splitRef = useRef(null);
  const railWidthRef = useRef(railWidth);
  const finishRailResize = useRef(null);

  const flushTimer = () => {
    if (timerRef.current) { clearTimeout(timerRef.current); timerRef.current = null; }
  };
  useEffect(() => () => flushTimer(), []);
  useEffect(() => {
    snapRef.current = { title, body, tags: noteTags, folder: group };
  }, [title, body, noteTags, group]);
  useEffect(() => { railWidthRef.current = railWidth; }, [railWidth]);
  useEffect(() => () => finishRailResize.current?.(false), []);
  useEffect(() => {
    try { localStorage.setItem('vigil_notes_rail_open', railOpen ? '1' : '0'); } catch { /* ignore */ }
  }, [railOpen]);
  useEffect(() => {
    try { localStorage.setItem('vigil_notes_outline', outlineOpen ? '1' : '0'); } catch { /* ignore */ }
  }, [outlineOpen]);

  const [focusNow, setFocusNow] = useState(focus);
  useEffect(() => { setFocusNow(focus); }, [focus]);
  useEffect(() => {
    if (!focusNow) return undefined;
    const t = setTimeout(() => setFocusNow(null), 6000);
    return () => clearTimeout(t);
  }, [focusNow]);
  useFocusScroll(focusNow, [items]);

  /* ---------- 列表与搜索 ---------- */
  const listSeqRef = useRef(0);
  const listContextRef = useRef({ q: '', tag: null, folder: null });
  const qRef = useRef('');

  const loadList = useCallback(async (opts = {}) => {
    const t = opts.tag ?? tag;
    const kw = opts.q ?? qRef.current;
    const folder = Object.hasOwn(opts, 'folder') ? opts.folder : folderFilter;
    const page = opts.page || 1;
    const seq = page === 1 ? ++listSeqRef.current : listSeqRef.current;
    if (page === 1) listContextRef.current = { q: kw, tag: t, folder };
    setListLoading(true);
    setMoreLoading(page > 1);
    setListError('');
    try {
      const sp = new URLSearchParams({ page_size: '100', page: String(page) });
      if (t) sp.set('tag', t);
      if (folder !== null && !kw.trim()) sp.set('folder', folder);
      if (kw.trim()) sp.set('q', kw.trim());
      const d = await api('GET', `/api/notes?${sp.toString()}`);
      if (seq !== listSeqRef.current) return [];
      const rows = d.items || [];
      setItems((old) => {
        if (page === 1) return rows;
        const existing = new Set((old || []).map((item) => item.uid));
        return [...(old || []), ...rows.filter((item) => !existing.has(item.uid))];
      });
      setListTotal(d.total || 0);
      setListHasMore(rows.length > 0 && page * 100 < d.total);
      setListPage(page);
      setTags(d.tags || []);
      setGroups(d.groups || []);
      setUngrouped(d.ungrouped || 0);
      return d.items || [];
    } catch (e) {
      if (seq === listSeqRef.current) { setListError(e.message || '加载失败'); message.error(e.message); }
      return [];
    } finally {
      if (seq === listSeqRef.current) setListLoading(false);
    }
  }, [tag, folderFilter, message]);

  const loadListRef = useRef(loadList);
  useEffect(() => { loadListRef.current = loadList; }, [loadList]);

  const prevOpenRef = useRef(openUid);
  useEffect(() => {
    if (prevOpenRef.current && !openUid) loadListRef.current({});
    prevOpenRef.current = openUid;
  }, [openUid]);

  const runListSearch = useRef(debounce((term) => { loadListRef.current({ q: term }); }, 280)).current;
  useEffect(() => () => runListSearch.cancel(), [runListSearch]);
  const onSearch = useCallback((v) => {
    const s = typeof v === 'string' ? v : v.target.value;
    setQ(s);
    qRef.current = s;
    listSeqRef.current += 1;
    setListLoading(true);
    setMoreLoading(false);
    runListSearch(s);
  }, [runListSearch]);

  const onTagFilter = useCallback((value) => {
    if (value === tag) return;
    listSeqRef.current += 1;
    setListLoading(true);
    setMoreLoading(false);
    setTag(value);
  }, [tag]);

  const loadSyncInfo = useCallback(async () => {
    try {
      setSyncInfo(await api('GET', '/api/sync/status'));
      setSyncStatusError('');
    } catch (e) {
      setSyncStatusError(e.message || '未知错误');
    }
  }, []);

  useEffect(() => { loadList(); }, [loadList]);
  useEffect(() => { loadSyncInfo(); }, [loadSyncInfo]);

  /* ---------- 详情缓存 / 悬停预取 ---------- */
  const dirtyRef = useRef(false);
  useEffect(() => { dirtyRef.current = dirty; }, [dirty]);

  const openSeqRef = useRef(0);
  const autoOpenTriedRef = useRef('');
  const failedAutoUidsRef = useRef(new Set());
  const noteCacheRef = useRef(new Map());
  const savingPromisesRef = useRef(new Map());

  useEffect(() => {
    const onSyncDone = async () => {
      loadListRef.current({});
      loadSyncInfo();
      noteCacheRef.current.clear();
      const uid = curUidRef.current;
      if (!uid) return;
      try {
        const { note } = await api('GET', `/api/notes/${uid}`);
        const base = savedBasesRef.current.get(uid);
        if (curUidRef.current === uid && base) {
          setRemoteChanged(['rev', 'rev_at', 'device_id'].some((key) => base[key] !== note[key]));
        }
      } catch (e) {
        setSyncStatusError(`无法检查当前笔记：${e.message}`);
      }
    };
    window.addEventListener('vigil-sync-done', onSyncDone);
    return () => window.removeEventListener('vigil-sync-done', onSyncDone);
  }, [loadSyncInfo]);

  const notePromise = useCallback((uid) => {
    let p = noteCacheRef.current.get(uid);
    if (p) return p;
    while (noteCacheRef.current.size >= MAX_NOTE_CACHE) {
      const oldest = noteCacheRef.current.keys().next().value;
      noteCacheRef.current.delete(oldest);
    }
    p = api('GET', `/api/notes/${uid}`).then((d) => d.note);
    p.catch(() => noteCacheRef.current.delete(uid));
    noteCacheRef.current.set(uid, p);
    return p;
  }, []);

  const hoverTimersRef = useRef(new Map());
  const hoverPrefetch = useCallback((uid) => {
    if (!uid || noteCacheRef.current.has(uid) || hoverTimersRef.current.has(uid)) return;
    hoverTimersRef.current.set(uid, setTimeout(() => {
      hoverTimersRef.current.delete(uid);
      notePromise(uid);
    }, 160));
  }, [notePromise]);
  const cancelHover = useCallback((uid) => {
    const t = hoverTimersRef.current.get(uid);
    if (t) { clearTimeout(t); hoverTimersRef.current.delete(uid); }
  }, []);
  useEffect(() => () => {
    hoverTimersRef.current.forEach((t) => clearTimeout(t));
    hoverTimersRef.current.clear();
  }, []);

  /* ---------- 打开笔记（路由驱动）与未保存卸载拦截 ---------- */
  const onProceedRef = useRef(onProceed);
  useEffect(() => { onProceedRef.current = onProceed; }, [onProceed]);

  useEffect(() => {
    if (!openUid) return undefined;
    let cancelled = false;
    openSeqRef.current += 1;
    const seq = openSeqRef.current;
    (async () => {
      const inflight = savingPromisesRef.current.get(openUid);
      if (inflight) { try { await inflight; } catch { /* ignore */ } }
      const note = await notePromise(openUid);
      if (cancelled || seq !== openSeqRef.current) return;
      setCurrent(note);
      curUidRef.current = note.uid;
      baseRef.current = { rev: note.rev, rev_at: note.rev_at, device_id: note.device_id };
      savedBasesRef.current.set(note.uid, baseRef.current);
      const serverSnapshot = {
        title: note.title || '', body: note.body || '',
        tags: note.tags || '', folder: note.folder || '',
      };
      snapRef.current = serverSnapshot;
      dirtyRef.current = false;
      setTitle(note.title || '');
      setBody(note.body || '');
      setNoteTags(note.tags || '');
      setGroup(note.folder || '');
      setDirty(false);
      setSavedAt(0);
      setSaveError('');
      setRemoteChanged(false);
      try {
        const draft = readDraft(localStorage, note.uid);
        if (draft && isSameNoteSnapshot(draft.snapshot, serverSnapshot)) {
          clearDraft(localStorage, note.uid);
          setRecovery(null);
        } else {
          setRecovery(draft ? { draft, note } : null);
        }
      } catch (e) {
        setDraftError(`本地草稿读取失败：${e.message}`);
      }
      writeLastNoteUid(note.uid);
      api('POST', `/api/notes/${note.uid}/visit`, {}).catch((e) => {
        if (!cancelled) message.warning(`无法记录最近访问：${e.message}`);
      });
      autoOpenTriedRef.current = '';
    })().catch((e) => {
      if (cancelled || seq !== openSeqRef.current) return;
      const wasAuto = autoOpenTriedRef.current === openUid;
      if (wasAuto) {
        failedAutoUidsRef.current.add(openUid);
        autoOpenTriedRef.current = '';
      }
      if (readLastNoteUid() === openUid) writeLastNoteUid('');
      if (!wasAuto) message.error(e.message);
      onProceedRef.current?.(LIST_HASH);
    });
    return () => { cancelled = true; };
  }, [openUid, notePromise, message]);

  useEffect(() => {
    if (openUid || isNew) return;
    if (q.trim() || tag) return;
    const remembered = readLastNoteUid();
    if (remembered && !failedAutoUidsRef.current.has(remembered)) {
      if (autoOpenTriedRef.current === remembered) return;
      autoOpenTriedRef.current = remembered;
      onProceedRef.current?.(`#/notes/${remembered}`);
      return;
    }
    if (!items?.length) return;
    const first = items.find((n) => n?.uid && !failedAutoUidsRef.current.has(n.uid));
    if (!first?.uid || first.uid === autoOpenTriedRef.current) return;
    autoOpenTriedRef.current = first.uid;
    onProceedRef.current?.(`#/notes/${first.uid}`);
  }, [items, openUid, isNew, q, tag]);

  useEffect(() => {
    if (!openUid) return undefined;
    const beforeUnload = (event) => {
      if (!dirtyRef.current && !timerRef.current && !savingPromisesRef.current.size) return;
      event.preventDefault();
      event.returnValue = '';
    };
    window.addEventListener('beforeunload', beforeUnload);
    return () => { window.removeEventListener('beforeunload', beforeUnload); flushTimer(); };
  }, [openUid]);

  /* ---------- 自动保存 ---------- */
  const savingCountRef = useRef(0);

  const flush = useCallback(async (uid, snapshot) => {
    if (!uid) return false;
    flushTimer();
    savingCountRef.current += 1;
    setSaving(true);
    const prev = savingPromisesRef.current.get(uid) || Promise.resolve();
    const run = prev.then(async () => {
      try {
        const base = savedBasesRef.current.get(uid);
        const r = await api('PUT', `/api/notes/${uid}`, {
          ...snapshot,
          ...(base ? {
            expected_rev: base.rev,
            expected_rev_at: base.rev_at,
            expected_device_id: base.device_id,
          } : {}),
        });
        savedBasesRef.current.set(uid, {
          rev: r.note.rev, rev_at: r.note.rev_at, device_id: r.note.device_id,
        });
        if (curUidRef.current === uid) setRemoteChanged(false);
        setSaveError('');
        noteCacheRef.current?.delete(uid);
        setCurrent((old) => (old && old.uid === uid ? { ...old, ...r.note } : old));
        setItems((old) => (old ? old.map((n) => (n.uid === uid ? { ...n, ...r.note } : n)) : old));
        const stillSame = isSameNoteSnapshot(snapRef.current, snapshot);
        if (curUidRef.current === uid) {
          baseRef.current = { rev: r.note.rev, rev_at: r.note.rev_at, device_id: r.note.device_id };
          try {
            if (stillSame) clearDraft(localStorage, uid, snapshot);
            else writeDraft(localStorage, uid, snapRef.current, baseRef.current);
            setDraftError('');
          } catch (e) {
            setDraftError(`本地草稿保存失败：${e.message}`);
          }
        }
        if (curUidRef.current === uid && stillSame) {
          dirtyRef.current = false;
          setDirty(false);
          setSavedAt(Date.now());
        }
        return curUidRef.current === uid && stillSame;
      } catch (e) {
        setSaveError(e.message || '未知错误');
        message.error(`保存失败：${e.message}`);
        return false;
      }
    });
    savingPromisesRef.current.set(uid, run);
    let ok = false;
    try { ok = await run; } finally {
      if (savingPromisesRef.current.get(uid) === run) savingPromisesRef.current.delete(uid);
      savingCountRef.current -= 1;
      setSaving(savingCountRef.current > 0);
    }
    return ok;
  }, [message]);

  const saveNow = useCallback(() => flush(curUidRef.current, snapRef.current), [flush]);

  const scheduleSave = useCallback(() => {
    flushTimer();
    timerRef.current = setTimeout(() => {
      timerRef.current = null;
      flush(curUidRef.current, snapRef.current);
    }, AUTOSAVE_MS);
  }, [flush]);

  const markEdit = useCallback((change) => {
    snapRef.current = { ...snapRef.current, ...change };
    dirtyRef.current = true;
    setDirty(true);
    try {
      if (curUidRef.current) writeDraft(localStorage, curUidRef.current, snapRef.current, baseRef.current);
      setDraftError('');
    } catch (e) {
      setDraftError(`本地草稿保存失败：${e.message}`);
    }
    scheduleSave();
  }, [scheduleSave]);

  /* ---------- 导航守卫 ---------- */
  const openNote = useCallback((uid) => {
    if (!uid) return;
    if (qRef.current.trim()) setFindRequest({ uid, query: qRef.current.trim() });
    if (uid === openUid) {
      writeLastNoteUid(uid);
      return;
    }
    if (dirty || timerRef.current) {
      targetRef.current = `#/notes/${uid}`;
      setLeaving(true);
      return;
    }
    writeLastNoteUid(uid);
    onProceedRef.current?.(`#/notes/${uid}`);
  }, [dirty, openUid]);

  const bypassRef = useRef(false);
  useEffect(() => {
    setGuard?.((target) => {
      if (bypassRef.current) return true;
      if (!dirty && !timerRef.current) return true;
      if (!openUid) return true;
      targetRef.current = target;
      setLeaving(true);
      return false;
    });
    return () => setGuard?.(null);
  }, [dirty, openUid, setGuard]);

  const leave = async (save) => {
    const target = targetRef.current;
    targetRef.current = null;
    setLeaving(false);
    if (!target) return;
    bypassRef.current = true;
    try {
      if (save) {
        const ok = await saveNow();
        if (!ok) return;
      } else {
        flushTimer();
        try { clearDraft(localStorage, curUidRef.current); }
        catch (e) { message.error(`无法清除本地草稿：${e.message}`); return; }
        dirtyRef.current = false;
        setDirty(false);
      }
      onProceed?.(target);
    } finally {
      bypassRef.current = false;
    }
  };

  useEffect(() => { aiOpenRef.current = aiOpen; }, [aiOpen]);
  useEffect(() => {
    if (!openUid) return undefined;
    const onKey = (e) => {
      if (e.key === 'Escape' && aiOpenRef.current) setAiOpen(false);
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [openUid]);
  useEffect(() => { setAiOpen(false); }, [openUid]);

  /* ---------- 标签与分组管理 ---------- */
  const onTagsChange = useCallback((arr) => {
    const s = (arr || []).map((t) => String(t).trim()).filter(Boolean).join(',');
    setNoteTags(s);
    markEdit({ tags: s });
  }, [markEdit]);

  const onGroupChange = useCallback((value) => {
    const next = value || '';
    if (next === group) return;
    setGroup(next);
    markEdit({ folder: next });
    setCurrent((old) => (old ? { ...old, folder: next } : old));
    setItems((old) => (old ? old.flatMap((n) => {
      if (n.uid !== curUidRef.current) return [n];
      return folderFilter !== null && !qRef.current.trim() && next !== folderFilter
        ? [] : [{ ...n, folder: next }];
    }) : old));
  }, [group, markEdit, folderFilter]);

  const openGroupModal = useCallback((assignUid = null) => {
    setGroupAssignUid(assignUid);
    setGroupName('');
    setGroupModalOpen(true);
  }, []);

  const submitGroup = useCallback(async () => {
    if (groupBusy) return;
    const name = groupName.trim();
    if (!name) { message.warning('请输入分组名称'); return; }
    setGroupBusy(true);
    try {
      const d = await api('POST', '/api/notes/groups', { name });
      setGroups(d.groups || []);
      if (groupAssignUid && groupAssignUid === curUidRef.current && openUid) {
        onGroupChange(name);
      } else if (groupAssignUid) {
        await api('PUT', `/api/notes/${groupAssignUid}`, { folder: name });
        noteCacheRef.current.delete(groupAssignUid);
        await loadList({});
      }
      setGroupModalOpen(false);
      setGroupName('');
      setGroupAssignUid(null);
      message.success(`已创建分组「${name}」`);
    } catch (e) {
      message.error(e.message);
    } finally {
      setGroupBusy(false);
    }
  }, [groupBusy, groupName, groupAssignUid, message, onGroupChange, loadList, openUid]);

  const quickCreateGroup = useCallback(async (rawName) => {
    const name = String(rawName || '').trim();
    if (!name) { message.warning('请输入分组名称'); return false; }
    try {
      const d = await api('POST', '/api/notes/groups', { name });
      setGroups(d.groups || []);
      message.success(`已创建分组「${name}」`);
      return true;
    } catch (e) {
      message.error(e.message);
      return false;
    }
  }, [message]);

  const openRenameGroup = useCallback((oldName) => {
    if (!oldName) return;
    setRenameGroupTarget({ oldName, newName: oldName });
  }, []);

  const submitRenameGroup = useCallback(async () => {
    if (!renameGroupTarget || renameGroupBusy) return;
    const { oldName } = renameGroupTarget;
    const newName = (renameGroupTarget.newName || '').trim();
    if (!newName) { message.warning('请输入新的分组名称'); return; }
    if (newName === oldName) { setRenameGroupTarget(null); return; }
    setRenameGroupBusy(true);
    try {
      const d = await api('PUT', '/api/notes/groups', { old_name: oldName, new_name: newName });
      setGroups(d.groups || []);
      if (d.ungrouped != null) setUngrouped(d.ungrouped);
      if (folderFilter === oldName) setFolderFilter(newName);
      noteCacheRef.current.clear();
      setItems((old) => (old ? old.map((n) => (
        (n.folder || '') === oldName ? { ...n, folder: newName } : n)) : old));
      setCurrent((old) => (old && (old.folder || '') === oldName
        ? { ...old, folder: newName } : old));
      if ((group || '') === oldName) {
        setGroup(newName);
        snapRef.current = { ...snapRef.current, folder: newName };
      }
      setRenameGroupTarget(null);
      message.success(`已重命名为「${newName}」`);
    } catch (e) {
      message.error(e.message);
    } finally {
      setRenameGroupBusy(false);
    }
  }, [renameGroupTarget, renameGroupBusy, folderFilter, group, message]);

  const deleteGroup = useCallback((name) => {
    modal.confirm({
      title: `删除分组「${name}」？`,
      content: '组内笔记会移到「未分组」，笔记本身不会删除。',
      okText: '删除分组',
      okButtonProps: { danger: true },
      onOk: async () => {
        try {
          const d = await api('DELETE', '/api/notes/groups', { name });
          setGroups(d.groups || []);
          if (d.ungrouped != null) setUngrouped(d.ungrouped);
          if (folderFilter === name) setFolderFilter(null);
          noteCacheRef.current.clear();
          setItems((old) => (old ? old.map((n) => (
            n.folder === name ? { ...n, folder: '' } : n)) : old));
          setCurrent((old) => (old && (old.folder || '') === name
            ? { ...old, folder: '' } : old));
          if ((group || '') === name) {
            setGroup('');
            snapRef.current = { ...snapRef.current, folder: '' };
          }
          message.success(`已删除分组「${name}」，笔记已移到未分组`);
        } catch (e) {
          message.error(e.message);
        }
      },
    });
  }, [modal, message, group, folderFilter]);

  const togglePinNote = useCallback(async (note) => {
    if (!note?.uid) return;
    const nextPinned = !note.pinned;
    try {
      await api('PUT', `/api/notes/${note.uid}`, { pinned: nextPinned });
      noteCacheRef.current.delete(note.uid);
      if (curUidRef.current === note.uid) {
        setCurrent((old) => (old ? { ...old, pinned: nextPinned } : old));
      }
      await loadList({});
      message.success(nextPinned ? '已置顶' : '已取消置顶');
    } catch (e) {
      message.error(e.message);
    }
  }, [loadList, message]);

  const moveNoteToGroup = useCallback(async (note, targetFolder) => {
    if (!note?.uid) return;
    const next = targetFolder || '';
    if ((note.folder || '') === next) return;
    try {
      if (note.uid === curUidRef.current && openUid) {
        onGroupChange(next);
        message.success(`已移至「${next || '未分组'}」`);
        return;
      }
      await api('PUT', `/api/notes/${note.uid}`, { folder: next });
      noteCacheRef.current.delete(note.uid);
      await loadList({});
      message.success(`已移至「${next || '未分组'}」`);
    } catch (e) {
      message.error(e.message);
    }
  }, [openUid, onGroupChange, loadList, message]);

  const deleteNoteFromRail = useCallback((note) => {
    if (!note?.uid) return;
    modal.confirm({
      title: '删除这篇笔记？',
      content: `「${note.title || '无标题'}」将移入回收站，并同步到其他设备。`,
      okText: '删除',
      okButtonProps: { danger: true },
      onOk: async () => {
        try {
          if (note.uid === curUidRef.current && (dirtyRef.current || timerRef.current)) {
            flushTimer();
            try { clearDraft(localStorage, note.uid); } catch { /* ignore */ }
            dirtyRef.current = false;
            setDirty(false);
          }
          await api('DELETE', `/api/notes/${note.uid}`);
          if (readLastNoteUid() === note.uid) writeLastNoteUid('');
          noteCacheRef.current.delete(note.uid);
          setItems((old) => (old ? old.filter((n) => n.uid !== note.uid) : old));
          if (note.uid === curUidRef.current) {
            setCurrent(null); curUidRef.current = null;
            setTitle(''); setBody(''); setNoteTags(''); setGroup('');
            onProceedRef.current?.(LIST_HASH);
          }
          loadList({});
          loadSyncInfo();
          message.success('已删除');
        } catch (e) {
          message.error(e.message);
        }
      },
    });
  }, [modal, loadList, loadSyncInfo, message]);

  /* ---------- TipTap 编辑器与 AI 块级写入桥 ---------- */
  const bodyRef = useRef('');
  useEffect(() => { bodyRef.current = body; }, [body]);

  const onEditorReady = useCallback((ed, uid) => {
    editorRef.current = ed;
    setEditorUid(uid);
  }, []);

  const rememberedUid = readLastNoteUid();
  const hasRemembered = !!rememberedUid && !failedAutoUidsRef.current.has(rememberedUid);
  const autoPending = !openUid && !isNew && !q.trim() && !tag
    && (hasRemembered
      || (items == null && !listError)
      || items?.some((n) => n?.uid && !failedAutoUidsRef.current.has(n.uid)));
  const loadingNote = !!openUid && (current?.uid !== openUid || editorUid !== openUid);
  // 工作台已显示时，保留当前正文直到目标笔记准备好。只有慢请求才替换为骨架。
  const preparing = usePagePreparing();
  const showEditorSkeleton = useSkeleton(!preparing && (loadingNote || autoPending), {
    delay: 220,
    minShow: 300,
  });
  const editorBusy = loadingNote || autoPending || showEditorSkeleton;
  const editorNoteUid = openUid || autoPending ? current?.uid : null;

  useEffect(() => {
    if (openUid && hl) setFindRequest({ uid: openUid, query: hl });
  }, [openUid, hl]);
  useEffect(() => {
    if (preparing || showEditorSkeleton || !findRequest || findRequest.uid !== openUid || editorUid !== openUid
        || current?.uid !== openUid) return undefined;
    const timer = setTimeout(() => {
      const ed = editorRef.current;
      if (!ed || ed.isDestroyed) return;
      const match = findInNote(ed.state.doc, findRequest.query);
      if (match) ed.chain().focus().setTextSelection(match).scrollIntoView().run();
      else message.info('正文中没有直接匹配，结果可能命中标题或标签');
      setFindRequest(null);
    }, 120);
    return () => clearTimeout(timer);
  }, [findRequest, openUid, editorUid, current?.uid, message, preparing, showEditorSkeleton]);

  const onEditorChange = useCallback((md) => {
    setBody(md);
    markEdit({ body: md });
  }, [markEdit]);

  const anchorNodeRef = useRef(null);
  const anchorSeen = useCallback(() => {
    const box = editorScrollRef.current?.getBoundingClientRect();
    const node = anchorNodeRef.current;
    if (!box || !node || !node.isConnected) return true;
    const r = node.getBoundingClientRect();
    return r.bottom > box.top && r.top < box.bottom;
  }, []);

  const onEditorScroll = useCallback(() => {
    if (Date.now() - autoScrollAtRef.current < 200) return;
    followRef.current = anchorSeen();
  }, [anchorSeen]);

  const revealAnchor = useCallback((node) => {
    const el = editorScrollRef.current;
    if (!node || !node.isConnected) return;
    anchorNodeRef.current = node;
    if (!el || !followRef.current) return;
    const box = el.getBoundingClientRect();
    const r = node.getBoundingClientRect();
    let delta = 0;
    if (r.bottom > box.bottom - 16) delta = r.bottom - box.bottom + 16;
    else if (r.top < box.top) delta = r.top - box.top;
    if (!delta) return;
    el.scrollTop += delta;
    autoScrollAtRef.current = Date.now();
  }, []);

  const getAiSelection = useCallback(() => {
    const ed = editorRef.current;
    if (!ed || ed.isDestroyed) return null;
    const { from, to, empty } = ed.state.selection;
    const text = empty ? '' : ed.state.doc.textBetween(from, to, '\n\n');

    const insertBlock = (md, pos) => {
      if (!ed || ed.isDestroyed) return null;
      let html = '';
      try {
        html = ed.storage.markdown.parser.parse(md);
      } catch { return null; }
      const dom = new window.DOMParser().parseFromString(`<body>${html}</body>`, 'text/html');
      const at = Math.min(Math.max(0, pos), ed.state.doc.content.size);
      const $at = ed.state.doc.resolve(at);
      let insFrom = at;
      let insTo = at;
      if ($at.parent.isTextblock) {
        if ($at.parent.content.size === 0) {
          insFrom = $at.before($at.depth);
          insTo = $at.after($at.depth);
        } else {
          insFrom = insTo = $at.after($at.depth);
        }
      }
      let slice;
      try {
        const parsedDoc = PMDOMParser.fromSchema(ed.state.schema).parse(dom.body);
        slice = new Slice(parsedDoc.content, 0, 0);
      } catch { return null; }
      const tr = ed.state.tr.replace(insFrom, insTo, slice);
      const end = tr.mapping.map(insTo, 1);
      try {
        tr.setSelection(TextSelection.near(tr.doc.resolve(Math.min(tr.doc.content.size, end)), -1));
      } catch { /* ignore */ }
      try {
        ed.view.dispatch(tr);
      } catch { return null; }
      return end;
    };

    let streamPos = null;
    return {
      text,
      empty,
      apply(mode, md) {
        if (!ed || ed.isDestroyed) return false;
        const size = ed.state.doc.content.size;
        const f = Math.min(from, size);
        const t = Math.min(to, size);
        const valid = empty || ed.state.doc.textBetween(f, t, '\n\n') === text;
        if (mode === 'replace') {
          if (empty || !valid) return false;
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
        const size = ed.state.doc.content.size;
        if (streamPos == null) {
          streamPos = Math.min(empty ? from : to, size);
          followRef.current = true;
        }
        const next = insertBlock(md, streamPos);
        if (next == null) return false;
        streamPos = next;
        try {
          const pm = ed.view.dom;
          let n = ed.view.domAtPos(Math.max(0, streamPos - 1)).node;
          if (n && n.nodeType !== 1) n = n.parentElement;
          while (n && n.parentElement && n.parentElement !== pm) n = n.parentElement;
          if (n && n !== pm && pm.contains(n)) revealAnchor(n);
        } catch { /* ignore */ }
        return true;
      },
    };
  }, [revealAnchor]);

  const resetBodyText = useCallback((text) => {
    setBody(text);
    markEdit({ body: text });
  }, [markEdit]);

  const caretPoint = useCallback(() => {
    const ed = editorRef.current;
    if (!ed || ed.isDestroyed) return null;
    try {
      const r = ed.view.coordsAtPos(ed.state.selection.from);
      return { x: Math.round(r.left), y: Math.round(r.bottom) + 8 };
    } catch { return null; }
  }, []);

  const summonAi = useCallback(() => { setAiPos(caretPoint()); setAiOpen(true); }, [caretPoint]);
  const toggleAi = useCallback(() => {
    if (!aiOpenRef.current) setAiPos(caretPoint());
    setAiOpen(!aiOpenRef.current);
  }, [caretPoint]);
  const onCtxRelay = useCallback((e) => {
    noteAiRef.current?.openContextMenu(e.clientX, e.clientY);
  }, []);
  const undoAi = useCallback(() => {
    try { editorRef.current?.commands.undo(); } catch { /* ignore */ }
  }, []);

  /* ---------- 正文图片上传 ---------- */
  const refreshCurrent = useCallback(async () => {
    const uid = curUidRef.current;
    if (!uid) return;
    try {
      const d = await api('GET', `/api/notes/${uid}`);
      setCurrent((old) => (old && old.uid === uid ? d.note : old));
    } catch { /* ignore */ }
  }, []);

  const insertImageAt = useCallback((att, pos = null) => {
    if (att.kind !== 'image') return;
    const ed = editorRef.current;
    if (!ed || ed.isDestroyed) return;
    const node = {
      type: 'image',
      attrs: { alt: att.name || '图片', src: `/api/notes/file/${att.sha256}` },
    };
    if (pos != null) ed.chain().insertContentAt(pos, node).run();
    else ed.chain().focus().insertContent(node).run();
  }, []);

  const uploadFile = useCallback(async (file, buf) => {
    const uid = curUidRef.current;
    if (!uid) { message.warning('先选择一篇笔记'); return null; }
    const buffer = buf ?? await file.arrayBuffer();
    const res = await fetch(
      `/api/notes/file?note=${encodeURIComponent(uid)}&name=${encodeURIComponent(file.name)}`,
      { method: 'PUT', body: buffer },
    );
    const data = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(data.error || `HTTP ${res.status}`);
    return data.attachment;
  }, [message]);

  const handleFiles = useCallback(async (files, insertPos = null) => {
    if (!files?.length) return;
    const imgs = [];
    const seen = new Set();
    for (const f of files) {
      if (!isImageFile(f)) {
        message.warning('只支持插入图片');
        continue;
      }
      try {
        const buf = await f.arrayBuffer();
        const digest = await crypto.subtle.digest('SHA-256', buf);
        const key = [...new Uint8Array(digest)].map((b) => b.toString(16).padStart(2, '0')).join('');
        if (seen.has(key)) continue;
        seen.add(key);
        imgs.push({ file: f, buf });
      } catch (e) {
        message.error(`${f.name}：${e.message}`);
      }
    }
    if (!imgs.length) return;
    const doneImgs = [];
    for (const it of imgs) {
      try { doneImgs.push(await uploadFile(it.file, it.buf)); }
      catch (e) { message.error(`${it.file.name}：${e.message}`); }
    }
    if (doneImgs.length) {
      await refreshCurrent();
      loadList({});
      doneImgs.forEach((att) => insertImageAt(att, insertPos));
      message.success(`已插入 ${doneImgs.length} 张图片`);
    }
  }, [uploadFile, refreshCurrent, loadList, insertImageAt, message]);

  const onPickFiles = (e) => {
    const files = Array.from(e.target.files || []);
    e.target.value = '';
    handleFiles(files);
  };

  /* ---------- 新建 / 删除 / 回收站 ---------- */
  const createNote = async (folder = folderFilter ?? group ?? '') => {
    if (openUid && (dirty || timerRef.current)) {
      const ok = await saveNow();
      if (!ok) return;
    }
    setInlineGroupOpen(false);
    setInlineGroupName('');
    setNewNoteDraft({ title: '', body: '', folder: folder ?? '' });
  };

  const cancelNewNote = () => {
    setNewNoteDraft(null);
    setInlineGroupOpen(false);
    setInlineGroupName('');
    if (isNew && !openUid) onProceedRef.current?.(LIST_HASH);
  };

  const submitInlineGroup = async () => {
    if (inlineGroupBusy) return;
    const name = inlineGroupName.trim();
    if (!name) { message.warning('请输入分组名称'); return; }
    setInlineGroupBusy(true);
    try {
      const d = await api('POST', '/api/notes/groups', { name });
      setGroups(d.groups || []);
      setNewNoteDraft((old) => (old ? { ...old, folder: name } : old));
      setInlineGroupOpen(false);
      setInlineGroupName('');
      message.success(`已创建并选中分组「${name}」`);
    } catch (e) {
      message.error(e.message);
    } finally {
      setInlineGroupBusy(false);
    }
  };

  const submitNewNote = async () => {
    if (!newNoteDraft || newNoteBusy) return;
    if (!hasNewNoteContent(newNoteDraft)) {
      message.warning('请先输入标题或正文');
      return;
    }
    setNewNoteBusy(true);
    try {
      const targetFolder = newNoteDraft.folder || '';
      const result = await api('POST', '/api/notes', newNoteDraft);
      writeLastNoteUid(result.note.uid);
      setNewNoteDraft(null);
      setInlineGroupOpen(false);
      setInlineGroupName('');
      if (folderFilter !== null && folderFilter !== targetFolder) {
        setFolderFilter(targetFolder);
        loadList({ folder: targetFolder });
      } else {
        loadList({});
      }
      onProceedRef.current?.(`#/notes/${result.note.uid}`);
      setTimeout(() => editorRef.current?.focus?.(), 800);
    } catch (e) {
      message.error(`创建笔记失败：${e.message}`);
    } finally {
      setNewNoteBusy(false);
    }
  };

  const autoNewRef = useRef(false);
  useEffect(() => {
    if (!isNew) { autoNewRef.current = false; return; }
    if (openUid || autoNewRef.current) return;
    autoNewRef.current = true;
    createNote();
  }, [isNew, openUid]); // eslint-disable-line react-hooks/exhaustive-deps

  const doDelete = () => {
    if (!current) return;
    modal.confirm({
      title: '删除这篇笔记？',
      content: `「${current.title || '无标题'}」将移入回收站，并同步到其他设备。`,
      okText: '删除',
      okButtonProps: { danger: true },
      onOk: async () => {
        try {
          if ((dirty || timerRef.current || saving) && !await saveNow()) return;
          await api('DELETE', `/api/notes/${current.uid}`);
          if (readLastNoteUid() === current.uid) writeLastNoteUid('');
          noteCacheRef.current.delete(current.uid);
          flushTimer();
          setItems((old) => (old ? old.filter((n) => n.uid !== current.uid) : old));
          setCurrent(null); curUidRef.current = null;
          setTitle(''); setBody(''); setNoteTags(''); setGroup(''); setDirty(false);
          onProceedRef.current?.(LIST_HASH);
          loadList({});
          loadSyncInfo();
          message.success('已删除');
        } catch (e) {
          message.error(e.message);
        }
      },
    });
  };

  const openTrash = async () => {
    setTrashBusy(true);
    setTrash([]);
    try {
      const result = await api('GET', '/api/notes/trash');
      setTrash((old) => (old === null ? null : (result.items || [])));
    } catch (e) {
      setTrash(null);
      message.error(`回收站加载失败：${e.message}`);
    } finally {
      setTrashBusy(false);
    }
  };

  const restoreTrashNote = async (uid) => {
    setTrashBusy(true);
    try {
      await api('POST', `/api/notes/${uid}/trash/restore`);
      setTrash((old) => old && old.filter((item) => item.uid !== uid));
      noteCacheRef.current.delete(uid);
      await loadListRef.current({});
      message.success('笔记已恢复，附件可在笔记中查看');
    } catch (e) {
      message.error(`恢复失败：${e.message}`);
    } finally {
      setTrashBusy(false);
    }
  };

  const deleteTrashNote = (item) => {
    modal.confirm({
      title: '永久删除这篇笔记？',
      content: `「${item.title || '无标题'}」将无法从回收站恢复，此操作会同步到其他设备。`,
      okText: '永久删除',
      okButtonProps: { danger: true },
      cancelText: '取消',
      onOk: async () => {
        setTrashBusy(true);
        try {
          await api('DELETE', `/api/notes/${item.uid}/trash`);
          setTrash((old) => old && old.filter((note) => note.uid !== item.uid));
          noteCacheRef.current.delete(item.uid);
          message.success('已永久删除');
        } catch (e) {
          message.error(`删除失败：${e.message}`);
        } finally {
          setTrashBusy(false);
        }
      },
    });
  };

  /* ---------- 版本历史 / 冲突 / 待办联动 ---------- */
  const conflicts = syncInfo?.conflicts || [];
  const openHistory = async (revisionId = null) => {
    const uid = curUidRef.current;
    if (!uid) return;
    if ((dirty || timerRef.current || saving) && !await saveNow()) return;
    if (uid === curUidRef.current) setHistoryUid({ uid, revisionId });
  };
  const openTodoFromNote = async () => {
    const ed = editorRef.current;
    const uid = curUidRef.current;
    if (!ed || ed.isDestroyed || !uid) return;
    const { from, to } = ed.state.selection;
    const selectedText = ed.state.doc.textBetween(from, to, '\n');
    if ((dirty || timerRef.current || saving) && !await saveNow()) return;
    if (curUidRef.current === uid) setTodoSelection({ uid, selectedText, noteTitle: snapRef.current.title });
  };
  const acknowledgeConflict = async (revisionId) => {
    try {
      const result = await api('POST', `/api/sync/conflicts/${revisionId}/ack`);
      setSyncInfo((old) => ({ ...old, conflicts: result.conflicts }));
      return true;
    } catch (e) {
      message.error(`无法标记冲突已处理：${e.message}`);
      return false;
    }
  };
  const applyRestoredNote = (note) => {
    noteCacheRef.current.delete(note.uid);
    if (curUidRef.current === note.uid) {
      flushTimer();
      baseRef.current = { rev: note.rev, rev_at: note.rev_at, device_id: note.device_id };
      savedBasesRef.current.set(note.uid, baseRef.current);
      snapRef.current = {
        title: note.title || '', body: note.body || '',
        tags: note.tags || '', folder: note.folder || '',
      };
      dirtyRef.current = false;
      setCurrent(note);
      setTitle(note.title || '');
      setBody(note.body || '');
      setNoteTags(note.tags || '');
      setGroup(note.folder || '');
      setDirty(false);
      setSavedAt(Date.now());
      setSaveError('');
      setRemoteChanged(false);
    }
    setHistoryUid(null);
    loadListRef.current({});
  };
  const compareSaved = async () => {
    const uid = curUidRef.current;
    if (!uid) return;
    try {
      const result = await api('GET', `/api/notes/${uid}`);
      setRecovery({
        note: result.note,
        draft: { snapshot: { ...snapRef.current }, base: baseRef.current, savedAt: Date.now() },
      });
    } catch (e) {
      message.error(`读取已保存版本失败：${e.message}`);
    }
  };
  const loadLatest = async () => {
    const uid = curUidRef.current;
    if (!uid) return;
    if (dirtyRef.current || savingPromisesRef.current.has(uid)) return compareSaved();
    try {
      const { note } = await api('GET', `/api/notes/${uid}`);
      if (curUidRef.current !== uid) return;
      if (dirtyRef.current || savingPromisesRef.current.has(uid)) return compareSaved();
      applyRestoredNote(note);
      message.success('已加载本机最新版本');
    } catch (e) {
      message.error(`加载最新版本失败：${e.message}`);
    }
  };

  /* ---------- 派生视图与左栏拖拽 ---------- */
  const listHl = hl || q.trim();
  const liveCount = body.replace(/\s/g, '').length;
  const imgCount = (current?.attachments || []).filter((a) => a.kind === 'image').length;
  const status = saving ? '保存中…'
    : dirty ? '有改动未保存'
      : savedAt ? `已保存到本机 ${dayjs(savedAt).format('HH:mm:ss')}`
        : current ? '已保存到本机' : '';

  const headings = useMemo(() => markdownHeadings(body), [body]);
  const outlineVisible = !!editorNoteUid && headings.length > 0
    && (wideOutline ? outlineOpen : compactOutline);
  const toggleOutline = () => (wideOutline ? setOutlineOpen((v) => !v) : setCompactOutline((v) => !v));

  const startRailResize = useCallback((e) => {
    if (e.button !== 0) return;
    const split = splitRef.current;
    if (!split) return;
    e.preventDefault();
    const left = split.getBoundingClientRect().left;
    const prevSelect = document.body.style.userSelect;
    document.body.style.userSelect = 'none';
    split.setAttribute('data-rail-resizing', '');
    const onMove = (ev) => {
      const w = Math.max(RAIL_MIN, Math.min(RAIL_MAX, ev.clientX - left));
      railWidthRef.current = w;
      split.style.setProperty('--notes-rail-w', `${w}px`);
    };
    const finish = (commit) => {
      window.removeEventListener('pointermove', onMove);
      window.removeEventListener('pointerup', onUp);
      window.removeEventListener('pointercancel', onUp);
      window.removeEventListener('blur', onUp);
      split.removeAttribute('data-rail-resizing');
      document.body.style.userSelect = prevSelect;
      finishRailResize.current = null;
      if (!commit) return;
      const w = railWidthRef.current;
      setRailWidth(w);
      try { localStorage.setItem('vigil_notes_rail_width', String(w)); } catch { /* ignore */ }
    };
    const onUp = () => finish(true);
    finishRailResize.current = finish;
    window.addEventListener('pointermove', onMove);
    window.addEventListener('pointerup', onUp);
    window.addEventListener('pointercancel', onUp);
    window.addEventListener('blur', onUp);
  }, []);

  const resetRailWidth = useCallback(() => {
    setRailWidth(RAIL_DEFAULT);
    try { localStorage.setItem('vigil_notes_rail_width', String(RAIL_DEFAULT)); } catch { /* ignore */ }
  }, []);

  const groupOptions = useMemo(() => {
    const names = (groups || []).map((g) => g.name).filter(Boolean);
    if (group && !names.includes(group)) names.unshift(group);
    return [
      { value: '', label: '未分组' },
      ...names.map((name) => ({ value: name, label: name })),
    ];
  }, [groups, group]);

  const loadingList = (listLoading && !moreLoading) || (!items && !listError);
  usePagePending(loadingList || loadingNote || autoPending);

  const allNotesCount = useMemo(
    () => Number(ungrouped || 0) + (groups || []).reduce((acc, g) => acc + Number(g.count || 0), 0),
    [groups, ungrouped],
  );
  const headSub = items
    ? (folderFilter !== null || q.trim() || tag
      ? `当前 ${listTotal} / 共 ${allNotesCount || listTotal} 篇`
      : `${allNotesCount || listTotal} 篇笔记`)
    : null;

  const beforeExport = () => ((dirty || timerRef.current || saving) ? saveNow() : Promise.resolve(true));

  return (
    <div className="notes-page">
      <PageHead
        className="fit-none"
        icon={<FileTextOutlined />}
        title="笔记"
        sub={headSub}
        acts={(
          <>
            <AiModelControl scene="notes" buttonLabel="AI 设置" />
            <NoteQuickOpen onOpen={openNote} />
            <Button icon={<ApartmentOutlined />} onClick={() => setGraphOpen(true)}>图谱</Button>
            <Dropdown
              trigger={['click']}
              menu={{
                items: [
                  { key: 'templates', label: '笔记模板', icon: <SnippetsOutlined />, onClick: () => setTemplatesOpen(true) },
                  { key: 'group', label: '新建分组', icon: <FolderAddOutlined />, onClick: () => openGroupModal() },
                  { key: 'export', label: '批量导出', icon: <DownloadOutlined />, onClick: () => exportRef.current?.open() },
                  { type: 'divider' },
                  { key: 'trash', label: '回收站', icon: <DeleteOutlined />, onClick: openTrash },
                ],
              }}
            >
              <Button icon={<MoreOutlined />}>更多</Button>
            </Dropdown>
            <NoteExport ref={exportRef} beforeStart={beforeExport} hideTrigger />
            <Button type="primary" icon={<PlusOutlined />} onClick={() => createNote()}>
              新建
            </Button>
          </>
        )}
      />

      <NotesBanners
        conflicts={conflicts}
        openUid={openUid}
        openNote={openNote}
        openHistory={openHistory}
        acknowledgeConflict={acknowledgeConflict}
        saveError={saveError}
        draftError={draftError}
        compareSaved={compareSaved}
        saving={saving}
        saveNow={saveNow}
        syncStatusError={syncStatusError}
        loadSyncInfo={loadSyncInfo}
        remoteChanged={remoteChanged}
        dirty={dirty}
        loadLatest={loadLatest}
      />

      <div
        ref={splitRef}
        className={`notes-split${railOpen ? '' : ' rail-closed'}${outlineVisible ? ' has-outline' : ''}`}
        style={{ '--notes-rail-w': `${railWidth}px` }}
      >
        <div className="notes-rail-slot">
          <NotesRail
            items={items}
            groups={groups}
            folderFilter={folderFilter}
            ungrouped={ungrouped}
            onFolderFilter={(folder) => {
              if (qRef.current.trim()) onSearch('');
              if (folder === folderFilter) return;
              listSeqRef.current += 1;
              setListLoading(true);
              setMoreLoading(false);
              setFolderFilter(folder);
              cardsRef.current?.scrollTo({ top: 0 });
            }}
            q={q}
            tag={tag}
            tags={tags}
            hl={listHl}
            selectedUid={openUid}
            selectedFolder={current?.uid === openUid ? (current.folder || '') : undefined}
            focusNow={focusNow}
            loading={loadingList}
            moreLoading={moreLoading && listLoading}
            hasMore={listHasMore}
            error={listError}
            total={listTotal}
            onRetry={() => loadList({})}
            onLoadMore={() => loadList({ ...listContextRef.current, page: listPage + 1 })}
            bodyRef={cardsRef}
            onSearch={onSearch}
            onTag={onTagFilter}
            onOpen={openNote}
            onHover={hoverPrefetch}
            onLeave={cancelHover}
            onCreateInGroup={(name) => createNote(name)}
            onCreateGroup={() => openGroupModal()}
            onQuickCreateGroup={quickCreateGroup}
            onRenameGroup={openRenameGroup}
            onDeleteGroup={deleteGroup}
            onTogglePin={togglePinNote}
            onMoveNote={moveNoteToGroup}
            onMoveToNewGroup={(uid) => openGroupModal(uid)}
            onDeleteNote={deleteNoteFromRail}
          />
        </div>
        {railOpen && (
          <div
            className="notes-rail-resizer"
            role="separator"
            aria-orientation="vertical"
            title="拖动调整列表宽度；双击复位"
            onPointerDown={startRailResize}
            onDoubleClick={resetRailWidth}
          />
        )}
        <button
          type="button"
          className={`notes-rail-handle${railOpen ? '' : ' closed'}`}
          onClick={() => setRailOpen((v) => !v)}
          title={railOpen ? '收起笔记列表' : '展开笔记列表'}
          aria-label={railOpen ? '收起笔记列表' : '展开笔记列表'}
        >
          <MenuFoldOutlined className="notes-rail-handle-ico" />
        </button>
        <main className="notes-main" aria-busy={editorBusy}>
          <NoteEditorPane
            openUid={editorNoteUid}
            editorBusy={editorBusy}
            showSkeleton={showEditorSkeleton}
            items={items}
            focusNow={focusNow}
            title={title}
            onTitleChange={(e) => { setTitle(e.target.value); markEdit({ title: e.target.value }); }}
            onTitleBlur={() => { if (dirty) saveNow(); }}
            beforeExport={beforeExport}
            openTodoFromNote={openTodoFromNote}
            openTemplates={() => setTemplatesOpen(true)}
            openLinks={() => setLinksOpen(true)}
            openHistory={openHistory}
            headingsCount={headings.length}
            outlineVisible={outlineVisible}
            outlineControlId="notes-outline"
            toggleOutline={toggleOutline}
            doDelete={doDelete}
            current={current}
            go={(hash) => onProceedRef.current?.(hash)}
            group={group}
            noteTags={noteTags}
            groupOptions={groupOptions}
            tags={tags}
            onGroupChange={onGroupChange}
            onTagsChange={onTagsChange}
            onCreateGroup={openGroupModal}
            editorScrollRef={editorScrollRef}
            onEditorScroll={onEditorScroll}
            body={body}
            onEditorReady={onEditorReady}
            openNote={openNote}
            onEditorChange={onEditorChange}
            saveNow={saveNow}
            handleFiles={handleFiles}
            summonAi={summonAi}
            onCtxRelay={onCtxRelay}
            toggleAi={toggleAi}
            onPickImages={() => imgInputRef.current?.click()}
            dirty={dirty}
            status={status}
            liveCount={liveCount}
            imgCount={imgCount}
            createNote={createNote}
            openGroupModal={openGroupModal}
          />
          {!editorBusy && <BackToTop containerRef={editorScrollRef} threshold={160} />}
        </main>
        {outlineVisible && (
          <NoteOutline
            key={editorNoteUid}
            headings={headings}
            compact={!wideOutline}
            inactive={editorBusy}
            editorRef={editorRef}
            scrollRef={editorScrollRef}
            onClose={() => { if (wideOutline) setOutlineOpen(false); else setCompactOutline(false); }}
          />
        )}
      </div>

      <input ref={imgInputRef} type="file" multiple hidden accept="image/*" onChange={onPickFiles} />

      <NotesModals
        newNoteDraft={newNoteDraft}
        setNewNoteDraft={setNewNoteDraft}
        newNoteBusy={newNoteBusy}
        cancelNewNote={cancelNewNote}
        submitNewNote={submitNewNote}
        groups={groups}
        ungrouped={ungrouped}
        inlineGroupOpen={inlineGroupOpen}
        setInlineGroupOpen={setInlineGroupOpen}
        inlineGroupName={inlineGroupName}
        setInlineGroupName={setInlineGroupName}
        inlineGroupBusy={inlineGroupBusy}
        submitInlineGroup={submitInlineGroup}
        trash={trash}
        setTrash={setTrash}
        trashBusy={trashBusy}
        restoreTrashNote={restoreTrashNote}
        deleteTrashNote={deleteTrashNote}
        leaving={leaving}
        saving={saving}
        onStay={() => { targetRef.current = null; setLeaving(false); }}
        onLeave={leave}
        groupModalOpen={groupModalOpen}
        groupAssignUid={groupAssignUid}
        groupName={groupName}
        setGroupName={setGroupName}
        groupBusy={groupBusy}
        submitGroup={submitGroup}
        closeGroupModal={() => {
          if (groupBusy) return;
          setGroupModalOpen(false);
          setGroupAssignUid(null);
        }}
        renameGroupTarget={renameGroupTarget}
        setRenameGroupTarget={setRenameGroupTarget}
        renameGroupBusy={renameGroupBusy}
        submitRenameGroup={submitRenameGroup}
      />

      {historyUid && (
        <NoteHistory
          uid={historyUid.uid}
          revisionId={historyUid.revisionId}
          onClose={() => setHistoryUid(null)}
          onRestored={async (note, revisionId) => {
            applyRestoredNote(note);
            message.success('已恢复所选版本，恢复前的内容已保留在历史中');
            if (conflicts.some((item) => item.revision_id === revisionId)) await acknowledgeConflict(revisionId);
          }}
        />
      )}

      {linksOpen && current && (
        <NoteLinks
          uid={current.uid}
          onClose={() => setLinksOpen(false)}
          onNavigate={(uid) => { setLinksOpen(false); openNote(uid); }}
          onInsert={(note) => {
            const ed = editorRef.current;
            if (!ed || ed.isDestroyed) { message.error('编辑器尚未准备好'); return; }
            const href = `#/notes/${note.uid}`;
            if (ed.state.selection.empty) {
              ed.chain().focus().insertContent({
                type: 'text',
                text: note.title || '无标题',
                marks: [{ type: 'link', attrs: { href } }],
              }).run();
            } else {
              ed.chain().focus().setLink({ href }).run();
            }
            setLinksOpen(false);
          }}
        />
      )}

      {todoSelection && (
        <NoteToTodo
          {...todoSelection}
          onClose={() => setTodoSelection(null)}
          onCreated={() => { setTodoSelection(null); message.success('待办已创建，可从待办详情返回来源笔记'); }}
        />
      )}

      <NoteTemplateModal
        open={templatesOpen}
        onClose={() => setTemplatesOpen(false)}
        currentNote={openUid && current ? { ...current, title, body, folder: group, tags: noteTags } : null}
        onCreateFromTemplate={async ({ title: tTitle, body: tBody, folder: tFolder, tags: tTags }) => {
          try {
            const res = await api('POST', '/api/notes', {
              title: tTitle || '未命名笔记',
              body: tBody || '',
              folder: tFolder || '',
              tags: tTags || '',
            });
            const created = res?.note;
            if (created?.uid) {
              await loadListRef.current({});
              openNote(created.uid);
              message.success('已从模板新建笔记');
            }
          } catch (e) {
            message.error(e.message || '从模板新建失败');
          }
        }}
        onInsertTemplate={(tBody) => {
          const ed = editorRef.current;
          if (!ed || ed.isDestroyed) { message.error('编辑器尚未准备好'); return; }
          ed.chain().focus().insertContent(tBody).run();
          message.success('模板内容已插入');
        }}
      />

      <NoteGraphModal
        open={graphOpen}
        onClose={() => setGraphOpen(false)}
        activeNoteUid={openUid || ''}
        onOpenNote={(uid) => openNote(uid)}
        onOpenProject={(pid) => onProceedRef.current?.(`#/git?view=project&project=${encodeURIComponent(pid)}`)}
      />

      {!preparing && !editorBusy && recovery && (
        <DraftRecovery
          {...recovery}
          onDiscard={(note) => {
            clearDraft(localStorage, recovery.note.uid);
            setRecovery(null);
            applyRestoredNote(note);
          }}
          onRestored={(note, snapshot) => {
            try { clearDraft(localStorage, note.uid, snapshot); }
            catch (e) { setDraftError(`草稿已恢复，但本地清理失败：${e.message}`); }
            setRecovery(null);
            applyRestoredNote(note);
            message.success('草稿已恢复，恢复前的内容已保留在历史中');
          }}
        />
      )}

      {openUid && current && (
        <NoteAiBar
          ref={noteAiRef}
          open={aiOpen}
          uid={current.uid}
          summonPoint={aiPos}
          getAiSelection={getAiSelection}
          getBody={() => bodyRef.current}
          resetBody={resetBodyText}
          onUndoAi={undoAi}
          onClose={() => setAiOpen(false)}
          go={onProceed}
          message={message}
        />
      )}
    </div>
  );
}
