/* 密码管理（工具箱）：主密码解锁 + 本地加密库。
 *
 * 安全边界：
 * - 列表 API 不返回密码/备注；复制或查看才请求 reveal，明文 20 秒后自动隐藏；
 * - 主密码输入只在本页短暂停留，提交后立即清空；离开页面会主动锁定后端会话；
 * - 后端只允许本机访问（app.py 的 /api/passwords 前缀守卫），局域网也读不到。
 */
import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { App as AntApp, Alert, Button, Dropdown, Modal, Select, Spin, Tooltip } from 'antd';
import {
  CheckCircleOutlined, DownloadOutlined, KeyOutlined, LockOutlined, PlusOutlined,
  SafetyCertificateOutlined, SecurityScanOutlined, UnlockOutlined, UploadOutlined,
} from '@ant-design/icons';
import { api } from '../lib/api.js';
import PageHead from '../components/PageHead.jsx';
import SearchInput from '../components/SearchInput.jsx';
import AuthPanel from '../features/passwords/AuthPanel.jsx';
import ChangeMasterModal from '../features/passwords/ChangeMasterModal.jsx';
import EntryModal from '../features/passwords/EntryModal.jsx';
import PasswordDetail from '../features/passwords/PasswordDetail.jsx';
import PasswordRailItem from '../features/passwords/PasswordRailItem.jsx';
import { MASTER_MIN, REVEAL_MS } from '../features/passwords/constants.js';
import { PageEmpty, useSkeleton } from '../lib/ui.jsx';
import '../styles/passwords.css';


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
  const [status, setStatus] = useState(null);       // has_vault / locked / crypto / count
  const [items, setItems] = useState(null);
  const [loadingItems, setLoadingItems] = useState(false);
  const [listError, setListError] = useState('');
  const [q, setQ] = useState('');
  const [tag, setTag] = useState(null);
  const [authMaster, setAuthMaster] = useState('');
  const [authConfirm, setAuthConfirm] = useState('');
  const [authBusy, setAuthBusy] = useState(false);
  const [authError, setAuthError] = useState('');
  const [modalOpen, setModalOpen] = useState(false);
  const [editing, setEditing] = useState(null);     // 编辑时含 password / notes
  const [saving, setSaving] = useState(false);
  const [revealed, setRevealed] = useState({});     // id -> 明文（20 秒后移除）
  const [selectedId, setSelectedId] = useState(null);
  const [notes, setNotes] = useState(null);         // { id, text }，只存按需查看的备注
  const [notesBusy, setNotesBusy] = useState(false);
  const [changeOpen, setChangeOpen] = useState(false);
  const [healthOpen, setHealthOpen] = useState(false);
  const [healthBusy, setHealthBusy] = useState(false);
  const [health, setHealth] = useState(null);

  const csvInputRef = useRef(null);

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
  const revealTimers = useRef({});
  const notesReq = useRef(0);
  const unlockedRef = useRef(false);
  const showSkeleton = useSkeleton(loadingItems, { delay: 150, minShow: 220 });

  const unlocked = !!status?.has_vault && !status?.locked;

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

  /* 页面重载 / 从别的页面回来时不继承遗留的解锁会话：先锁掉，强制重新输入主密码。
     否则刷新一次就绕过了「离开页面要锁定」（后端会话是进程级的）。 */
  useEffect(() => {
    let alive = true;
    refreshStatus().then(async (d) => {
      if (!alive || !d?.has_vault) return;
      if (!d.locked) {
        try {
          await api('POST', '/api/passwords/lock', {});
        } catch { /* 收不掉也不影响本地锁定，下一次读取会报锁定 */ }
        if (alive) setStatus({ ...d, locked: true, idle_left: 0 });
      }
    });
    return () => { alive = false; };
  }, [refreshStatus]);

  useEffect(() => { unlockedRef.current = unlocked; }, [unlocked]);

  /* 离开页面就锁：后端会话是进程级的，不主动清会让下一次进来仍是解锁态 */
  useEffect(() => () => {
    if (unlockedRef.current) api('POST', '/api/passwords/lock', {}).catch(() => {});
    Object.values(revealTimers.current).forEach(clearTimeout);
  }, []);

  /* 解锁期间每分钟问一次状态：后端空闲锁定后把界面切回解锁页 */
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
          notesReq.current += 1;
          setNotesBusy(false);
          setNotes(null);
          message.info('密码库已自动锁定，请重新解锁');
        }
      } catch { /* 状态轮询失败不打断当前操作 */ }
    }, 60_000);
    return () => clearInterval(t);
  }, [unlocked, message]);

  const clearReveals = useCallback(() => {
    Object.values(revealTimers.current).forEach(clearTimeout);
    revealTimers.current = {};
    setRevealed({});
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

  const selectEntry = useCallback((item) => {
    if (!item || item.id === selectedId) return;
    clearReveals();
    notesReq.current += 1;
    setNotesBusy(false);
    setNotes(null);
    setSelectedId(item.id);
  }, [selectedId, clearReveals]);

  const openNotes = useCallback(async (item) => {
    if (!item) return;
    const req = ++notesReq.current;
    setNotesBusy(true);
    try {
      const d = await api('GET', `/api/passwords/items/${item.id}`);
      // 只保留备注：密码仍走 reveal，不在详情状态里留整条明文
      if (req === notesReq.current) setNotes({ id: item.id, text: d.item?.notes || '' });
    } catch (e) {
      if (req === notesReq.current) message.error(e.message || '读取备注失败');
    } finally {
      if (req === notesReq.current) setNotesBusy(false);
    }
  }, [message]);

  const submitAuth = async (e) => {
    e?.preventDefault?.();
    if (authBusy) return;
    const setup = !status?.has_vault;
    setAuthError('');
    if (setup) {
      if (authMaster.length < MASTER_MIN) {
        setAuthError(`主密码至少 ${MASTER_MIN} 位`);
        return;
      }
      if (authMaster !== authConfirm) {
        setAuthError('两次输入的主密码不一致');
        return;
      }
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
    try {
      await api('POST', '/api/passwords/lock', {});
    } catch {
      message.warning('锁定请求失败，已退出当前页面');
    }
    clearReveals();
    setStatus((s) => ({ ...(s || {}), has_vault: true, locked: true }));
    setItems(null);
    setSelectedId(null);
    notesReq.current += 1;
    setNotesBusy(false);
    setNotes(null);
    setAuthError('');
    setModalOpen(false);
    setEditing(null);
    setChangeOpen(false);
    message.success('密码库已锁定');
  }, [clearReveals, message]);

  const copyValue = useCallback(async (label, value) => {
    if (!value) {
      message.info(`没有${label}`);
      return;
    }
    const ok = await copyText(value);
    if (ok) message.success(`已复制${label}（用完请清理剪贴板）`);
    else message.error('复制失败');
  }, [message]);

  const copyPassword = useCallback(async (item) => {
    try {
      const d = await api('POST', `/api/passwords/items/${item.id}/reveal`, {});
      await copyValue('密码', d.password);
    } catch (e) {
      message.error(e.message || '读取密码失败');
    }
  }, [copyValue, message]);

  const toggleReveal = useCallback(async (item) => {
    if (typeof revealed[item.id] === 'string') {
      hideReveal(item.id);
      return;
    }
    try {
      const d = await api('POST', `/api/passwords/items/${item.id}/reveal`, {});
      setRevealed((prev) => ({ ...prev, [item.id]: d.password }));
      if (revealTimers.current[item.id]) clearTimeout(revealTimers.current[item.id]);
      revealTimers.current[item.id] = setTimeout(() => hideReveal(item.id), REVEAL_MS);
    } catch (e) {
      message.error(e.message || '读取密码失败');
    }
  }, [revealed, hideReveal, message]);

  const openCreate = () => {
    setEditing(null);
    setModalOpen(true);
  };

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
      clearReveals();          // 密码可能改了：旧明文/旧备注不留在详情里
      notesReq.current += 1;
      setNotesBusy(false);
      setNotes(null);
      if (!isEdit) {
        setQ('');
        setTag(null);
      }
      await loadItems();
      await refreshStatus();
      if (!isEdit && saved?.item?.id) {
        setNotes(null);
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
      content: '删除后不可恢复；如果只是想暂时隐藏，直接关闭页面即可。',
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

  const tagOptions = useMemo(() => {
    const set = new Set();
    (items || []).forEach((it) => (it.tags || []).forEach((t) => set.add(t)));
    return [...set].sort((a, b) => a.localeCompare(b, 'zh-Hans-CN'));
  }, [items]);

  const visible = useMemo(() => {
    const term = q.trim().toLowerCase();
    return (items || []).filter((it) => {
      if (tag && !(it.tags || []).includes(tag)) return false;
      if (!term) return true;
      return [it.title, it.username, it.url, (it.tags || []).join(' ')]
        .some((v) => String(v || '').toLowerCase().includes(term));
    });
  }, [items, q, tag]);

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
    return names.map((name) => ({ name, items: map.get(name) }));
  }, [visible]);

  const activeId = selectedId != null && visible.some((it) => it.id === selectedId)
    ? selectedId
    : (visible[0]?.id ?? null);
  const selected = useMemo(
    () => visible.find((it) => it.id === activeId) || null,
    [visible, activeId],
  );
  const hasFilter = !!q.trim() || !!tag;

  /* 筛选/删除后选中项可能消失：自动落到第一条；换条目时收起明文与备注。
     只在「原来的选中项不见了」时清，纯滚动/切标签不会误关当前详情。 */
  useEffect(() => {
    if (!unlocked) return;
    const exists = selectedId != null && visible.some((it) => it.id === selectedId);
    if (exists) return;
    if (selectedId != null) {
      clearReveals();
      notesReq.current += 1;
      setNotesBusy(false);
      setNotes(null);
    }
    setSelectedId(visible[0]?.id ?? null);
  }, [unlocked, visible, selectedId, clearReveals]);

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
            <div className="pw-rail-head">
              <span className="pw-rail-title">{tag ? `标签 · ${tag}` : '全部密码'}</span>
              <span className="pw-rail-count">
                {visible.length}{visible.length !== items.length ? ` / ${items.length}` : ''} 条
              </span>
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
                    />
                  ))}
                </div>
              ))}
            </div>
          </aside>

          <PasswordDetail
            item={selected}
            secret={selected ? revealed[selected.id] : undefined}
            notes={selected && notes?.id === selected.id ? notes.text : null}
            notesBusy={notesBusy}
            filtered={hasFilter && items.length > 0}
            onCopyUser={(it) => copyValue('账号', it.username)}
            onCopyUrl={(it) => copyValue('网址', it.url)}
            onCopyPassword={copyPassword}
            onToggleReveal={toggleReveal}
            onLoadNotes={openNotes}
            onHideNotes={() => setNotes(null)}
            onEdit={openEdit}
            onDelete={deleteEntry}
            onCreate={openCreate}
            onClearFilters={() => { setQ(''); setTag(null); }}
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

  return (
    <div className="page pw-screen">
      <PageHead
        icon={<KeyOutlined />}
        title="密码管理"
        sub="主密码解锁 · AES-256-GCM 本地加密 · 不上传 · 忘记主密码无法找回"
        stats={status?.has_vault ? (<><b>{status.count || 0}</b> 条</>) : null}
        tools={unlocked ? (
          <>
            <SearchInput
              value={q}
              onChange={(e) => setQ(typeof e === 'string' ? e : e.target.value)}
              placeholder="搜索标题 / 账号 / 网址 / 标签…"
              aria-label="搜索密码"
              style={{ width: 280, maxWidth: '100%' }}
            />
            <Select
              size="small"
              allowClear
              placeholder="标签"
              value={tag || undefined}
              onChange={(v) => setTag(v || null)}
              style={{ minWidth: 130 }}
              options={tagOptions.map((t) => ({ value: t, label: t }))}
            />
          </>
        ) : null}
        acts={unlocked ? (
          <>
            <Tooltip title={`最近一次操作后 ${Math.max(1, Math.ceil((status.idle_left || 0) / 60))} 分钟无操作将自动锁定`}>
              <span className="pw-state on"><UnlockOutlined /> 已解锁</span>
            </Tooltip>
            <Dropdown
              trigger={['click']}
              menu={{
                items: [
                  { key: 'import-csv', icon: <UploadOutlined />, label: '导入 CSV（Chrome / Edge / Bitwarden）' },
                  { key: 'export-enc', icon: <DownloadOutlined />, label: '导出加密备份 JSON' },
                ],
                onClick: ({ key }) => {
                  if (key === 'import-csv') csvInputRef.current?.click();
                  else if (key === 'export-enc') exportEncryptedBackup();
                },
              }}
            >
              <Button icon={<UploadOutlined />}>导入 / 导出</Button>
            </Dropdown>
            <input
              ref={csvInputRef}
              type="file"
              accept=".csv,text/csv"
              style={{ display: 'none' }}
              onChange={handleImportCsv}
            />
            <Button icon={<SecurityScanOutlined />} onClick={openHealth}>
              安全体检
            </Button>
            <Button icon={<SafetyCertificateOutlined />} onClick={() => setChangeOpen(true)}>
              修改主密码
            </Button>
            <Button icon={<LockOutlined />} onClick={handleLock}>锁定</Button>
            <Button type="primary" icon={<PlusOutlined />} onClick={openCreate}>新建</Button>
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

      <ChangeMasterModal
        open={changeOpen}
        onCancel={() => setChangeOpen(false)}
        onSubmit={handleChangeMaster}
      />

      <Modal
        open={healthOpen}
        onCancel={() => setHealthOpen(false)}
        title="密码库本地安全体检"
        width={520}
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
                </span>
              </div>
            </div>
            {!health.weak.length && !health.reused.length && !health.old.length && (
              <div style={{ padding: '14px 0', color: 'var(--green, #16a34a)', fontSize: 13 }}>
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
                      <div><span>{it.reasons.join(' · ')}</span></div>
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
                      <div><span>共 {group.length} 条共用相同密码</span></div>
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
                      <div><span>已 {it.days} 天未修改</span></div>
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
