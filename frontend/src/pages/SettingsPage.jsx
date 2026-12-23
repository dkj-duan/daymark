import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  App as AntApp, Button, Input, Modal, Space,
} from 'antd';
import { SaveOutlined } from '@ant-design/icons';
import SearchInput from '../components/SearchInput.jsx';
import { api } from '../lib/api.js';
import { PageLoadingDeferred } from '../lib/ui.jsx';
import { SECTION_GROUPS, SECTIONS, SECTION_ALIASES } from './settings/settingsMeta.js';
import {
  fmtMb, MAX_AVATAR_MB, readImageAsDataURL, shrinkAvatar,
} from './settings/avatarUtils.js';
import ProfilePanel from './settings/panels/ProfilePanel.jsx';
import AppearancePanel from './settings/panels/AppearancePanel.jsx';
import HotkeysPanel from './settings/panels/HotkeysPanel.jsx';
import DailyPanel from './settings/panels/DailyPanel.jsx';
import DevlogPanel from './settings/panels/DevlogPanel.jsx';
import ReportsPanel from './settings/panels/ReportsPanel.jsx';
import LlmPanel from './settings/panels/LlmPanel.jsx';
import GithubSettingsPanel from './settings/panels/GithubSettingsPanel.jsx';
import NotifyPanel from './settings/panels/NotifyPanel.jsx';
import MailPanel from './settings/panels/MailPanel.jsx';
import ClipboardPanel from './settings/panels/ClipboardPanel.jsx';
import MemoryPanel from './settings/panels/MemoryPanel.jsx';
import LanPanel from './settings/panels/LanPanel.jsx';
import DataPanel from './settings/panels/DataPanel.jsx';
import SyncPanel from './settings/panels/SyncPanel.jsx';
import SecurityPanel from './settings/panels/SecurityPanel.jsx';

/** 深链 section → 合法页签名。
 *  旧键走别名（report-ai/weekly → reports、report → daily）；
 *  不认识的键（包括已删除的功能页，如 snips）一律回落「个人资料」——
 *  以前这里只校验初始值、effect 里直接 setSection，旧链接会落到 panels[未知]()
 *  直接白屏「页面出错了」（2026-10 删截图库时踩到）。 */
function resolveSection(raw) {
  const key = SECTION_ALIASES[raw] || raw;
  return SECTIONS.some((x) => x.key === key) ? key : 'profile';
}

/** 热键保存后回填的「热键相关字段」（与 applyHotkeyChange 各 kind 的 payload
    字段清单一致）。回填只允许动这些字段——热键是即改即存的，但用户可能同时
    在别的面板攒着没保存的修改（日报时刻、剪贴板天数…），整域替换回填会把它们
    无声回滚、脏标记也跟着消失（2026-10 真实反馈）。 */
const HOTKEY_FIELDS = {
  app: ['hotkey_enabled', 'hotkey', 'palette_hotkey_enabled', 'palette_hotkey',
    'snip_hotkey_enabled', 'snip_hotkey'],
  report: ['hotkey_enabled', 'hotkey'],
  clipboard: ['hotkey_enabled', 'hotkey'],
  todo: ['hotkey_enabled', 'hotkey'],
  record: ['record_hotkey_enabled', 'record_hotkey'],
  ssh: ['quick_hotkey_enabled', 'quick_hotkey'],
  ip: ['hotkey_enabled', 'hotkey'],
  files: ['hotkey_enabled', 'hotkey'],
};

/** 把 fresh 设置里的热键字段合并进一份设置快照（s 或 baseline 共用同一口径，
    两边字段一致才不会凭空产生/消掉脏标记）。 */
function mergeHotkeyFields(target, fresh) {
  const next = { ...target };
  for (const [domain, fields] of Object.entries(HOTKEY_FIELDS)) {
    const src = fresh?.[domain];
    if (!src) continue;
    const cur = { ...(next[domain] ?? {}) };
    for (const f of fields) {
      if (f in src) cur[f] = src[f];
    }
    next[domain] = cur;
  }
  return next;
}

export default function SettingsPage({
  profile, onSaved, themeMode = 'light', onToggleTheme, initialSection = null,
}) {
  const { message, modal } = AntApp.useApp();
  const [s, setS] = useState(null);
  const [baseline, setBaseline] = useState(null);
  const [section, setSection] = useState(() => resolveSection(initialSection));
  const [sectionQuery, setSectionQuery] = useState('');
  const visibleGroups = useMemo(() => {
    const query = sectionQuery.trim().toLocaleLowerCase();
    if (!query) {
      return SECTION_GROUPS.map((group) => ({
        ...group,
        items: group.items.filter((item) => !item.hiddenInNav),
      })).filter((group) => group.items.length > 0);
    }
    return SECTION_GROUPS.map((group) => ({
      ...group,
      items: group.items.filter((item) => `${group.label} ${item.label} ${item.desc}`
        .toLocaleLowerCase().includes(query)),
    })).filter((group) => group.items.length > 0);
  }, [sectionQuery]);

  /* 深链/切分类后把当前项滚进导航可视区（分组变多后可能折叠在下面） */
  useEffect(() => {
    document.querySelector('.settings-nav-item.active')
      ?.scrollIntoView({ block: 'nearest' });
  }, [section]);
  const [mailPass, setMailPass] = useState('');
  // SMTP 密码三态里的「清除」标记（对齐 LLM Key / GitHub Token 的掩码约定）：
  // 不传 = 保持已存、null = 清除、非空 = 覆盖——只靠 mailPass 空串分不出后两种
  const [mailPassClear, setMailPassClear] = useState(false);
  const [uiPass, setUiPass] = useState('');
  const [ghToken, setGhToken] = useState('');
  const [ghTokenClear, setGhTokenClear] = useState(false);
  const [syncAk, setSyncAk] = useState('');
  const [syncSk, setSyncSk] = useState('');
  const [syncAkDirty, setSyncAkDirty] = useState(false);
  const [syncSkDirty, setSyncSkDirty] = useState(false);
  const [syncStatus, setSyncStatus] = useState(null);
  const [syncBusy, setSyncBusy] = useState(null);
  const [name, setName] = useState('');
  const [appCfg, setAppCfg] = useState({
    hotkey_enabled: true,
    hotkey: 'ctrl+alt+h',
    palette_hotkey_enabled: true,
    palette_hotkey: 'ctrl+k',
    snip_hotkey_enabled: true,
    snip_hotkey: 'ctrl+shift+s',
  });
  const [avatarUrl, setAvatarUrl] = useState('');
  const [avatarBusy, setAvatarBusy] = useState(false);
  const avatarInputRef = useRef(null);
  const [providers, setProviders] = useState([]);
  const [saving, setSaving] = useState(false);
  const [hotkeySaving, setHotkeySaving] = useState(false);
  const [dataDir, setDataDir] = useState(null);
  const [pickTarget, setPickTarget] = useState(null);
  const [moving, setMoving] = useState(false);
  const [exporting, setExporting] = useState(false);
  const hasPicker = typeof window !== 'undefined' && !!window.pywebview?.api?.pick_folder;
  const [orphans, setOrphans] = useState({ count: 0, bytes: 0 });
  const [purging, setPurging] = useState(false);

  useEffect(() => {
    if (initialSection) setSection(resolveSection(initialSection));
  }, [initialSection]);

  useEffect(() => {
    api('GET', '/api/settings').then((d) => {
      setS(d);
      setName(d.profile?.name || '');
      setAvatarUrl(d.profile?.avatar_url || '');
      setAppCfg({
        hotkey_enabled: d.app?.hotkey_enabled !== false,
        hotkey: d.app?.hotkey || 'ctrl+alt+h',
        palette_hotkey_enabled: d.app?.palette_hotkey_enabled !== false,
        palette_hotkey: d.app?.palette_hotkey || 'ctrl+k',
        snip_hotkey_enabled: d.app?.snip_hotkey_enabled !== false,
        snip_hotkey: d.app?.snip_hotkey || 'ctrl+shift+s',
      });
      setBaseline({
        data: JSON.stringify(d),
        name: d.profile?.name || '',
      });
    }).catch((e) => message.error(e.message));
    api('GET', '/api/data-dir').then(setDataDir).catch(() => {});
    api('GET', '/api/report/llm/providers').then((d) => setProviders(d.providers)).catch(() => {});
  }, [message]);

  const dirty = useMemo(() => {
    if (!s || !baseline) return false;
    return JSON.stringify(s) !== baseline.data
      || name !== baseline.name
      || !!mailPass || mailPassClear || !!uiPass
      || !!ghToken.trim() || ghTokenClear
      || syncAkDirty || syncSkDirty;
  }, [s, baseline, name, mailPass, mailPassClear, uiPass, ghToken, ghTokenClear,
      syncAkDirty, syncSkDirty]);

  const activeMeta = useMemo(() => {
    for (const group of SECTION_GROUPS) {
      const hit = group.items.find((it) => it.key === section);
      if (hit) return { groupLabel: group.label, item: hit };
    }
    return { groupLabel: '通用', item: SECTIONS[0] };
  }, [section]);

  /* 左侧导航实时状态指示点（仅标示已启用/已配置的核心能力，避免满屏噪音） */
  const navStatus = useMemo(() => {
    if (!s) return {};
    const conns = s.llm?.connections ?? [];
    const llmReady = conns.some((c) => c.has_key
      || (c.api_key || '').trim()
      || c.provider === 'ollama'
      || c.provider === 'lmstudio'
      || /^https?:\/\/(localhost|127\.0\.0\.1|\[::1\])/i.test(c.base_url || ''));
    const syncState = s.sync?.enabled
      ? (syncStatus?.configured ? 'on' : 'warn')
      : '';
    return {
      llm: llmReady ? 'on' : '',
      github: s.github?.has_token ? 'on' : '',
      memory: s.memory?.enabled ? 'on' : '',
      lan: s.lan?.auto_start ? 'on' : '',
      mail: s.notify?.email?.enabled ? 'on' : '',
      sync: syncState,
      security: s.ui_password_set ? 'on' : '',
    };
  }, [s, syncStatus?.configured]);

  const doDiscard = useCallback(() => {
    if (!baseline) return;
    try {
      const orig = JSON.parse(baseline.data);
      setS(orig);
      setName(baseline.name || '');
      setMailPass('');
      setMailPassClear(false);
      setUiPass('');
      setGhToken('');
      setGhTokenClear(false);
      setSyncAk('');
      setSyncSk('');
      setSyncAkDirty(false);
      setSyncSkDirty(false);
      message.info('已放弃未保存的修改');
    } catch {
      message.error('恢复失败，请重新打开设置');
    }
  }, [baseline, message]);

  const loadSyncStatus = useCallback(() => {
    api('GET', '/api/sync/status').then(setSyncStatus).catch(() => {});
  }, []);

  useEffect(() => { loadSyncStatus(); }, [loadSyncStatus]);

  const loadOrphans = useCallback(async () => {
    try { setOrphans(await api('GET', '/api/notes/blobs/orphans')); } catch { /* 读不到就按 0 显示 */ }
  }, []);
  useEffect(() => { loadOrphans(); }, [loadOrphans]);

  /* 同步任务进行中每 2 秒刷一次进度，结束即停 */
  useEffect(() => {
    if (syncStatus?.progress?.status !== 'running') return undefined;
    const t = setInterval(loadSyncStatus, 2000);
    return () => clearInterval(t);
  }, [syncStatus?.progress?.status, loadSyncStatus]);

  useEffect(() => {
    if (!dirty) return;
    const onBefore = (e) => { e.preventDefault(); e.returnValue = ''; };
    window.addEventListener('beforeunload', onBefore);
    return () => window.removeEventListener('beforeunload', onBefore);
  }, [dirty]);

  // Ctrl+S 快捷保存设置
  const saveRef = useRef(null);
  useEffect(() => {
    const onKey = (e) => {
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 's') {
        e.preventDefault();
        if (dirty && !saving && saveRef.current) saveRef.current();
      }
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [dirty, saving]);

  if (!s) return <PageLoadingDeferred minHeight={200} />;

  const set = (patch) => setS((old) => ({ ...old, ...patch }));
  const setApp = (patch) => setAppCfg((old) => ({ ...old, ...patch }));
  const setMail = (patch) => setS((old) => ({ ...old, notify: { ...old.notify, email: { ...old.notify.email, ...patch } } }));
  const setReport = (patch) => setS((old) => ({ ...old, report: { ...old.report, ...patch } }));
  /** 报告提示词侧（report.llm） */
  /** LLM 连接注册表（llm 域）：多厂商连接与模型目录 */
  const setLlmReg = (patch) => setS((old) => ({ ...old, llm: { ...(old.llm ?? {}), ...patch } }));
  /** 删除模型连接后联动清空各场景对它的引用：不清的话保存时后端
      会按「连接不存在」拦下——整单回滚，用户改什么设置都保存不了（死锁）。 */
  const clearConnRefs = (connId) => setS((old) => {
    if (!old || !connId) return old;
    const ai = {};
    for (const [key, sc] of Object.entries(old.ai ?? {})) {
      if (!sc || typeof sc !== 'object') { ai[key] = sc; continue; }
      const next = { ...sc };
      if (next.connection_id === connId) {
        next.connection_id = '';
        next.model = '';
        next.reasoning_effort = '';
      }
      if (next.review_connection_id === connId) next.review_connection_id = '';
      ai[key] = next;
    }
    const report = old.report || {};
    const llmByKind = Object.fromEntries(Object.entries(report.llm_by_kind || {}).map(
      ([kind, value]) => [kind, value?.connection_id === connId
        ? { ...value, connection_id: '', model: '', reasoning_effort: '' } : value],
    ));
    const devlog = old.devlog || {};
    const devlogLlm = devlog.llm?.connection_id === connId
      ? { ...devlog.llm, connection_id: '', model: '', reasoning_effort: '' } : devlog.llm;
    return {
      ...old,
      ai,
      report: { ...report, llm_by_kind: llmByKind },
      devlog: { ...devlog, llm: devlogLlm },
    };
  });
  const setClip = (patch) => setS((old) => ({ ...old, clipboard: { ...old.clipboard, ...patch } }));
  const setMem = (patch) => setS((old) => ({ ...old, memory: { ...(old.memory ?? {}), ...patch } }));
  const setTodoCfg = (patch) => setS((old) => ({ ...old, todo: { ...old.todo, ...patch } }));
  const setLan = (patch) => setS((old) => ({ ...old, lan: { ...(old.lan ?? {}), ...patch } }));
  const setDevlog = (patch) => setS((old) => ({ ...old, devlog: { ...(old.devlog ?? {}), ...patch } }));
  const setNotify = (patch) => set({ notify: { ...s.notify, ...patch } });
  const mail = s.notify.email ?? {};
  const report = s.report ?? {};
  const llmReg = s.llm ?? {};
  const clip = s.clipboard ?? {};
  const mem = s.memory ?? {};
  const lan = s.lan ?? {};
  const todoCfg = s.todo ?? {};
  const recordCfg = s.record ?? {};
  const devlog = s.devlog ?? {};
  const sync = s.sync ?? {};

  /** 云同步配置 payload：AK/SK/WebDAV 密码缺键不动、填了覆盖、清空清除 */
  const buildSyncPayload = () => ({
    enabled: !!sync.enabled,
    provider: sync.provider || 'oss',
    region: sync.region || '',
    bucket: sync.bucket || '',
    prefix: sync.prefix || 'daymark',
    space_id: sync.space_id || 'default',
    webdav_url: sync.webdav_url || '',
    webdav_user: sync.webdav_user || '',
    modules: Array.isArray(sync.modules) ? sync.modules : undefined,
    image_pull_max_mb: sync.image_pull_max_mb ?? 20,
    auto_sync: !!sync.auto_sync,
    auto_sync_sec: sync.auto_sync_sec ?? 300,
    ...(sync.webdav_password ? { webdav_password: sync.webdav_password } : {}),
    ...(syncAk ? { access_key_id: syncAk } : syncAkDirty ? { access_key_id: null } : {}),
    ...(syncSk ? { access_key_secret: syncSk } : syncSkDirty ? { access_key_secret: null } : {}),
  });

  const syncAction = async (kind) => {
    setSyncBusy(kind);
    try {
      await api('POST', '/api/settings', { sync: buildSyncPayload() });
      setSyncAk(''); setSyncSk(''); setSyncAkDirty(false); setSyncSkDirty(false);
      const r = await api('POST', `/api/sync/${kind}`);
      message.success(r.queued === false ? (r.message || '已有任务在进行') :
        (kind === 'push' ? '已开始上传（可在下方看进度）' : '已开始拉取（可在下方看进度）'));
      setTimeout(loadSyncStatus, 600);
    } catch (e) { message.error(e.message); }
    setSyncBusy(null);
  };

  const doDiscover = async () => {
    setSyncBusy('discover');
    try {
      await api('POST', '/api/settings', { sync: buildSyncPayload() });
      const r = await api('POST', '/api/sync/discover', {});
      const spaces = r.spaces || [];
      if (!spaces.length) {
        message.info('云端还没有同步空间：保存配置后点「立即上传」即可创建');
      } else if (spaces.includes(sync.space_id)) {
        message.success(`本机空间「${sync.space_id}」在云端已存在，点「立即拉取」即可恢复笔记`);
      } else {
        modal.confirm({
          title: '发现云端空间',
          content: `云端已有：${spaces.join('、')}。加入「${spaces[0]}」？（会把该空间的笔记合并到本机）`,
          okText: '加入',
          onOk: () => {
            set({ sync: { ...sync, space_id: spaces[0], enabled: true } });
            message.success('已切换空间，保存设置后点「立即拉取」');
          },
        });
      }
    } catch (e) { message.error(e.message); }
    setSyncBusy(null);
  };

  const doCleanCloud = () => {
    let word = '';
    modal.confirm({
      title: '清空云端（危险操作）',
      content: (
        <div>
          <p style={{ marginTop: 0 }}>
            将删除云端本空间下的全部对象（快照与附件）。本机数据不受影响，但其他设备将拉不到任何内容，此操作不可恢复。
          </p>
          <Input placeholder="输入 daymark 确认" onChange={(e) => { word = e.target.value; }} />
        </div>
      ),
      okText: '清空云端',
      okButtonProps: { danger: true },
      onOk: async () => {
        if (word.trim() !== 'daymark') {
          message.error('确认词不正确，未执行');
          return Promise.reject(new Error('确认词不正确'));
        }
        try {
          const r = await api('POST', '/api/sync/clean-cloud', { confirm: 'daymark' });
          message.success(`已删除 ${r.deleted} 个云端对象`);
          loadSyncStatus();
        } catch (e) {
          message.error(e.message);
          return Promise.reject(e);
        }
      },
    });
  };

  /** 热键改动立即写库并热重载（无需再点「保存设置」） */
  const applyHotkeyChange = async (kind, patch) => {
    const payload = {};
    if (kind === 'app') {
      const next = { ...appCfg, ...patch };
      setAppCfg(next);
      payload.app = {
        hotkey_enabled: next.hotkey_enabled !== false,
        hotkey: next.hotkey || 'ctrl+alt+h',
        palette_hotkey_enabled: next.palette_hotkey_enabled !== false,
        palette_hotkey: next.palette_hotkey || 'ctrl+k',
        snip_hotkey_enabled: next.snip_hotkey_enabled !== false,
        snip_hotkey: next.snip_hotkey || 'ctrl+shift+s',
      };
    } else if (kind === 'report') {
      const base = s.report || {};
      const next = { ...base, ...patch };
      setS((old) => ({ ...old, report: { ...old.report, ...patch } }));
      payload.report = {
        hotkey_enabled: next.hotkey_enabled !== false,
        hotkey: next.hotkey || 'ctrl+alt+d',
      };
    } else if (kind === 'clipboard') {
      const base = s.clipboard || {};
      const next = { ...base, ...patch };
      setS((old) => ({ ...old, clipboard: { ...old.clipboard, ...patch } }));
      payload.clipboard = {
        hotkey_enabled: next.hotkey_enabled !== false,
        hotkey: next.hotkey || 'ctrl+alt+v',
      };
    } else if (kind === 'todo') {
      const base = s.todo || {};
      const next = { ...base, ...patch };
      setS((old) => ({ ...old, todo: { ...old.todo, ...patch } }));
      payload.todo = {
        hotkey_enabled: next.hotkey_enabled !== false,
        hotkey: next.hotkey || 'ctrl+alt+t',
      };
    } else if (kind === 'record') {
      const base = s.record || {};
      const next = { ...base, ...patch };
      setS((old) => ({ ...old, record: { ...old.record, ...patch } }));
      payload.record = {
        record_hotkey_enabled: next.record_hotkey_enabled !== false,
        record_hotkey: next.record_hotkey || 'ctrl+alt+r',
      };
    } else if (kind === 'ssh') {
      const base = s.ssh || {};
      const next = { ...base, ...patch };
      setS((old) => ({ ...old, ssh: { ...old.ssh, ...patch } }));
      payload.ssh = {
        quick_hotkey_enabled: next.quick_hotkey_enabled !== false,
        quick_hotkey: next.quick_hotkey || 'ctrl+alt+s',
      };
    } else if (kind === 'ip') {
      const base = s.ip || {};
      const next = { ...base, ...patch };
      setS((old) => ({ ...old, ip: { ...old.ip, ...patch } }));
      payload.ip = {
        hotkey_enabled: next.hotkey_enabled !== false,
        hotkey: next.hotkey || 'ctrl+alt+i',
      };
    } else if (kind === 'files') {
      const base = s.files || {};
      const next = { ...base, ...patch };
      setS((old) => ({ ...old, files: { ...old.files, ...patch } }));
      payload.files = {
        hotkey_enabled: next.hotkey_enabled !== false,
        hotkey: next.hotkey || 'ctrl+alt+f',
      };
    }
    try {
      setHotkeySaving(true);
      await api('POST', '/api/settings', payload);
      message.success('热键已保存并生效');
      onSaved?.();
      const d = await api('GET', '/api/settings').catch(() => null);
      if (d) {
        setAppCfg({
          hotkey_enabled: d.app?.hotkey_enabled !== false,
          hotkey: d.app?.hotkey || 'ctrl+alt+h',
          palette_hotkey_enabled: d.app?.palette_hotkey_enabled !== false,
          palette_hotkey: d.app?.palette_hotkey || 'ctrl+k',
          snip_hotkey_enabled: d.app?.snip_hotkey_enabled !== false,
          snip_hotkey: d.app?.snip_hotkey || 'ctrl+shift+s',
        });
        // 只把热键相关字段合并进 s 与 baseline（两边同口径）：保住用户在
        // 其它面板 pending 的修改与「有未保存修改」标记，别整域替换回填
        setS((old) => (old ? mergeHotkeyFields(old, d) : old));
        setBaseline((b) => {
          if (!b) return b;
          try {
            return { ...b, data: JSON.stringify(mergeHotkeyFields(JSON.parse(b.data), d)) };
          } catch {
            // baseline 快照解析不了就别动它——错的基线会让脏标记永久失真
            return b;
          }
        });
      }
    } catch (e) {
      message.error(e.message || '热键保存失败');
    } finally {
      setHotkeySaving(false);
    }
  };

  const rejectTooLarge = (bytes) => {
    message.warning(
      `图片 ${fmtMb(bytes)} 超过 ${MAX_AVATAR_MB}MB 限制，无法上传，请压缩到 ${MAX_AVATAR_MB}MB 以内后再试`,
    );
  };

  const applyAvatarResult = (r) => {
    const url = r?.profile?.avatar_url || '';
    setAvatarUrl(url);
    setS((old) => ({ ...old, profile: { ...(old.profile || {}), ...(r.profile || {}) } }));
    const fmt = r?.format ? String(r.format).toUpperCase() : '';
    const kb = r?.bytes != null ? Math.max(1, Math.round(r.bytes / 1024)) : null;
    message.success(fmt && kb ? `头像已更新（${fmt} · ${kb}KB）` : '头像已更新');
    onSaved?.();
  };

  /** 桌面端走原生选图 + 后端读文件；浏览器走隐藏 input */
  const startAvatarPick = async () => {
    const bridge = typeof window !== 'undefined' ? window.pywebview?.api : null;
    if (bridge?.pick_avatar_file && bridge?.upload_avatar_from_path) {
      setAvatarBusy(true);
      try {
        const path = await bridge.pick_avatar_file();
        if (!path) {
          setAvatarBusy(false);
          return; // 用户取消
        }
        const r = await bridge.upload_avatar_from_path(path);
        if (!r?.ok) {
          const err = r?.error || '上传失败';
          if (r?.size != null && r?.limit != null) rejectTooLarge(r.size);
          else message.error(err);
          setAvatarBusy(false);
          return;
        }
        applyAvatarResult(r);
      } catch (err) {
        message.error(err?.message || '上传失败');
      }
      setAvatarBusy(false);
      return;
    }
    avatarInputRef.current?.click();
  };

  const onPickAvatar = async (e) => {
    const file = e.target.files?.[0];
    e.target.value = '';
    if (!file) return;
    if (!/^image\//.test(file.type)) {
      message.warning('请选择图片文件（PNG / JPEG / WebP）');
      return;
    }
    if (file.size > MAX_AVATAR_MB * 1024 * 1024) {
      rejectTooLarge(file.size);
      return;
    }
    setAvatarBusy(true);
    try {
      const raw = await readImageAsDataURL(file);
      const image = await shrinkAvatar(raw, file.size > 200 * 1024);
      const r = await api('POST', '/api/profile/avatar', { image });
      if (!r?.ok && r?.error) {
        message.error(r.error);
        setAvatarBusy(false);
        return;
      }
      applyAvatarResult(r);
    } catch (err) {
      const text = String(err.message || '头像上传失败');
      const m = text.match(/(\d+(?:\.\d+)?)\s*MB/);
      if (/超过|20MB|图片过大/.test(text) && m) rejectTooLarge(parseFloat(m[1]) * 1024 * 1024);
      else message.error(text);
    }
    setAvatarBusy(false);
  };

  const removeAvatar = async () => {
    setAvatarBusy(true);
    try {
      const r = await api('DELETE', '/api/profile/avatar');
      setAvatarUrl('');
      setS((old) => ({ ...old, profile: { ...(old.profile || {}), name: old.profile?.name || '', avatar_url: '' } }));
      message.success('已移除头像');
      onSaved?.();
    } catch (err) {
      message.error(err.message || '移除失败');
    }
    setAvatarBusy(false);
  };

  const doSave = async () => {
    setSaving(true);
    try {
      await api('POST', '/api/settings', {
        notify: {
          toast: s.notify.toast,
          desktop_popup: s.notify.desktop_popup !== false,
          webhooks: s.notify.webhooks,
          email: {
            enabled: mail.enabled, host: mail.host, port: mail.port, ssl: mail.ssl,
            user: mail.user, from: mail.from, to: mail.to,
            // 密码三态（掩码约定）：不传 = 保持已存、null = 清除、非空 = 覆盖
            ...(mailPass ? { password: mailPass } : mailPassClear ? { password: null } : {}),
          },
        },
        retention_days: s.retention_days,
        profile: { name: name.trim() },
        autostart: !!s.autostart?.enabled,
        app: {
          hotkey_enabled: appCfg.hotkey_enabled !== false,
          hotkey: appCfg.hotkey || 'ctrl+alt+h',
          palette_hotkey_enabled: appCfg.palette_hotkey_enabled !== false,
          palette_hotkey: appCfg.palette_hotkey || 'ctrl+k',
        },
        clipboard: {
          enabled: clip.enabled !== false,
          hotkey_enabled: clip.hotkey_enabled !== false,
          hotkey: clip.hotkey || 'ctrl+alt+v',
          keep_days: clip.keep_days ?? 7,
        },
        lan: {
          ...(s.lan ?? {}),
          auto_start: !!lan.auto_start,
          device_name: (lan.device_name || '').trim(),
          inbox: (lan.inbox || '').trim(),
          port: Number(lan.port) || 45301,
        },
        memory: {
          screen_enabled: !!mem.screen_enabled,
          activity_enabled: !!mem.activity_enabled,
          paused: !!mem.paused,
          interval_sec: mem.interval_sec ?? 120,
          idle_skip: mem.idle_skip !== false,
          idle_timeout_sec: mem.idle_timeout_sec ?? 300,
          jpeg_quality: mem.jpeg_quality ?? 45,
          max_width: mem.max_width ?? 1680,
          dedupe_threshold: mem.dedupe_threshold ?? 4,
          ocr_enabled: mem.ocr_enabled !== false,
          ocr_game_skip: mem.ocr_game_skip !== false,
          capture_scope: mem.capture_scope,
          image_keep_days: mem.image_keep_days ?? 1,
          text_keep_days: mem.text_keep_days ?? 1,
          activity_interval_sec: mem.activity_interval_sec ?? 120,
          activity_keep_days: mem.activity_keep_days ?? 1,
          excluded_apps: mem.excluded_apps ?? [],
        },
        todo: {
          hotkey_enabled: todoCfg.hotkey_enabled !== false,
          hotkey: todoCfg.hotkey || 'ctrl+alt+t',
        },
        devlog: {
          enabled: devlog.enabled !== false,
          time: devlog.time || '18:00:00',
          auto_generate: !!devlog.auto_generate,
          draft_template: devlog.draft_template || '',
        },
        sync: buildSyncPayload(),
        llm: {
          connections: (llmReg.connections ?? []).map((c) => ({
            id: c.id,
            name: c.name || '',
            provider: c.provider || 'custom',
            base_url: c.base_url || '',
            model: c.model || '',
            models: c.models || [],
            thinking: c.thinking || 'auto',
            enabled: c.enabled !== false,
            // api_key 掩码约定：不传 = 保持已存 Key，null = 清除，非空 = 覆盖
            ...(c.api_key === null ? { api_key: null }
              : (c.api_key || '').trim() ? { api_key: c.api_key } : {}),
          })),
          default_id: llmReg.default_id || '',
        },
        report: {
          hotkey_enabled: report.hotkey_enabled !== false,
          hotkey: report.hotkey || 'ctrl+alt+d',
          daily_time: report.daily_time || '22:00',
          weekly_day: report.weekly_day ?? 5,
          weekly_time: report.weekly_time || '18:00',
          email_enabled: !!report.email_enabled,
          weekly_enabled: report.weekly_enabled !== false,
          weekly_template: report.weekly_template || '',
          monthly_enabled: report.monthly_enabled !== false,
          monthly_time: report.monthly_time || '09:00',
          monthly_template: report.monthly_template || '',
          quarterly_enabled: report.quarterly_enabled !== false,
          quarterly_time: report.quarterly_time || '09:00',
          quarterly_template: report.quarterly_template || '',
          annual_enabled: report.annual_enabled !== false,
          annual_time: report.annual_time || '09:00',
          annual_template: report.annual_template || '',
        },
        // GitHub 抓取提额 Token：掩码约定（不传 = 保持 / null = 清除 / 非空 = 覆盖）
        // auto_fetch / fetch_time 必须显式列出——这一段是手写清单，不在清单里的字段
        // 后端收不到（保存了也不生效）
        github: {
          ...(s.github ?? {}),
          token: ghTokenClear ? null : (ghToken.trim() || undefined),
          auto_fetch: s.github?.auto_fetch !== false,
          fetch_time: s.github?.fetch_time || '09:00',
        },
        ...(uiPass ? { ui_password: uiPass } : {}),
      });
      message.success('设置已保存');
      setMailPass(''); setMailPassClear(false); setUiPass('');
      setGhToken(''); setGhTokenClear(false);
      setSyncAk(''); setSyncSk(''); setSyncAkDirty(false); setSyncSkDirty(false);
      const d = await api('GET', '/api/settings');
      setS(d);
      setName(d.profile?.name || '');
      setAvatarUrl(d.profile?.avatar_url || '');
      setAppCfg({
        hotkey_enabled: d.app?.hotkey_enabled !== false,
        hotkey: d.app?.hotkey || 'ctrl+alt+h',
        palette_hotkey_enabled: d.app?.palette_hotkey_enabled !== false,
        palette_hotkey: d.app?.palette_hotkey || 'ctrl+k',
        snip_hotkey_enabled: d.app?.snip_hotkey_enabled !== false,
        snip_hotkey: d.app?.snip_hotkey || 'ctrl+shift+s',
      });
      setBaseline({
        data: JSON.stringify(d),
        name: d.profile?.name || '',
      });
      onSaved?.();
    } catch (e) { message.error(e.message); }
    setSaving(false);
  };
  saveRef.current = doSave;

  const clearPassword = async () => {
    try {
      await api('POST', '/api/settings', { ui_password: null });
      message.success('已清除访问密码');
      setS((old) => ({ ...old, ui_password_set: false }));
    } catch (e) { message.error(e.message); }
  };

  const doMove = async (target) => {
    if (!target) { message.warning('请先选择新的数据文件夹'); return; }
    setMoving(true);
    try {
      const r = await api('POST', '/api/data-dir/move', { target });
      setDataDir((d) => ({ ...d, data_dir: r.target, custom: r.target }));
      if (r.can_restart) {
        modal.success({
          title: '迁移完成',
          content: `数据已完整保存到：${r.target}（共 ${r.monitors} 个监控）。应用即将自动重启以启用新位置，请稍候…`,
          okText: '立即重启',
          onOk: () => { api('POST', '/api/app/restart', {}).catch(() => {}); },
        });
        setTimeout(() => { api('POST', '/api/app/restart', {}).catch(() => {}); }, 2500);
      } else {
        modal.success({
          title: '迁移完成',
          content: `数据已完整保存到：${r.target}。请手动重启服务后生效（旧目录数据保留作备份）。`,
        });
      }
    } catch (e) { message.error(e.message); }
    setMoving(false);
  };

  const pickFolder = async () => {
    try {
      const p = await window.pywebview.api.pick_folder();
      if (p) doMove(p);
    } catch { message.error('打开文件夹选择器失败'); }
  };

  const changeFolder = () => {
    if (!hasPicker) { setPickTarget(''); return; }
    pickFolder();
  };

  const downloadExport = async (format) => {
    setExporting(true);
    try {
      if (hasPicker) {
        // WebView2 里 <a download> 不会真正落盘：桌面端改为选目录 + 后端写文件
        const dir = await window.pywebview.api.pick_folder();
        if (!dir) return;  // 用户取消
        const r = await api('POST', '/api/export/save', { target_dir: dir, format });
        message.success(`已导出到 ${r.path}`);
        return;
      }
      const d = await api('GET', `/api/export?format=${format}`);
      const blob = new Blob([d.content], { type: d.content_type || 'text/plain;charset=utf-8' });
      const url = URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url;
      a.download = d.filename || `daymark-export.${format}`;
      document.body.appendChild(a);
      a.click();
      a.remove();
      URL.revokeObjectURL(url);
      message.success(`已导出 ${d.filename}`);
    } catch (e) {
      message.error(e.message);
    } finally {
      setExporting(false);
    }
  };

  /* 滑动确认到位后直接执行（滑块自身就是确认闸）；失败抛出让滑块弹回 */
  const runPurge = async () => {
    setPurging(true);
    try {
      const r = await api('POST', '/api/notes/blobs/purge', {});
      message.success(`已释放 ${fmtMb(r.bytes || 0)}`);
      loadOrphans();
    } catch (e) {
      message.error(e.message || '清理失败');
      throw e;
    } finally {
      setPurging(false);
    }
  };

  const panels = {
    profile: () => (
      <ProfilePanel
        name={name}
        setName={setName}
        avatarUrl={avatarUrl}
        avatarBusy={avatarBusy}
        avatarInputRef={avatarInputRef}
        startAvatarPick={startAvatarPick}
        onPickAvatar={onPickAvatar}
        removeAvatar={removeAvatar}
      />
    ),
    appearance: () => (
      <AppearancePanel
        themeMode={themeMode}
        onToggleTheme={onToggleTheme}
        autostart={s.autostart}
        set={set}
      />
    ),
    hotkeys: () => (
      <HotkeysPanel
        appCfg={appCfg}
        report={report}
        clip={clip}
        todoCfg={todoCfg}
        recordCfg={recordCfg}
        sshCfg={s.ssh ?? {}}
        ipCfg={s.ip ?? {}}
        filesCfg={s.files ?? {}}
        hotkeySaving={hotkeySaving}
        applyHotkeyChange={applyHotkeyChange}
      />
    ),
    daily: () => (
      <DailyPanel report={report} setReport={setReport} />
    ),
    devlog: () => (
      <DevlogPanel
        devlog={devlog}
        setDevlog={setDevlog}
      />
    ),
    reports: () => (
      <ReportsPanel
        report={report}
        setReport={setReport}
      />
    ),
    github: () => (
      <GithubSettingsPanel
        hasToken={!!s.github?.has_token}
        token={ghToken}
        onTokenChange={(value) => { setGhToken(value); setGhTokenClear(false); }}
        onTokenClear={() => { setGhToken(''); setGhTokenClear(true); }}
        onAuthorized={() => setS((prev) => (prev
          ? { ...prev, github: { ...(prev.github || {}), has_token: true } }
          : prev))}
        autoFetch={s.github?.auto_fetch}
        setAutoFetch={(value) => setS((prev) => (prev
          ? { ...prev, github: { ...(prev.github || {}), auto_fetch: value } }
          : prev))}
        fetchTime={s.github?.fetch_time}
        setFetchTime={(value) => setS((prev) => (prev
          ? { ...prev, github: { ...(prev.github || {}), fetch_time: value } }
          : prev))}
      />
    ),
    llm: () => (
      <LlmPanel
        llm={llmReg}
        setLlm={setLlmReg}
        providers={providers}
        onConnRemoved={clearConnRefs}
      />
    ),
    notify: () => (
      <NotifyPanel
        notify={s.notify}
        setNotify={setNotify}
        mailPass={mailPass}
        passClear={mailPassClear}
      />
    ),
    mail: () => (
      <MailPanel
        mail={mail}
        setMail={setMail}
        mailPass={mailPass}
        passClear={mailPassClear}
        onPassChange={(v) => { setMailPass(v); setMailPassClear(false); }}
        onPassClear={() => { setMailPass(''); setMailPassClear(true); }}
      />
    ),
    clipboard: () => (
      <ClipboardPanel
        clip={clip}
        setClip={setClip}
      />
    ),
    memory: () => (
      <MemoryPanel mem={mem} setMem={setMem} />
    ),
    lan: () => (
      <LanPanel lan={lan} setLan={setLan} />
    ),
    data: () => (
      <DataPanel
        dataDir={dataDir}
        changeFolder={changeFolder}
        moving={moving}
        exporting={exporting}
        downloadExport={downloadExport}
        retentionDays={s.retention_days}
        set={set}
        orphans={orphans}
        purging={purging}
        doPurge={runPurge}
        fmtMb={fmtMb}
      />
    ),
    sync: () => (
      <SyncPanel
        sync={sync}
        set={set}
        syncAk={syncAk}
        setSyncAk={setSyncAk}
        setSyncAkDirty={setSyncAkDirty}
        syncSk={syncSk}
        setSyncSk={setSyncSk}
        setSyncSkDirty={setSyncSkDirty}
        syncBusy={syncBusy}
        syncAction={syncAction}
        doDiscover={doDiscover}
        doCleanCloud={doCleanCloud}
        syncStatus={syncStatus}
      />
    ),
    security: () => (
      <SecurityPanel
        uiPasswordSet={s.ui_password_set}
        uiPass={uiPass}
        setUiPass={setUiPass}
        clearPassword={clearPassword}
      />
    ),
  };

  return (
    <div className="settings-page settings-v2">
      <div className="settings-layout">
        <aside className="settings-nav" aria-label="设置分类">
          <div className="settings-nav-brand">
            <span className="settings-nav-title">设置</span>
          </div>

          <div className="settings-nav-search">
            <SearchInput
              size="small"
              aria-label="搜索设置分类"
              placeholder="搜索设置…"
              value={sectionQuery}
              onChange={(event) => setSectionQuery(event.target.value)}
              onKeyDown={(e) => {
                if (e.key === 'Escape' && sectionQuery) {
                  e.stopPropagation();
                  setSectionQuery('');
                }
              }}
            />
          </div>

          {!sectionQuery.trim() && (
            <button
              type="button"
              className={`settings-identity-card${section === 'profile' ? ' active' : ''}`}
              onClick={() => setSection('profile')}
              title="编辑头像与用户名"
            >
              <span className={`sic-avatar${avatarUrl ? ' has-img' : ''}`}>
                {avatarUrl
                  ? <img src={avatarUrl} alt="" />
                  : (name || profile?.name || '本')[0].toUpperCase()}
              </span>
              <span className="sic-meta">
                <b>{name || profile?.name || '本地用户'}</b>
                <span>个人资料 · 本机存储</span>
              </span>
            </button>
          )}

          <div className="settings-nav-scroll">
            {visibleGroups.map((group) => (
              <div key={group.label} className="settings-nav-group">
                <div className="sng-label">{group.label}</div>
                {group.items.map((sec) => (
                  <button
                    key={sec.key}
                    type="button"
                    className={`settings-nav-item${section === sec.key ? ' active' : ''}`}
                    onClick={() => setSection(sec.key)}
                    aria-current={section === sec.key ? 'page' : undefined}
                    title={sec.desc}
                  >
                    <span className="sni-ico">{sec.icon}</span>
                    <span className="sni-text">
                      <span className="sni-label">{sec.label}</span>
                    </span>
                    {navStatus[sec.key] && (
                      <span
                        className={`sni-dot is-${navStatus[sec.key]}`}
                        title={navStatus[sec.key] === 'warn' ? '已启用但尚未完成配置' : '已配置或已启用'}
                        aria-hidden="true"
                      />
                    )}
                  </button>
                ))}
              </div>
            ))}
            {visibleGroups.length === 0 && (
              <div className="settings-nav-empty">没有匹配的设置分类</div>
            )}
          </div>
        </aside>

        <section className="settings-stage">
          <header className="settings-stage-head">
            <div className="ssh-crumbs">
              {activeMeta.groupLabel && activeMeta.groupLabel !== activeMeta.item?.label && (
                <>
                  <span className="ssh-group">{activeMeta.groupLabel}</span>
                  <span className="ssh-sep">/</span>
                </>
              )}
              <h1 className="ssh-title">{activeMeta.item?.label || '设置'}</h1>
            </div>
            {activeMeta.item?.desc && (
              <p className="ssh-desc">{activeMeta.item.desc}</p>
            )}
          </header>

          <div className="settings-main" key={section}>
            <div className="settings-content-col">
              {panels[section]()}
            </div>
          </div>

          <footer className={`settings-foot${dirty ? ' is-dirty' : ''}`}>
            <span className="settings-foot-note">
              {dirty ? (
                <span className="settings-dirty">
                  <i className="dirty-dot" aria-hidden="true" />
                  有未保存的更改
                </span>
              ) : (
                <span className="settings-foot-hint">所有数据保存在本机 · 快捷键 Ctrl+S 保存</span>
              )}
            </span>
            <div className="settings-foot-acts">
              {dirty && (
                <Button onClick={doDiscard} disabled={saving}>
                  放弃更改
                </Button>
              )}
              <Button
                type="primary"
                icon={<SaveOutlined />}
                onClick={doSave}
                loading={saving}
                disabled={!dirty && !saving}
              >
                保存设置
              </Button>
            </div>
          </footer>
        </section>
      </div>

      <Modal
        open={!!pickTarget} onCancel={() => setPickTarget(null)} width={520}
        title="更换数据文件夹"
        footer={
          <Space>
            <Button onClick={() => setPickTarget(null)}>取消</Button>
            <Button type="primary" loading={moving} onClick={() => doMove(pickTarget)}>迁移并保存</Button>
          </Space>
        }
      >
        <div className="sf-note" style={{ marginTop: 0 }}>
          当前运行在浏览器模式，无法打开系统文件夹选择器；请粘贴目标文件夹的完整路径。
          使用桌面端可直接选择文件夹。
        </div>
        <Input placeholder="如 D:\\VigilData" value={pickTarget} onChange={(e) => setPickTarget(e.target.value)} />
      </Modal>
    </div>
  );
}
