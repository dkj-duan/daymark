import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  App as AntApp, Button, Input, Modal, Space,
} from 'antd';
import { SaveOutlined, SearchOutlined, SettingOutlined } from '@ant-design/icons';
import { api } from '../lib/api.js';
import { PageLoadingDeferred } from '../lib/ui.jsx';
import PageHead from '../components/PageHead.jsx';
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
import { SshAiPanel, NotesAiPanel, NovelAiPanel, GithubAiPanel, FilesAiPanel, TranslateAiPanel, AutoAiPanel } from './settings/panels/AiScenePanel.jsx';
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
    if (!query) return SECTION_GROUPS;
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

  if (!s) return <PageLoadingDeferred minHeight={200} />;

  const set = (patch) => setS((old) => ({ ...old, ...patch }));
  const setApp = (patch) => setAppCfg((old) => ({ ...old, ...patch }));
  const setMail = (patch) => setS((old) => ({ ...old, notify: { ...old.notify, email: { ...old.notify.email, ...patch } } }));
  const setReport = (patch) => setS((old) => ({ ...old, report: { ...old.report, ...patch } }));
  /** 报告提示词侧（report.llm） */
  /** LLM 连接注册表（llm 域）：多厂商多 key + 全局调用参数 */
  const setLlmReg = (patch) => setS((old) => ({ ...old, llm: { ...(old.llm ?? {}), ...patch } }));
  /** 删除模型连接后联动清空各场景对它的引用（ai.<scene>.connection_id /
      review_connection_id 与 report.llm.connection_id）：不清的话保存时后端
      会按「连接不存在」拦下——整单回滚，用户改什么设置都保存不了（死锁）。 */
  const clearConnRefs = (connId) => setS((old) => {
    if (!old || !connId) return old;
    const ai = {};
    for (const [key, sc] of Object.entries(old.ai ?? {})) {
      if (!sc || typeof sc !== 'object') { ai[key] = sc; continue; }
      const next = { ...sc };
      if (next.connection_id === connId) next.connection_id = '';
      if (next.review_connection_id === connId) next.review_connection_id = '';
      ai[key] = next;
    }
    const rl = old.report?.llm;
    const report = rl && typeof rl === 'object' && rl.connection_id === connId
      ? { ...old.report, llm: { ...rl, connection_id: '' } }
      : old.report;
    return { ...old, ai, report };
  });
  const setScene = (scene) => (patch) => setS((old) => ({
    ...old,
    ai: { ...(old.ai ?? {}), [scene]: { ...(old.ai?.[scene] ?? {}), ...patch } },
  }));
  const setClip = (patch) => setS((old) => ({ ...old, clipboard: { ...old.clipboard, ...patch } }));
  const setMem = (patch) => setS((old) => ({ ...old, memory: { ...(old.memory ?? {}), ...patch } }));
  const setTodoCfg = (patch) => setS((old) => ({ ...old, todo: { ...old.todo, ...patch } }));
  const setLan = (patch) => setS((old) => ({ ...old, lan: { ...(old.lan ?? {}), ...patch } }));
  const setDevlog = (patch) => setS((old) => ({ ...old, devlog: { ...(old.devlog ?? {}), ...patch } }));
  const setNotify = (patch) => set({ notify: { ...s.notify, ...patch } });
  const mail = s.notify.email ?? {};
  const report = s.report ?? {};
  const reportLlm = report.llm ?? {};
  const llmReg = s.llm ?? {};
  const clip = s.clipboard ?? {};
  const mem = s.memory ?? {};
  const lan = s.lan ?? {};
  const todoCfg = s.todo ?? {};
  const recordCfg = s.record ?? {};
  const devlog = s.devlog ?? {};
  const sync = s.sync ?? {};

  /** 云同步配置 payload：AK/SK 缺键不动、填了覆盖、清空清除 */
  const buildSyncPayload = () => ({
    enabled: !!sync.enabled,
    provider: sync.provider || 'oss',
    region: sync.region || '',
    bucket: sync.bucket || '',
    prefix: sync.prefix || 'daymark',
    space_id: sync.space_id || 'default',
    image_pull_max_mb: sync.image_pull_max_mb ?? 20,
    auto_sync: !!sync.auto_sync,
    auto_sync_sec: sync.auto_sync_sec ?? 300,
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
          prompt: devlog.prompt || '',
          examples: devlog.examples || '',
          llm: devlog.llm || {},
        },
        sync: buildSyncPayload(),
        llm: {
          connections: (llmReg.connections ?? []).map((c) => ({
            id: c.id,
            name: c.name || '',
            provider: c.provider || 'custom',
            base_url: c.base_url || '',
            model: c.model || '',
            thinking: c.thinking || 'auto',
            enabled: c.enabled !== false,
            // api_key 掩码约定：不传 = 保持已存 Key，null = 清除，非空 = 覆盖
            ...(c.api_key === null ? { api_key: null }
              : (c.api_key || '').trim() ? { api_key: c.api_key } : {}),
          })),
          default_id: llmReg.default_id || '',
          temperature: llmReg.temperature ?? 0.3,
          max_tokens: llmReg.max_tokens ?? 4096,
          timeout_sec: llmReg.timeout_sec ?? 60,
          // 会话上下文预算：0 = 不压缩（带会话记忆的 AI 链都读这两个值）
          max_context: llmReg.max_context ?? 0,
          compress_at: llmReg.compress_at ?? 0,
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
          llm_by_kind: report.llm_by_kind || {},
          llm: {
            enabled: !!reportLlm.enabled,
            connection_id: reportLlm.connection_id || '',
            persona_role: reportLlm.persona_role || '',
            persona_audience: reportLlm.persona_audience || '',
            persona_style: reportLlm.persona_style || '',
            system_extra: reportLlm.system_extra || '',
            examples: reportLlm.examples || '',
            segmented: !!reportLlm.segmented,
          },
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
        ai: {
          /* 注意：这里是手写字段清单，**新增场景字段必须同时加进来**，
             否则前端根本不发给后端（保存后一看还是旧值/0）。
             所以每层都先 ...spread 已加载的设置，再把需要收敛默认值的字段显式写出
             ——以后新增字段即使忘了写，也会随 spread 一起带上。 */
          ssh: {
            ...(s.ai?.ssh ?? {}),
            connection_id: s.ai?.ssh?.connection_id || '',
            model: s.ai?.ssh?.model || '',
            system_extra: s.ai?.ssh?.system_extra || '',
            temperature: s.ai?.ssh?.temperature ?? -1,
            max_tokens: s.ai?.ssh?.max_tokens ?? 4000,
            screen_kb: s.ai?.ssh?.screen_kb ?? 32,
          },
          notes: {
            ...(s.ai?.notes ?? {}),
            connection_id: s.ai?.notes?.connection_id || '',
            model: s.ai?.notes?.model || '',
            system_extra: s.ai?.notes?.system_extra || '',
            temperature: s.ai?.notes?.temperature ?? -1,
            max_tokens: s.ai?.notes?.max_tokens ?? 4000,
          },
          novel: {
            ...(s.ai?.novel ?? {}),
            connection_id: s.ai?.novel?.connection_id || '',
            model: s.ai?.novel?.model || '',
            system_extra: s.ai?.novel?.system_extra || '',
            temperature: s.ai?.novel?.temperature ?? -1,
            max_tokens: s.ai?.novel?.max_tokens ?? 16000,
            review_connection_id: s.ai?.novel?.review_connection_id || '',
            review_model: s.ai?.novel?.review_model || '',
            thinking: s.ai?.novel?.thinking || 'auto',
            review_thinking: s.ai?.novel?.review_thinking || 'auto',
            loop_rounds: s.ai?.novel?.loop_rounds ?? 3,
            review_extra: s.ai?.novel?.review_extra || '',
            auto_polish: s.ai?.novel?.auto_polish !== false,
            tools_enabled: s.ai?.novel?.tools_enabled !== false,
            // 智能体调用上限（0 = 用内置值）
            tool_calls: s.ai?.novel?.tool_calls ?? 0,
            tool_turns: s.ai?.novel?.tool_turns ?? 0,
            max_actions: s.ai?.novel?.max_actions ?? 0,
            max_cheap_actions: s.ai?.novel?.max_cheap_actions ?? 0,
            stage_per_turn: s.ai?.novel?.stage_per_turn ?? 0,
          },
          github: {
            ...(s.ai?.github ?? {}),
            connection_id: s.ai?.github?.connection_id || '',
            model: s.ai?.github?.model || '',
            system_extra: s.ai?.github?.system_extra || '',
            temperature: s.ai?.github?.temperature ?? -1,
            max_tokens: s.ai?.github?.max_tokens ?? 4000,
          },
          files: {
            ...(s.ai?.files ?? {}),
            connection_id: s.ai?.files?.connection_id || '',
            model: s.ai?.files?.model || '',
            system_extra: s.ai?.files?.system_extra || '',
            temperature: s.ai?.files?.temperature ?? -1,
            max_tokens: s.ai?.files?.max_tokens ?? 2000,
          },
          translate: {
            ...(s.ai?.translate ?? {}),
            connection_id: s.ai?.translate?.connection_id || '',
            model: s.ai?.translate?.model || '',
            system_extra: s.ai?.translate?.system_extra || '',
            temperature: s.ai?.translate?.temperature ?? -1,
            max_tokens: s.ai?.translate?.max_tokens ?? 4000,
            target_lang: s.ai?.translate?.target_lang || 'auto',
          },
          auto: {
            ...(s.ai?.auto ?? {}),
            connection_id: s.ai?.auto?.connection_id || '',
            model: s.ai?.auto?.model || '',
            system_extra: s.ai?.auto?.system_extra || '',
            temperature: s.ai?.auto?.temperature ?? -1,
            max_tokens: s.ai?.auto?.max_tokens ?? 4000,
            // 超时与各道上限：0 = 引擎内置值
            timeout_sec: s.ai?.auto?.timeout_sec ?? 0,
            tool_calls: s.ai?.auto?.tool_calls ?? 0,
            tool_turns: s.ai?.auto?.tool_turns ?? 0,
            flow_turns: s.ai?.auto?.flow_turns ?? 0,
            max_repairs: s.ai?.auto?.max_repairs ?? 0,
            max_nodes: s.ai?.auto?.max_nodes ?? 0,
            max_edges: s.ai?.auto?.max_edges ?? 0,
          },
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
        legacyLlm={reportLlm}
        connections={llmReg.connections ?? []}
      />
    ),
    reports: () => (
      <ReportsPanel
        report={report}
        setReport={setReport}
        connections={llmReg.connections ?? []}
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
    'ai-ssh': () => (
      <SshAiPanel
        scene={s.ai?.ssh ?? {}}
        setScene={setScene('ssh')}
        connections={llmReg.connections ?? []}
      />
    ),
    'ai-notes': () => (
      <NotesAiPanel
        scene={s.ai?.notes ?? {}}
        setScene={setScene('notes')}
        connections={llmReg.connections ?? []}
      />
    ),
    'ai-novel': () => (
      <NovelAiPanel
        scene={s.ai?.novel ?? {}}
        setScene={setScene('novel')}
        connections={llmReg.connections ?? []}
      />
    ),
    'ai-github': () => (
      <GithubAiPanel
        scene={s.ai?.github ?? {}}
        setScene={setScene('github')}
        connections={llmReg.connections ?? []}
        hasToken={!!s.github?.has_token}
        token={ghToken}
        onTokenChange={(v) => { setGhToken(v); setGhTokenClear(false); }}
        onTokenClear={() => { setGhToken(''); setGhTokenClear(true); }}
        autoFetch={s.github?.auto_fetch}
        setAutoFetch={(v) => setS((prev) => (prev
          ? { ...prev, github: { ...(prev.github || {}), auto_fetch: v } }
          : prev))}
        fetchTime={s.github?.fetch_time}
        setFetchTime={(v) => setS((prev) => (prev
          ? { ...prev, github: { ...(prev.github || {}), fetch_time: v } }
          : prev))}
        onAuthorized={() => setS((prev) => (prev
          ? { ...prev, github: { ...(prev.github || {}), has_token: true } }
          : prev))}
      />
    ),
    'ai-files': () => (
      <FilesAiPanel
        scene={s.ai?.files ?? {}}
        setScene={setScene('files')}
        connections={llmReg.connections ?? []}
      />
    ),
    'ai-translate': () => (
      <TranslateAiPanel
        scene={s.ai?.translate ?? {}}
        setScene={setScene('translate')}
        connections={llmReg.connections ?? []}
      />
    ),
    'ai-auto': () => (
      <AutoAiPanel
        scene={s.ai?.auto ?? {}}
        setScene={setScene('auto')}
        connections={llmReg.connections ?? []}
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
    <div className="settings-page">
      <PageHead
        icon={<SettingOutlined />}
        title="设置"
        sub="按分组找设置项 · 所有数据保存在本机，不会上传"
        acts={(
          <>
            {dirty && <span className="settings-dirty">● 有未保存修改</span>}
            <Button
              type="primary"
              icon={<SaveOutlined />}
              onClick={doSave}
              loading={saving}
              disabled={!dirty && !saving}
            >
              保存设置
            </Button>
          </>
        )}
      />

      <div className="settings-layout">
        <nav className="settings-nav" aria-label="设置分类">
          <div className="settings-nav-search">
            <Input
              allowClear
              prefix={<SearchOutlined />}
              aria-label="搜索设置分类"
              placeholder="搜索设置…"
              value={sectionQuery}
              onChange={(event) => setSectionQuery(event.target.value)}
            />
          </div>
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
                >
                  <span className="sni-ico">{sec.icon}</span>
                  <span className="sni-text">
                    <span className="sni-label">{sec.label}</span>
                    <span className="sni-desc">{sec.desc}</span>
                  </span>
                </button>
              ))}
            </div>
          ))}
          {visibleGroups.length === 0 && (
            <div className="settings-nav-empty">没有匹配的设置分类</div>
          )}
        </nav>

        <div className="settings-main page-enter" key={section}>
          {panels[section]()}
        </div>
      </div>

      {/* 保存入口只有页头那一个：页头常驻（只有 .settings-main 滚动），
          底部再浮一条同名 primary 只是重复（2026-10 统一） */}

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
