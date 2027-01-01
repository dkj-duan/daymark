/* 密码管理（工具箱）：主密码解锁 + AES-256-GCM 本地加密库。
 *
 * 安全边界：
 * - 列表 API 不返回密码/备注/TOTP种子/自定义字段明文；复制或查看才按需解密，明文 20 秒后自动隐藏；
 * - 复制敏感内容后 30 秒自动清空剪贴板；离开页面自动锁定后端会话；
 * - 后端仅允许本机回环访问（app.py /api/passwords 守卫）。
 */
import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { usePagePending } from '../components/PagePreparation.jsx';
import { App as AntApp, Alert, Button, Dropdown, Input, Modal, Spin, Tooltip } from 'antd';
import {
  CheckCircleOutlined, DownloadOutlined, KeyOutlined, LockOutlined, MoreOutlined,
  PlusOutlined, SafetyCertificateOutlined, SecurityScanOutlined, StarFilled,
  ThunderboltOutlined, UnlockOutlined, UploadOutlined,
} from '@ant-design/icons';
import { api } from '../lib/api.js';
import PageHead from '../components/PageHead.jsx';
import SearchInput from '../components/SearchInput.jsx';
import AuthPanel from '../features/passwords/AuthPanel.jsx';
import ChangeMasterModal from '../features/passwords/ChangeMasterModal.jsx';
import EntryModal from '../features/passwords/EntryModal.jsx';
import PasswordDetail from '../features/passwords/PasswordDetail.jsx';
import PasswordGeneratorModal from '../features/passwords/PasswordGeneratorModal.jsx';
import PasswordRailItem from '../features/passwords/PasswordRailItem.jsx';
import { MASTER_MIN, REVEAL_MS } from '../features/passwords/constants.js';
import { PageEmpty, useSkeleton } from '../lib/ui.jsx';
import '../styles/passwords.css';

const CLIP_CLEAR_SEC = 30;

async function copyText(text) {
  try {
    await navigator.clipboard.writeText(text);
    return true;
  } catch { /* WebView2 偶尔拒绝剪贴板 API，走 execCommand 兜底 */ }
  try {
    const ta = document.createElement('textarea');
    ta.value = text;
    ta.style.position = 'fixed';
    ta.style.opacity = '0';
    document.body.appendChild(ta);
    ta.select();
    const ok = document.execCommand('copy');
    document.body.removeChild(ta);
    return ok;
  } catch {
    return false;
  }
}

export default function PasswordsPage() {
  const { message, modal } = AntApp.useApp();
  const [status, setStatus] = useState(null);
  const [items, setItems] = useState(null);
  const [loadingItems, setLoadingItems] = useState(false);
  const [listError, setListError] = useState('');
  usePagePending(!status || (status.has_vault && !status.locked && items === null && !listError));
  const [q, setQ] = useState('');
  const [tag, setTag] = useState(null);
  const [tagsExpanded, setTagsExpanded] = useState(false);
  const [railTab, setRailTab] = useState('all'); // 'all' | 'fav'

  const [authMaster, setAuthMaster] = useState('');
  const [authConfirm, setAuthConfirm] = useState('');
  const [authBusy, setAuthBusy] = useState(false);
  const [authError, setAuthError] = useState('');

  const [modalOpen, setModalOpen] = useState(false);
  const [editing, setEditing] = useState(null);
  const [saving, setSaving] = useState(false);

  const [revealed, setRevealed] = useState({});     // id -> { text, expireAt }
  const [secretLeft, setSecretLeft] = useState(0);
  const [selectedId, setSelectedId] = useState(null);
  const [extras, setExtras] = useState(null);       // { id, notes, fields }
  const [extrasBusy, setExtrasBusy] = useState(false);
  const [totp, setTotp] = useState(null);           // { id, code, period, remaining }

  const [clipLeft, setClipLeft] = useState(0);
  const clipTimerRef = useRef(null);

  const [genOpen, setGenOpen] = useState(false);
  const [changeOpen, setChangeOpen] = useState(false);
  const [healthOpen, setHealthOpen] = useState(false);
  const [healthBusy, setHealthBusy] = useState(false);
  const [health, setHealth] = useState(null);

  const [restoreOpen, setRestoreOpen] = useState(false);
  const [restoreBackup, setRestoreBackup] = useState(null);
  const [restoreFileName, setRestoreFileName] = useState('');
  const [restoreMaster, setRestoreMaster] = useState('');
  const [restoreBusy, setRestoreBusy] = useState(false);

  const csvInputRef = useRef(null);
  const encInputRef = useRef(null);
  const revealTimers = useRef({});
  const extrasReq = useRef(0);
  const unlockedRef = useRef(false);
  const showSkeleton = useSkeleton(loadingItems, { delay: 150, minShow: 220 });

  const unlocked = !!status?.has_vault && !status?.locked;

  /* ---------- 剪贴板自动清理（后端原生 Win32 写入与 EmptyClipboard 定时清空） ---------- */

  const stopClipUiTimer = useCallback(() => {
    if (clipTimerRef.current) {
      clearInterval(clipTimerRef.current);
      clipTimerRef.current = null;
    }
    setClipLeft(0);
  }, []);

  const cancelClipboardClear = useCallback(async () => {
    stopClipUiTimer();
    try { await api('POST', '/api/passwords/clipboard/cancel', {}); } catch { /* ignore */ }
  }, [stopClipUiTimer]);

  const clearClipboardNow = useCallback(async (silent = false) => {
    stopClipUiTimer();
    try {
      const res = await api('POST', '/api/passwords/clipboard/clear', { force: true });
      if (res?.cleared) {
        if (!silent) message.info('已清空系统剪贴板');
        return;
      }
    } catch { /* 降级到前端写入空串 */ }
    await copyText('');
    if (!silent) message.info('已尝试清空剪贴板');
  }, [stopClipUiTimer, message]);

  const armClipboardUi = useCallback((sec = CLIP_CLEAR_SEC) => {
    stopClipUiTimer();
    let left = Math.max(1, Number(sec) || CLIP_CLEAR_SEC);
    setClipLeft(left);
    clipTimerRef.current = setInterval(() => {
      left -= 1;
      if (left <= 0) {
        stopClipUiTimer();
      } else {
        setClipLeft(left);
      }
    }, 1000);
  }, [stopClipUiTimer]);

  /* ---------- 状态与条目读取 ---------- */

  const refreshStatus = useCallback(async () => {
    try {
      const d = await api('GET', '/api/passwords/status');
      setStatus(d);
      return d;
    } catch (e) {
      setStatus({ has_vault: false, locked: true, crypto: true, error: e.message });
      return null;
    }
  }, []);

  const loadItems = useCallback(async () => {
    setLoadingItems(true);
    setListError('');
    try {
      const d = await api('GET', '/api/passwords/items');
      setItems(d.items || []);
      if (d.corrupt) message.warning(`${d.corrupt} 条密码数据无法解密，已跳过`);
    } catch (e) {
      setItems(null);
      setListError(e.message || '读取密码库失败');
      if (/锁定/.test(String(e.message))) {
        setStatus((s) => ({ ...(s || {}), has_vault: true, locked: true }));
      }
    } finally {
      setLoadingItems(false);
    }
  }, [message]);

  useEffect(() => {
    let alive = true;
    refreshStatus().then(async (d) => {
      if (!alive || !d?.has_vault) return;
      if (!d.locked) {
        try { await api('POST', '/api/passwords/lock', {}); } catch { /* ignore */ }
        if (alive) setStatus({ ...d, locked: true, idle_left: 0 });
      }
    });
    return () => { alive = false; };
  }, [refreshStatus]);

  useEffect(() => { unlockedRef.current = unlocked; }, [unlocked]);

  useEffect(() => () => {
    if (unlockedRef.current) api('POST', '/api/passwords/lock', {}).catch(() => {});
    Object.values(revealTimers.current).forEach(clearTimeout);
    if (clipTimerRef.current) clearInterval(clipTimerRef.current);
  }, []);

  useEffect(() => {
    if (!unlocked) return undefined;
    const t = setInterval(async () => {
      try {
        const d = await api('GET', '/api/passwords/status');
        setStatus(d);
        if (d.locked) {
          setItems(null);
          setRevealed({});
          setSelectedId(null);
          setTotp(null);
          extrasReq.current += 1;
          setExtrasBusy(false);
          setExtras(null);
          message.info('密码库已自动锁定，请重新解锁');
        }
      } catch { /* ignore */ }
    }, 60_000);
    return () => clearInterval(t);
  }, [unlocked, message]);

  const clearReveals = useCallback(() => {
    Object.values(revealTimers.current).forEach(clearTimeout);
    revealTimers.current = {};
    setRevealed({});
    setSecretLeft(0);
  }, []);

  const hideReveal = useCallback((id) => {
    setRevealed((prev) => {
      const next = { ...prev };
      delete next[id];
      return next;
    });
    if (revealTimers.current[id]) {
      clearTimeout(revealTimers.current[id]);
      delete revealTimers.current[id];
    }
  }, []);

  /* 明文显示倒计时（每秒更新当前选中条目的剩余秒数） */
  useEffect(() => {
    const rec = selectedId ? revealed[selectedId] : null;
    if (!rec) { setSecretLeft(0); return undefined; }
    const tick = () => {
      const left = Math.max(0, Math.ceil((rec.expireAt - Date.now()) / 1000));
      setSecretLeft(left);
    };
    tick();
    const t = setInterval(tick, 500);
    return () => clearInterval(t);
  }, [selectedId, revealed]);

  const selectEntry = useCallback((item) => {
    if (!item || item.id === selectedId) return;
    clearReveals();
    extrasReq.current += 1;
    setExtrasBusy(false);
    setExtras(null);
    setTotp(null);
    setSelectedId(item.id);
  }, [selectedId, clearReveals]);

  const openNotes = useCallback(async (item) => {
    if (!item) return;
    const req = ++extrasReq.current;
    setExtrasBusy(true);
    try {
      const d = await api('GET', `/api/passwords/items/${item.id}`);
      if (req === extrasReq.current) {
        setExtras({
          id: item.id,
          notes: d.item?.notes || '',
          fields: Array.isArray(d.item?.fields) ? d.item.fields : [],
        });
      }
    } catch (e) {
      if (req === extrasReq.current) message.error(e.message || '解密附加信息失败');
    } finally {
      if (req === extrasReq.current) setExtrasBusy(false);
    }
  }, [message]);

  /* ---------- 解锁 / 锁定 / 备份导入导出 / 体检 ---------- */

  const submitAuth = async (e) => {
    e?.preventDefault?.();
    if (authBusy) return;
    const setup = !status?.has_vault;
    setAuthError('');
    if (setup) {
      if (authMaster.length < MASTER_MIN) { setAuthError(`主密码至少 ${MASTER_MIN} 位`); return; }
      if (authMaster !== authConfirm) { setAuthError('两次输入的主密码不一致'); return; }
    } else if (!authMaster) {
      setAuthError('请输入主密码');
      return;
    }
    setAuthBusy(true);
    try {
      const d = await api('POST', setup ? '/api/passwords/setup' : '/api/passwords/unlock',
        { master: authMaster });
      setStatus(d);
      setAuthMaster('');
      setAuthConfirm('');
      setAuthError('');
      if (setup) message.success('密码库已建立，请记牢主密码');
      await loadItems();
    } catch (err) {
      setAuthError(err.message || '操作失败');
    } finally {
      setAuthBusy(false);
    }
  };

  const handleLock = useCallback(async () => {
    try { await api('POST', '/api/passwords/lock', {}); }
    catch { message.warning('锁定请求失败，已退出当前页面'); }
    clearReveals();
    stopClipUiTimer();
    setStatus((s) => ({ ...(s || {}), has_vault: true, locked: true }));
    setItems(null);
    setSelectedId(null);
    setTotp(null);
    extrasReq.current += 1;
    setExtrasBusy(false);
    setExtras(null);
    setAuthError('');
    setModalOpen(false);
    setEditing(null);
    setChangeOpen(false);
    setGenOpen(false);
    message.success('密码库已锁定');
  }, [clearReveals, stopClipUiTimer, message]);

  const exportEncryptedBackup = async () => {
    try {
      const d = await api('GET', '/api/passwords/export-encrypted');
      const blob = new Blob([JSON.stringify(d, null, 2)], { type: 'application/json;charset=utf-8' });
      const url = URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url;
      a.download = `daymark-vault-encrypted-${new Date().toISOString().slice(0, 10)}.json`;
      document.body.appendChild(a);
      a.click();
      a.remove();
      URL.revokeObjectURL(url);
      message.success(`已导出 ${d.entries?.length || 0} 条加密记录（不含明文密码）`);
    } catch (e) {
      message.error(e.message || '导出加密备份失败');
    }
  };

  const handleImportCsv = async (ev) => {
    const file = ev.target?.files?.[0];
    ev.target.value = '';
    if (!file) return;
    try {
      const text = await file.text();
      const res = await api('POST', '/api/passwords/import-csv', { csv: text });
      message.success(`导入完成：新增 ${res.imported} 条，跳过 ${res.skipped} 条`);
      await loadItems();
      await refreshStatus();
    } catch (e) {
      message.error(e.message || 'CSV 导入失败');
    }
  };

  const handlePickEncryptedFile = async (ev) => {
    const file = ev.target?.files?.[0];
    ev.target.value = '';
    if (!file) return;
    try {
      const text = await file.text();
      const parsed = JSON.parse(text);
      if (parsed?.format !== 'daymark-vault-encrypted-v1') {
        message.error('不是有效的日迹加密备份文件');
        return;
      }
      setRestoreBackup(parsed);
      setRestoreFileName(file.name);
      setRestoreMaster('');
      setRestoreOpen(true);
    } catch {
      message.error('无法解析备份 JSON 文件');
    }
  };

  const submitRestoreEncrypted = async () => {
    if (!restoreBackup || !restoreMaster || restoreBusy) return;
    setRestoreBusy(true);
    try {
      const res = await api('POST', '/api/passwords/import-encrypted', {
        backup: restoreBackup,
        master: restoreMaster,
      });
      setRestoreOpen(false);
      setRestoreBackup(null);
      setRestoreMaster('');
      message.success(`恢复完成：新增 ${res.imported} 条，跳过重复 ${res.skipped} 条`);
      await loadItems();
      await refreshStatus();
    } catch (e) {
      message.error(e.message || '恢复加密备份失败');
    } finally {
      setRestoreBusy(false);
    }
  };

  const openHealth = async () => {
    setHealthOpen(true);
    setHealthBusy(true);
    try {
      const d = await api('GET', '/api/passwords/health');
      setHealth(d);
    } catch (e) {
      message.error(e.message || '安全体检失败');
    } finally {
      setHealthBusy(false);
    }
  };

  /* ---------- 复制与查看明文 ---------- */

  const copyPlain = useCallback(async (label, value) => {
    if (!value) { message.info(`没有${label}`); return; }
    const ok = await copyText(value);
    if (ok) message.success(`已复制${label}`);
    else message.error('复制失败');
  }, [message]);

  const copySecret = useCallback(async (label, value) => {
    if (!value) { message.info(`没有${label}`); return; }
    try {
      const res = await api('POST', '/api/passwords/clipboard/copy', {
        text: value, clear_sec: CLIP_CLEAR_SEC,
      });
      if (res?.copied) {
        armClipboardUi(res.clear_sec || CLIP_CLEAR_SEC);
        message.success(`已复制${label}，${res.clear_sec || CLIP_CLEAR_SEC} 秒后自动清空剪贴板`);
        return;
      }
    } catch { /* 非 Windows 或后端不可用时降级浏览器剪贴板 */ }
    const ok = await copyText(value);
    if (ok) {
      armClipboardUi(CLIP_CLEAR_SEC);
      message.success(`已复制${label}（请用完手动清理剪贴板）`);
    } else {
      message.error('复制失败');
    }
  }, [armClipboardUi, message]);

  const copyPassword = useCallback(async (item) => {
    try {
      const res = await api('POST', '/api/passwords/clipboard/copy', {
        id: item.id, kind: 'password', clear_sec: CLIP_CLEAR_SEC,
      });
      if (res?.copied) {
        armClipboardUi(res.clear_sec || CLIP_CLEAR_SEC);
        message.success(`已复制密码，${res.clear_sec || CLIP_CLEAR_SEC} 秒后自动清空剪贴板`);
        return;
      }
      // 兜底：若非 Windows 原生通道不可用，退回 reveal + 浏览器剪贴板
      const d = await api('POST', `/api/passwords/items/${item.id}/reveal`, {});
      const ok = await copyText(d.password);
      if (ok) {
        armClipboardUi(CLIP_CLEAR_SEC);
        message.success('已复制密码（请用完手动清理剪贴板）');
      } else {
        message.error('复制失败');
      }
    } catch (e) {
      message.error(e.message || '读取密码失败');
    }
  }, [armClipboardUi, message]);

  const toggleReveal = useCallback(async (item) => {
    if (revealed[item.id]) {
      hideReveal(item.id);
      return;
    }
    try {
      const d = await api('POST', `/api/passwords/items/${item.id}/reveal`, {});
      const expireAt = Date.now() + REVEAL_MS;
      setRevealed((prev) => ({ ...prev, [item.id]: { text: d.password, expireAt } }));
      if (revealTimers.current[item.id]) clearTimeout(revealTimers.current[item.id]);
      revealTimers.current[item.id] = setTimeout(() => hideReveal(item.id), REVEAL_MS);
    } catch (e) {
      message.error(e.message || '读取密码失败');
    }
  }, [revealed, hideReveal, message]);

  const toggleFavorite = useCallback(async (item) => {
    if (!item) return;
    try {
      const res = await api('POST', `/api/passwords/items/${item.id}/favorite`, {
        favorite: !item.favorite,
      });
      if (res?.item) {
        setItems((prev) => (prev || []).map((x) => (x.id === item.id ? res.item : x)));
      }
      message.success(item.favorite ? '已取消收藏' : '已加入常用收藏');
    } catch (e) {
      message.error(e.message || '收藏操作失败');
    }
  }, [message]);

  /* ---------- 新增 / 编辑 / 删除 / 改主密码 ---------- */

  const openCreate = () => { setEditing(null); setModalOpen(true); };

  const openEdit = useCallback(async (item) => {
    try {
      const d = await api('GET', `/api/passwords/items/${item.id}`);
      setEditing(d.item);
      setModalOpen(true);
    } catch (e) {
      message.error(e.message || '打开条目失败');
    }
  }, [message]);

  const handleSave = async (payload) => {
    const isEdit = !!editing?.id;
    setSaving(true);
    try {
      const saved = isEdit
        ? await api('PUT', `/api/passwords/items/${editing.id}`, payload)
        : await api('POST', '/api/passwords/items', payload);
      setModalOpen(false);
      setEditing(null);
      message.success(isEdit ? '已保存' : '已添加');
      clearReveals();
      extrasReq.current += 1;
      setExtrasBusy(false);
      setExtras(null);
      setTotp(null);
      if (!isEdit) {
        setQ('');
        setTag(null);
        setRailTab('all');
      }
      await loadItems();
      await refreshStatus();
      if (!isEdit && saved?.item?.id) {
        setSelectedId(saved.item.id);
      }
    } catch (e) {
      message.error(e.message || '保存失败');
    } finally {
      setSaving(false);
    }
  };

  const deleteEntry = useCallback((item) => {
    modal.confirm({
      title: `删除「${item.title}」？`,
      content: '删除后不可恢复；如果只是想暂时隐藏，点击顶部「锁定」即可。',
      okText: '删除',
      okButtonProps: { danger: true },
      onOk: async () => {
        try {
          await api('DELETE', `/api/passwords/items/${item.id}`);
          hideReveal(item.id);
          message.success('已删除');
          await loadItems();
          await refreshStatus();
        } catch (e) {
          message.error(e.message || '删除失败');
        }
      },
    });
  }, [hideReveal, loadItems, message, modal, refreshStatus]);

  const handleChangeMaster = async ({ current, next }) => {
    try {
      const d = await api('POST', '/api/passwords/master', { current, new: next });
      setStatus(d);
      setChangeOpen(false);
      message.success('主密码已更换，全部密码已用新密钥重新加密');
      return true;
    } catch (e) {
      message.error(e.message || '修改主密码失败');
      return false;
    }
  };

  /* ---------- 筛选、分组与 TOTP 自动刷新 ---------- */

  const tagStats = useMemo(() => {
    const map = new Map();
    (items || []).forEach((it) => {
      (it.tags || []).forEach((t) => map.set(t, (map.get(t) || 0) + 1));
    });
    return [...map.entries()]
      .sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0], 'zh-Hans-CN'))
      .map(([name, count]) => ({ name, count }));
  }, [items]);

  const tagOptions = useMemo(() => tagStats.map((t) => t.name), [tagStats]);
  const favCount = useMemo(() => (items || []).filter((it) => it.favorite).length, [items]);

  const visible = useMemo(() => {
    const term = q.trim().toLowerCase();
    return (items || []).filter((it) => {
      if (railTab === 'fav' && !it.favorite) return false;
      if (tag && !(it.tags || []).includes(tag)) return false;
      if (!term) return true;
      return [it.title, it.username, it.url, (it.tags || []).join(' ')]
        .some((v) => String(v || '').toLowerCase().includes(term));
    });
  }, [items, q, tag, railTab]);

  const groups = useMemo(() => {
    const map = new Map();
    visible.forEach((it) => {
      const name = (it.tags || [])[0] || '未分类';
      if (!map.has(name)) map.set(name, []);
      map.get(name).push(it);
    });
    const names = [...map.keys()].sort((a, b) => {
      if (a === '未分类') return 1;
      if (b === '未分类') return -1;
      return a.localeCompare(b, 'zh-Hans-CN');
    });
    return names.map((name) => {
      const list = [...map.get(name)].sort((a, b) => Number(!!b.favorite) - Number(!!a.favorite));
      return { name, items: list };
    });
  }, [visible]);

  const activeId = selectedId != null && visible.some((it) => it.id === selectedId)
    ? selectedId
    : (visible[0]?.id ?? null);
  const selected = useMemo(
    () => visible.find((it) => it.id === activeId) || null,
    [visible, activeId],
  );
  const hasFilter = !!q.trim() || !!tag || railTab === 'fav';

  useEffect(() => {
    if (!unlocked) return;
    const exists = selectedId != null && visible.some((it) => it.id === selectedId);
    if (exists) return;
    if (selectedId != null) {
      clearReveals();
      extrasReq.current += 1;
      setExtrasBusy(false);
      setExtras(null);
      setTotp(null);
    }
    setSelectedId(visible[0]?.id ?? null);
  }, [unlocked, visible, selectedId, clearReveals]);

  /* 选中含 TOTP 的条目时自动拉取动态码，并按秒倒计时 + 到期自动刷新 */
  useEffect(() => {
    if (!unlocked || !selected?.id || !selected.has_totp) {
      setTotp(null);
      return undefined;
    }
    let alive = true;
    const targetId = selected.id;
    let tickTimer = null;

    const fetchCode = async () => {
      try {
        const d = await api('POST', `/api/passwords/items/${targetId}/totp`, {});
        if (!alive) return;
        let rem = Number(d.remaining || 30);
        setTotp({ id: targetId, code: d.code, period: d.period || 30, remaining: rem });
        if (tickTimer) clearInterval(tickTimer);
        tickTimer = setInterval(() => {
          if (!alive) return;
          rem -= 1;
          if (rem <= 0) {
            clearInterval(tickTimer);
            tickTimer = null;
            fetchCode();
          } else {
            setTotp((old) => (old && old.id === targetId ? { ...old, remaining: rem } : old));
          }
        }, 1000);
      } catch {
        if (alive) setTotp(null);
      }
    };

    fetchCode();
    return () => {
      alive = false;
      if (tickTimer) clearInterval(tickTimer);
    };
  }, [unlocked, selected?.id, selected?.has_totp]);

  /* ---------- 渲染 ---------- */

  const renderVault = () => {
    if (showSkeleton) {
      return (
        <div className="pw-vault pw-vault-skel" aria-label="加载中">
          <div className="pw-rail">
            <div className="pw-skel-rail-head" />
            {[0, 1, 2, 3, 4].map((i) => <div key={i} className="pw-skel-rail-row" />)}
          </div>
          <div className="pw-detail">
            <div className="pw-skel-detail-head" />
            {[0, 1, 2].map((i) => <div key={i} className="pw-skel-field" />)}
          </div>
        </div>
      );
    }
    if (items === null && loadingItems) {
      return <div className="pw-loading"><Spin size="small" /> 正在读取密码库…</div>;
    }
    if (items === null) {
      return (
        <div className="pw-empty">
          <PageEmpty description={listError || '密码库读取失败'} minHeight={64} />
        </div>
      );
    }
    const showGroups = groups.length > 1
      || (groups.length === 1 && groups[0].name !== '未分类');

    return (
      <div className="pw-body">
        {listError ? <Alert type="error" showIcon message={listError} /> : null}
        <div className="pw-vault">
          <aside className="pw-rail" aria-label="密码条目">
            <div className="pw-rail-top">
              <SearchInput
                value={q}
                onChange={(e) => setQ(typeof e === 'string' ? e : e.target.value)}
                placeholder="搜索标题 / 账号 / 网址 / 标签…"
                aria-label="搜索密码"
              />
              <div className="pw-rail-tabs-row">
                <div className="pw-rail-seg" role="tablist">
                  <button
                    type="button"
                    role="tab"
                    aria-selected={railTab === 'all'}
                    className={`pw-seg-btn${railTab === 'all' ? ' active' : ''}`}
                    onClick={() => setRailTab('all')}
                  >
                    全部 <em>{items.length}</em>
                  </button>
                  <button
                    type="button"
                    role="tab"
                    aria-selected={railTab === 'fav'}
                    className={`pw-seg-btn${railTab === 'fav' ? ' active' : ''}`}
                    onClick={() => setRailTab('fav')}
                  >
                    <StarFilled className="pw-seg-star" /> 收藏 <em>{favCount}</em>
                  </button>
                </div>
                <span className="pw-rail-count">
                  {visible.length}{visible.length !== items.length ? ` / ${items.length}` : ''} 条
                </span>
              </div>

              {tagStats.length > 0 && (() => {
                const LIMIT = 6;
                const overflow = tagStats.length > LIMIT;
                let shownTags = tagsExpanded || !overflow ? tagStats : tagStats.slice(0, LIMIT);
                if (tag && !shownTags.some((t) => t.name === tag)) {
                  const hit = tagStats.find((t) => t.name === tag);
                  if (hit) shownTags = [...shownTags, hit];
                }
                const hiddenCount = tagStats.length - shownTags.length;
                return (
                  <div className="pw-tag-strip" role="group" aria-label="标签筛选">
                    <button
                      type="button"
                      className={`pw-tag-chip${!tag ? ' active' : ''}`}
                      onClick={() => setTag(null)}
                    >
                      全部
                    </button>
                    {shownTags.map((t) => (
                      <button
                        key={t.name}
                        type="button"
                        className={`pw-tag-chip${tag === t.name ? ' active' : ''}`}
                        onClick={() => setTag((old) => (old === t.name ? null : t.name))}
                        title={`筛选标签「${t.name}」（${t.count} 条）`}
                      >
                        <span className="pw-tag-chip-txt">{t.name}</span>
                        <em>{t.count}</em>
                      </button>
                    ))}
                    {overflow && (
                      <button
                        type="button"
                        className="pw-tag-chip is-more"
                        onClick={() => setTagsExpanded((v) => !v)}
                      >
                        {tagsExpanded ? '收起' : `+${hiddenCount} 更多`}
                      </button>
                    )}
                  </div>
                );
              })()}
            </div>

            <div className="pw-rail-scroll">
              {groups.length === 0 ? (
                <div className="pw-rail-empty">
                  {hasFilter ? '没有匹配的密码' : '还没有保存密码'}
                </div>
              ) : groups.map((g) => (
                <div key={g.name} className="pw-group">
                  {showGroups ? (
                    <div className="pw-group-label">
                      <span>{g.name}</span><em>{g.items.length}</em>
                    </div>
                  ) : null}
                  {g.items.map((it) => (
                    <PasswordRailItem
                      key={it.id}
                      item={it}
                      active={it.id === activeId}
                      onSelect={selectEntry}
                      onEdit={openEdit}
                      onQuickCopyPassword={copyPassword}
                    />
                  ))}
                </div>
              ))}
            </div>
          </aside>

          <PasswordDetail
            item={selected}
            secret={selected ? revealed[selected.id]?.text : undefined}
            secretLeft={secretLeft}
            totp={selected && totp?.id === selected.id ? totp : null}
            extras={selected && extras?.id === selected.id ? extras : null}
            extrasBusy={extrasBusy}
            filtered={hasFilter && items.length > 0}
            clipLeft={clipLeft}
            onCopyUser={(it) => copyPlain('账号', it.username)}
            onCopyUrl={(it) => copyPlain('网址', it.url)}
            onCopyPassword={copyPassword}
            onCopySecret={copySecret}
            onCopyPlain={copyPlain}
            onToggleReveal={toggleReveal}
            onToggleFavorite={toggleFavorite}
            onLoadNotes={openNotes}
            onHideNotes={() => setExtras(null)}
            onTagClick={(t) => setTag((old) => (old === t ? null : t))}
            onEdit={openEdit}
            onDelete={deleteEntry}
            onCreate={openCreate}
            onClearFilters={() => { setQ(''); setTag(null); setRailTab('all'); }}
            onClearClipboardNow={() => clearClipboardNow(false)}
            onCancelClipboardClear={cancelClipboardClear}
          />
        </div>
      </div>
    );
  };

  const renderBody = () => {
    if (!status) {
      return <div className="pw-loading"><Spin size="small" /> 正在读取密码库…</div>;
    }
    if (!status.crypto) return <AuthPanel mode="crypto" />;
    if (!status.has_vault) {
      return (
        <AuthPanel mode="setup" busy={authBusy} error={authError}
          master={authMaster} confirm={authConfirm}
          onMaster={setAuthMaster} onConfirm={setAuthConfirm} onSubmit={submitAuth} />
      );
    }
    if (status.locked) {
      return (
        <AuthPanel mode="lock" count={status.count} busy={authBusy} error={authError}
          master={authMaster} onMaster={setAuthMaster} onSubmit={submitAuth} />
      );
    }
    return renderVault();
  };

  const moreMenu = {
    items: [
      { key: 'import-csv', icon: <UploadOutlined />, label: '导入 CSV（Chrome / Edge / Bitwarden）' },
      { key: 'export-enc', icon: <DownloadOutlined />, label: '导出加密备份 JSON' },
      { key: 'import-enc', icon: <UploadOutlined />, label: '从加密备份恢复合并' },
      { type: 'divider' },
      { key: 'change-master', icon: <SafetyCertificateOutlined />, label: '修改主密码' },
    ],
    onClick: ({ key }) => {
      if (key === 'import-csv') csvInputRef.current?.click();
      else if (key === 'export-enc') exportEncryptedBackup();
      else if (key === 'import-enc') encInputRef.current?.click();
      else if (key === 'change-master') setChangeOpen(true);
    },
  };

  return (
    <div className="page pw-screen">
      <PageHead
        icon={<KeyOutlined />}
        title="密码管理"
        sub="主密码解锁 · AES-256-GCM 本地加密 · 支持两步验证（2FA）"
        acts={unlocked ? (
          <>
            <Tooltip title={`最近操作后 ${Math.max(1, Math.ceil((status.idle_left || 0) / 60))} 分钟无操作将自动锁定`}>
              <span className="pw-state on"><UnlockOutlined /> 已解锁</span>
            </Tooltip>
            <Button icon={<ThunderboltOutlined />} onClick={() => setGenOpen(true)}>
              生成器
            </Button>
            <Button icon={<SecurityScanOutlined />} onClick={openHealth}>
              安全体检
            </Button>
            <Dropdown trigger={['click']} menu={moreMenu}>
              <Button icon={<MoreOutlined />}>管理</Button>
            </Dropdown>
            <Button icon={<LockOutlined />} onClick={handleLock}>锁定</Button>
            <Button type="primary" icon={<PlusOutlined />} onClick={openCreate}>新建</Button>
            <input ref={csvInputRef} type="file" accept=".csv,text/csv" style={{ display: 'none' }} onChange={handleImportCsv} />
            <input ref={encInputRef} type="file" accept=".json,application/json" style={{ display: 'none' }} onChange={handlePickEncryptedFile} />
          </>
        ) : status?.has_vault ? (
          <span className="pw-state"><LockOutlined /> 已锁定</span>
        ) : null}
      />

      {renderBody()}

      <EntryModal
        open={modalOpen}
        item={editing}
        tagOptions={tagOptions}
        saving={saving}
        onClose={() => { if (!saving) { setModalOpen(false); setEditing(null); } }}
        onSave={handleSave}
      />

      <PasswordGeneratorModal
        open={genOpen}
        onClose={() => setGenOpen(false)}
        onCopy={(val) => copySecret('生成的密码', val)}
      />

      <ChangeMasterModal
        open={changeOpen}
        onCancel={() => setChangeOpen(false)}
        onSubmit={handleChangeMaster}
      />

      <Modal
        open={restoreOpen}
        title="从加密备份恢复合并"
        width={440}
        okText="解密并合并"
        cancelText="取消"
        confirmLoading={restoreBusy}
        okButtonProps={{ disabled: !restoreMaster }}
        onOk={submitRestoreEncrypted}
        onCancel={() => { if (!restoreBusy) { setRestoreOpen(false); setRestoreBackup(null); setRestoreMaster(''); } }}
      >
        <div className="pw-form">
          <p className="pw-muted" style={{ margin: '0 0 6px' }}>
            备份文件：<b>{restoreFileName}</b>（共 {restoreBackup?.entries?.length || 0} 条，重复条目将自动跳过）
          </p>
          <label className="pw-label" htmlFor="pw-restore-master">该备份对应的主密码</label>
          <Input.Password
            id="pw-restore-master"
            autoFocus
            value={restoreMaster}
            placeholder="输入导出此备份时的主密码"
            onChange={(e) => setRestoreMaster(e.target.value)}
            onPressEnter={submitRestoreEncrypted}
          />
        </div>
      </Modal>

      <Modal
        open={healthOpen}
        onCancel={() => setHealthOpen(false)}
        title="密码库本地安全体检"
        width={540}
        footer={<Button type="primary" onClick={() => setHealthOpen(false)}>关闭</Button>}
      >
        {healthBusy || !health ? (
          <div style={{ padding: '32px 0', textAlign: 'center' }}><Spin /></div>
        ) : (
          <>
            <div className="pw-health-score">
              <div className={`pw-health-num ${health.score >= 85 ? 'ok' : health.score >= 60 ? 'warn' : 'bad'}`}>
                {health.score}
              </div>
              <div className="pw-health-meta">
                <b>共检查 {health.total} 条加密记录（纯本地计算，不上传）</b>
                <span>
                  弱密码 {health.weak.length} · 复用组 {health.reused.length} · 超 180 天未更新 {health.old.length}
                  {health.ssh_linked_count ? ` · SSH 联动 ${health.ssh_linked_count} 条` : ''}
                </span>
              </div>
            </div>
            {!!health.ssh_linked?.length && (
              <div className="pw-health-sec">
                <h4>SSH 主机关联凭据（{health.ssh_linked.length}）</h4>
                {health.ssh_linked.map((it) => {
                  const risks = [
                    it.missing && '条目已丢失',
                    it.weak && '弱密码',
                    it.reused && '密码复用',
                    it.old && '超 180 天未轮换',
                  ].filter(Boolean);
                  return (
                    <div className="pw-health-row" key={it.id}>
                      <div>
                        <b>{it.title}</b>
                        <span>
                          用于：{(it.hosts || []).map((h) => h.name || h.host).join('、')}
                          {risks.length ? ` · 风险：${risks.join(' / ')}` : ' · 强度正常'}
                        </span>
                      </div>
                      {!it.missing && (
                        <Button size="small" onClick={() => {
                          const hit = (items || []).find((x) => x.id === it.id);
                          setHealthOpen(false);
                          if (hit) openEdit(hit);
                        }}>查看</Button>
                      )}
                    </div>
                  );
                })}
              </div>
            )}
            {!health.weak.length && !health.reused.length && !health.old.length && (
              <div className="pw-health-allok">
                <CheckCircleOutlined /> 密码强度良好，未发现弱口令、复用或陈旧密码。
              </div>
            )}
            {!!health.weak.length && (
              <div className="pw-health-sec">
                <h4>弱密码（{health.weak.length}）</h4>
                {health.weak.map((it) => (
                  <div className="pw-health-row" key={it.id}>
                    <div>
                      <b>{it.title}</b>
                      <span>{it.reasons.join(' · ')}</span>
                    </div>
                    <Button size="small" onClick={() => {
                      const hit = (items || []).find((x) => x.id === it.id);
                      setHealthOpen(false);
                      if (hit) openEdit(hit);
                    }}>修改</Button>
                  </div>
                ))}
              </div>
            )}
            {!!health.reused.length && (
              <div className="pw-health-sec">
                <h4>重复使用的密码（{health.reused.length} 组）</h4>
                {health.reused.map((group, gi) => (
                  <div className="pw-health-row" key={gi}>
                    <div>
                      <b>{group.map((g) => g.title).join('、')}</b>
                      <span>共 {group.length} 条共用相同密码</span>
                    </div>
                    <Button size="small" onClick={() => {
                      const hit = (items || []).find((x) => x.id === group[0]?.id);
                      setHealthOpen(false);
                      if (hit) openEdit(hit);
                    }}>查看</Button>
                  </div>
                ))}
              </div>
            )}
            {!!health.old.length && (
              <div className="pw-health-sec">
                <h4>超过 180 天未更新（{health.old.length}）</h4>
                {health.old.slice(0, 8).map((it) => (
                  <div className="pw-health-row" key={it.id}>
                    <div>
                      <b>{it.title}</b>
                      <span>已 {it.days} 天未修改</span>
                    </div>
                    <Button size="small" onClick={() => {
                      const hit = (items || []).find((x) => x.id === it.id);
                      setHealthOpen(false);
                      if (hit) openEdit(hit);
                    }}>更新</Button>
                  </div>
                ))}
              </div>
            )}
          </>
        )}
      </Modal>
    </div>
  );
}
