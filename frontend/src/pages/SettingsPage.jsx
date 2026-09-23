import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  App as AntApp, Button, Input, InputNumber, Modal, Progress, Select,
  Space, Switch, TimePicker, Tooltip,
} from 'antd';
import dayjs from 'dayjs';
import {
  BellOutlined, BookOutlined, BulbOutlined, CloudDownloadOutlined, CloudServerOutlined,
  CloudUploadOutlined, DatabaseOutlined, DeleteOutlined, EditOutlined, FolderOpenOutlined,
  LockOutlined, MailOutlined, RobotOutlined, SaveOutlined, SnippetsOutlined,
  ThunderboltOutlined, UploadOutlined, UserOutlined,
} from '@ant-design/icons';
import { api } from '../api.js';
import { PageLoading } from '../ui.jsx';
import HotkeyInput from '../HotkeyInput.jsx';

const WEBHOOK_TYPES = [
  { value: 'generic', label: '通用 JSON' },
  { value: 'dingtalk', label: '钉钉' },
  { value: 'feishu', label: '飞书' },
  { value: 'wecom', label: '企业微信' },
  { value: 'discord', label: 'Discord' },
  { value: 'slack', label: 'Slack' },
];

const WEEKDAY_OPTIONS = [
  { value: 0, label: '周一' }, { value: 1, label: '周二' }, { value: 2, label: '周三' },
  { value: 3, label: '周四' }, { value: 4, label: '周五' }, { value: 5, label: '周六' },
  { value: 6, label: '周日' },
];

/* 设置分类：先分四大组，组内再细分小类；左侧导航按组渲染 */
const SECTION_GROUPS = [
  { label: '通用', items: [
    { key: 'profile', label: '个人资料', icon: <UserOutlined />, desc: '头像与用户名' },
    { key: 'appearance', label: '外观与启动', icon: <BulbOutlined />, desc: '黑夜模式、开机自启动' },
    { key: 'hotkeys', label: '全局热键', icon: <ThunderboltOutlined />, desc: '主面板与快捷小窗' },
  ]},
  { label: '记录', items: [
    { key: 'report', label: '日报 / 周报', icon: <EditOutlined />, desc: '定时生成与周报模板' },
    { key: 'llm', label: 'AI 润色', icon: <RobotOutlined />, desc: '模型厂商、接口与密钥' },
    { key: 'devlog', label: '开发日志', icon: <BookOutlined />, desc: '到点提醒与自动草稿' },
    { key: 'clipboard', label: '剪贴板', icon: <SnippetsOutlined />, desc: '监听与历史保留' },
  ]},
  { label: '通知', items: [
    { key: 'notify', label: '通知渠道', icon: <BellOutlined />, desc: '桌面提醒弹窗与 Webhook' },
    { key: 'mail', label: '邮件', icon: <MailOutlined />, desc: 'SMTP 发件配置' },
  ]},
  { label: '数据', items: [
    { key: 'sync', label: '云同步', icon: <CloudServerOutlined />, desc: 'OSS 多设备手动同步' },
    { key: 'data', label: '存储与备份', icon: <DatabaseOutlined />, desc: '数据文件夹、导出与清理' },
    { key: 'security', label: '安全', icon: <LockOutlined />, desc: '访问密码' },
  ]},
];
const SECTIONS = SECTION_GROUPS.flatMap((g) => g.items);

/* 标签在上、控件在下 —— 比左标签更适合复杂表单 */
function Field({ label, hint, children, wide }) {
  return (
    <div className={`set-field${wide ? ' wide' : ''}`}>
      <div className="sf-label">{label}</div>
      {hint && <div className="sf-hint">{hint}</div>}
      <div className="sf-control">{children}</div>
    </div>
  );
}

function FieldSwitch({ checked, onChange, disabled, note }) {
  return (
    <div className="sf-switch-row">
      <Switch checked={checked} onChange={onChange} disabled={disabled} />
      {note && <span className="sf-switch-note">{note}</span>}
    </div>
  );
}

function PanelHead({ icon, color, title, desc }) {
  return (
    <div className="set-panel-head">
      <span className={`ico ${color}`}>{icon}</span>
      <div>
        <div className="set-panel-title">{title}</div>
        <div className="set-panel-desc">{desc}</div>
      </div>
    </div>
  );
}

/* 合并后的分区内再用小标题切块，避免多个话题混成一张长列表 */
function GroupHead({ title, desc }) {
  return (
    <div className="set-group">
      <div className="sg-title">{title}</div>
      {desc && <div className="sg-desc">{desc}</div>}
    </div>
  );
}

function HotkeyRow({ label, hint, enabled, combo, defaultCombo, onEnabled, onCombo, width = 280, busy }) {
  return (
    <div className="hotkey-row">
      <div className="hotkey-row-label">
        <div className="hotkey-row-title">{label}</div>
        {hint && <div className="hotkey-row-hint">{hint}</div>}
      </div>
      <div className="hotkey-row-ctrl">
        <Switch
          size="small"
          checked={enabled !== false}
          disabled={busy}
          onChange={(v) => onEnabled(!!v)}
        />
        <HotkeyInput
          value={combo ?? defaultCombo}
          onChange={(v) => onCombo(v || defaultCombo)}
          disabled={enabled === false || busy}
          width={width}
        />
        {busy && <span style={{ fontSize: 12, color: 'var(--text3)' }}>保存中…</span>}
      </div>
    </div>
  );
}

export default function SettingsPage({
  profile, onSaved, themeMode = 'light', onToggleTheme, initialSection = null,
}) {
  const { message, modal } = AntApp.useApp();
  const [s, setS] = useState(null);
  const [baseline, setBaseline] = useState(null);
  const [section, setSection] = useState(() => {
    const keys = new Set(SECTIONS.map((x) => x.key));
    return keys.has(initialSection) ? initialSection : 'profile';
  });

  /* 深链/切分类后把当前项滚进导航可视区（分组变多后可能折叠在下面） */
  useEffect(() => {
    document.querySelector('.settings-nav-item.active')
      ?.scrollIntoView({ block: 'nearest' });
  }, [section]);
  const [mailPass, setMailPass] = useState('');
  const [uiPass, setUiPass] = useState('');
  const [llmKey, setLlmKey] = useState('');
  const [llmKeyDirty, setLlmKeyDirty] = useState(false);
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
  });
  const [avatarUrl, setAvatarUrl] = useState('');
  const [avatarBusy, setAvatarBusy] = useState(false);
  const avatarInputRef = useRef(null);
  const [tpl, setTpl] = useState('');
  const [providers, setProviders] = useState([]);
  const [testing, setTesting] = useState(false);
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
    if (initialSection) setSection(initialSection);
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
      });
      setTpl(d.report?.weekly_template || '');
      setBaseline({
        data: JSON.stringify(d),
        name: d.profile?.name || '',
        tpl: d.report?.weekly_template || '',
      });
    }).catch((e) => message.error(e.message));
    api('GET', '/api/data-dir').then(setDataDir).catch(() => {});
    api('GET', '/api/report/llm/providers').then((d) => setProviders(d.providers)).catch(() => {});
  }, [message]);

  const dirty = useMemo(() => {
    if (!s || !baseline) return false;
    return JSON.stringify(s) !== baseline.data
      || name !== baseline.name
      || tpl !== baseline.tpl
      || !!mailPass || !!uiPass || llmKeyDirty
      || syncAkDirty || syncSkDirty;
  }, [s, baseline, name, tpl, mailPass, uiPass, llmKey, llmKeyDirty, syncAkDirty, syncSkDirty]);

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

  useEffect(() => {
    if (!dirty) return;
    const onBefore = (e) => { e.preventDefault(); e.returnValue = ''; };
    window.addEventListener('beforeunload', onBefore);
    return () => window.removeEventListener('beforeunload', onBefore);
  }, [dirty]);

  if (!s) return <PageLoading minHeight={200} />;

  const set = (patch) => setS((old) => ({ ...old, ...patch }));
  const setApp = (patch) => setAppCfg((old) => ({ ...old, ...patch }));
  const setMail = (patch) => setS((old) => ({ ...old, notify: { ...old.notify, email: { ...old.notify.email, ...patch } } }));
  const setReport = (patch) => setS((old) => ({ ...old, report: { ...old.report, ...patch } }));
  const setLlm = (patch) => setS((old) => ({ ...old, report: { ...old.report, llm: { ...(old.report.llm ?? {}), ...patch } } }));
  const setClip = (patch) => setS((old) => ({ ...old, clipboard: { ...old.clipboard, ...patch } }));
  const setTodoCfg = (patch) => setS((old) => ({ ...old, todo: { ...old.todo, ...patch } }));
  const setDevlog = (patch) => setS((old) => ({ ...old, devlog: { ...(old.devlog ?? {}), ...patch } }));
  const mail = s.notify.email ?? {};
  const report = s.report ?? {};
  const llm = report.llm ?? {};
  const clip = s.clipboard ?? {};
  const todoCfg = s.todo ?? {};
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
        });
        setS((old) => ({
          ...old,
          report: d.report ?? old.report,
          clipboard: d.clipboard ?? old.clipboard,
          todo: d.todo ?? old.todo,
          app: d.app ?? old.app,
        }));
        setBaseline((b) => (b ? {
          ...b,
          data: JSON.stringify({
            ...d,
            report: d.report,
            clipboard: d.clipboard,
            todo: d.todo,
            app: d.app,
          }),
        } : b));
      }
    } catch (e) {
      message.error(e.message || '热键保存失败');
    } finally {
      setHotkeySaving(false);
    }
  };

  const readImageAsDataURL = (file) => new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(String(reader.result || ''));
    reader.onerror = () => reject(new Error('读取图片失败'));
    reader.readAsDataURL(file);
  });

  const shrinkAvatar = (dataUrl, preferWebp = false) => new Promise((resolve) => {
    const img = new Image();
    img.onload = () => {
      try {
        const side = Math.min(img.width, img.height);
        const canvas = document.createElement('canvas');
        canvas.width = 256; canvas.height = 256;
        const ctx = canvas.getContext('2d');
        const left = (img.width - side) / 2;
        const top = (img.height - side) / 2;
        ctx.drawImage(img, left, top, side, side, 0, 0, 256, 256);
        const png = canvas.toDataURL('image/png');
        if (!preferWebp) { resolve(png); return; }
        try {
          const webp = canvas.toDataURL('image/webp', 0.85);
          if (webp && webp.startsWith('data:image/webp') && webp.length < png.length) {
            resolve(webp);
            return;
          }
        } catch { /* 浏览器不支持 webp 时回落 PNG */ }
        resolve(png);
      } catch {
        resolve(dataUrl);
      }
    };
    img.onerror = () => resolve(dataUrl);
    img.src = dataUrl;
  });

  const MAX_AVATAR_MB = 20;
  const fmtMb = (bytes) => {
    if (bytes >= 1024 * 1024) return `${(bytes / (1024 * 1024)).toFixed(1)}MB`;
    return `${Math.max(1, Math.round(bytes / 1024))}KB`;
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

  const applyPreset = (id) => {
    const p = providers.find((x) => x.id === id);
    if (!p) { setLlm({ provider: id }); return; }
    setLlm({ provider: p.id, base_url: p.base_url, model: p.model });
    setLlmKey('');
    setLlmKeyDirty(true);
    if (p.base_url) message.info(`已填入${p.label}接口信息，请填写该厂商的 API Key`);
  };

  const testLlm = async () => {
    setTesting(true);
    try {
      const body = { base_url: llm.base_url, model: llm.model };
      if (llmKey) body.api_key = llmKey;
      const r = await api('POST', '/api/report/llm/test', body);
      if (r.ok) message.success(`连接成功 · 模型回复：${r.reply}`);
      else message.error(`连接失败：${r.error}`);
    } catch (e) { message.error(e.message); }
    setTesting(false);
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
            ...(mailPass ? { password: mailPass } : {}),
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
        todo: {
          hotkey_enabled: todoCfg.hotkey_enabled !== false,
          hotkey: todoCfg.hotkey || 'ctrl+alt+t',
        },
        devlog: {
          enabled: devlog.enabled !== false,
          time: devlog.time || '18:00:00',
          auto_generate: !!devlog.auto_generate,
          prompt: devlog.prompt || '',
        },
        sync: buildSyncPayload(),
        report: {
          hotkey_enabled: report.hotkey_enabled !== false,
          hotkey: report.hotkey || 'ctrl+alt+d',
          daily_time: report.daily_time || '22:00',
          weekly_day: report.weekly_day ?? 5,
          weekly_time: report.weekly_time || '18:00',
          email_enabled: !!report.email_enabled,
          weekly_template: tpl,
          llm: {
            enabled: !!llm.enabled,
            provider: llm.provider || 'custom',
            base_url: llm.base_url || '', model: llm.model || '',
            persona_role: llm.persona_role || '',
            persona_audience: llm.persona_audience || '',
            persona_style: llm.persona_style || '',
            system_extra: llm.system_extra || '',
            examples: llm.examples || '',
            temperature: llm.temperature ?? 0.3,
            max_tokens: llm.max_tokens ?? 4096,
            timeout_sec: llm.timeout_sec ?? 30,
            segmented: !!llm.segmented,
            ...(llmKey ? { api_key: llmKey }
              : llmKeyDirty ? { api_key: null } : {}),
          },
        },
        ...(uiPass ? { ui_password: uiPass } : {}),
      });
      message.success('设置已保存');
      setMailPass(''); setUiPass(''); setLlmKey(''); setLlmKeyDirty(false);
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
      });
      setTpl(d.report?.weekly_template || '');
      setBaseline({
        data: JSON.stringify(d),
        name: d.profile?.name || '',
        tpl: d.report?.weekly_template || '',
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

  const renderProfile = () => (
    <div className="set-panel card">
      <PanelHead icon={<UserOutlined />} color="ico-blue" title="个人资料" desc="头像与用户名，只保存在本机" />
      <div className="set-grid">
        <Field label="头像" hint="仅保存在本机，展示于侧栏与登录卡片" wide>
          <div className="profile-avatar-row">
            <div className={`profile-avatar${avatarUrl ? ' has-img' : ''}`}>
              {avatarUrl ? (
                <img src={avatarUrl} alt="头像" />
              ) : (
                <span>{(name || '本')[0].toUpperCase()}</span>
              )}
            </div>
            <div className="profile-avatar-actions">
              <Button
                icon={<UploadOutlined />}
                loading={avatarBusy}
                onClick={startAvatarPick}
              >
                上传头像
              </Button>
              {avatarUrl && (
                <Button danger icon={<DeleteOutlined />} loading={avatarBusy} onClick={removeAvatar}>
                  移除
                </Button>
              )}
              <div className="sf-hint" style={{ marginTop: 6 }}>
                支持 PNG / JPEG / WebP，最大 20MB；超限会提示且不会上传。过大图片自动转 WebP
              </div>
            </div>
            <input
              ref={avatarInputRef}
              type="file"
              accept="image/png,image/jpeg,image/webp,image/gif"
              style={{ display: 'none' }}
              onChange={onPickAvatar}
            />
          </div>
        </Field>
        <Field label="用户名" hint="显示在首页问候语与侧边栏">
          <Input placeholder="怎么称呼你？" value={name} onChange={(e) => setName(e.target.value)} maxLength={30} allowClear />
        </Field>
      </div>
    </div>
  );

  const renderAppearance = () => (
    <div className="set-panel card">
      <PanelHead icon={<BulbOutlined />} color="ico-blue" title="外观与启动" desc="界面主题与系统自启行为" />
      <div className="set-grid">
        <Field label="黑夜模式" hint="深色界面；也可在顶栏灯泡按钮一键切换">
          <FieldSwitch
            checked={themeMode === 'dark'}
            onChange={(v) => onToggleTheme?.(v === true ? 'dark' : 'light')}
            note={themeMode === 'dark' ? '当前：黑夜' : '当前：纯白浅色'}
          />
        </Field>
        <Field label="开机自启动" hint="登录 Windows 后自动启动并打开项目主窗口" wide>
          <FieldSwitch
            checked={!!s.autostart?.enabled}
            disabled={s.autostart?.supported === false}
            onChange={(v) => set({ autostart: { ...(s.autostart ?? {}), enabled: v } })}
            note={s.autostart?.supported === false ? '仅 Windows 支持' : '推荐开启，开机即可进入工作台'}
          />
        </Field>
      </div>
    </div>
  );

  const renderHotkeys = () => (
    <div className="set-panel card">
      <PanelHead icon={<ThunderboltOutlined />} color="ico-green" title="全局热键" desc="任意界面唤起主面板、命令面板与各功能小窗" />
      <div className="set-grid">
        <div className="set-field wide">
          <div className="hotkey-list">
            <HotkeyRow
              label="呼出主面板"
              hint="任意界面显示/置顶日迹主窗口（默认 Ctrl+Alt+H）"
              enabled={appCfg.hotkey_enabled}
              combo={appCfg.hotkey}
              defaultCombo="ctrl+alt+h"
              busy={hotkeySaving}
              onEnabled={(v) => applyHotkeyChange('app', { hotkey_enabled: v })}
              onCombo={(v) => applyHotkeyChange('app', { hotkey: v })}
            />
            <HotkeyRow
              label="命令面板"
              hint="搜索待办/日报/剪贴板并快速跳转（默认 Ctrl+K，窗口内与全局均生效）"
              enabled={appCfg.palette_hotkey_enabled !== false}
              combo={appCfg.palette_hotkey || 'ctrl+k'}
              defaultCombo="ctrl+k"
              busy={hotkeySaving}
              onEnabled={(v) => applyHotkeyChange('app', { palette_hotkey_enabled: v })}
              onCombo={(v) => applyHotkeyChange('app', { palette_hotkey: v })}
            />
            <HotkeyRow
              label="日报速记"
              hint="召唤速记小窗，随手记录今天做了什么"
              enabled={report.hotkey_enabled}
              combo={report.hotkey}
              defaultCombo="ctrl+alt+d"
              busy={hotkeySaving}
              onEnabled={(v) => applyHotkeyChange('report', { hotkey_enabled: v })}
              onCombo={(v) => applyHotkeyChange('report', { hotkey: v })}
            />
            <HotkeyRow
              label="剪贴板历史"
              hint="呼出剪贴板小窗，点击条目即复制"
              enabled={clip.hotkey_enabled}
              combo={clip.hotkey}
              defaultCombo="ctrl+alt+v"
              busy={hotkeySaving}
              onEnabled={(v) => applyHotkeyChange('clipboard', { hotkey_enabled: v })}
              onCombo={(v) => applyHotkeyChange('clipboard', { hotkey: v })}
            />
            <HotkeyRow
              label="今日待办"
              hint="呼出待办小窗，快速记录与勾选"
              enabled={todoCfg.hotkey_enabled}
              combo={todoCfg.hotkey}
              defaultCombo="ctrl+alt+t"
              busy={hotkeySaving}
              onEnabled={(v) => applyHotkeyChange('todo', { hotkey_enabled: v })}
              onCombo={(v) => applyHotkeyChange('todo', { hotkey: v })}
            />
          </div>
          <div className="sf-note">
            支持组合键 / 单键 / 双击修饰键。改动后立即保存并生效，无需点击「保存设置」，重启桌面端也会保留；小窗需在桌面端运行。
          </div>
        </div>
      </div>
    </div>
  );

  const renderReport = () => (
    <div className="set-panel card">
      <PanelHead icon={<EditOutlined />} color="ico-purple" title="日报 / 周报" desc="定时生成与周报模板" />
      <div className="set-grid">
        <Field label="生成日报" hint="每天到点自动汇总当日记录">
          <Space size={8} wrap>
            <span className="sf-unit">每天</span>
            <Input style={{ width: 90 }} placeholder="22:00" value={report.daily_time ?? '22:00'} onChange={(e) => setReport({ daily_time: e.target.value })} />
            <span className="sf-unit">生成</span>
          </Space>
        </Field>
        <Field label="生成周报" hint="按所选星期汇总本周记录">
          <Space size={8} wrap>
            <span className="sf-unit">每</span>
            <Select
              style={{ width: 100 }} value={report.weekly_day ?? 5}
              options={WEEKDAY_OPTIONS}
              onChange={(v) => setReport({ weekly_day: v })}
            />
            <Input style={{ width: 90 }} placeholder="18:00" value={report.weekly_time ?? '18:00'} onChange={(e) => setReport({ weekly_time: e.target.value })} />
          </Space>
        </Field>
        <Field label="邮件推送" hint="生成后自动发送（SMTP 配置见「邮件」分类）">
          <FieldSwitch checked={!!report.email_enabled} onChange={(v) => setReport({ email_enabled: v })} />
        </Field>

        <GroupHead title="周报模板" desc="留空则使用默认结构" />
        <Field
          label="模板内容"
          hint="占位符：{{range}} 周期 · {{overview}} 概览 · {{days}} 每日明细 · {{monitor}} 监控概况"
          wide
        >
          <Input.TextArea
            rows={7}
            className="tpl-textarea"
            value={tpl}
            onChange={(e) => setTpl(e.target.value)}
            placeholder={'# 工作周报 · {{range}}\n\n**概览**：{{overview}}\n\n{{days}}\n\n{{monitor}}'}
          />
        </Field>
      </div>
    </div>
  );

  const renderLlm = () => (
    <div className="set-panel card">
      <PanelHead icon={<RobotOutlined />} color="ico-purple" title="AI 润色" desc="OpenAI 兼容协议；调用失败自动回落模板" />
      <div className="set-grid">
        <Field label="启用润色" hint="生成日报/周报时用大模型改写措辞">
          <Space size={12} wrap>
            <Switch checked={!!llm.enabled} onChange={(v) => setLlm({ enabled: v })} />
            <Button onClick={testLlm} loading={testing} disabled={!llm.enabled}>测试连接</Button>
          </Space>
        </Field>
        <Field label="模型厂商" hint="切换厂商会自动填入接口地址与模型名">
          <Select
            style={{ width: 220, maxWidth: '100%' }} value={llm.provider || 'custom'}
            options={providers.map((p) => ({ value: p.id, label: p.label }))}
            onChange={applyPreset}
          />
        </Field>
        <Field label="接口地址" hint="填写该厂商的 API Key 后点「保存设置」生效" wide>
          <Input placeholder="https://api.example.com/v1" value={llm.base_url ?? ''} onChange={(e) => setLlm({ base_url: e.target.value })} />
        </Field>
        <Field label="模型名">
          <Input placeholder="模型 ID" value={llm.model ?? ''} onChange={(e) => setLlm({ model: e.target.value })} />
        </Field>
        <Field label="API Key" hint={llm.has_key ? '已保存密钥，留空表示不修改' : '密钥仅保存在本机 SQLite'}>
          <Input.Password
            placeholder={llm.has_key ? '已设置，留空不改' : 'sk-...'}
            value={llmKey}
            onChange={(e) => { setLlmKey(e.target.value); setLlmKeyDirty(!!e.target.value); }}
          />
        </Field>
        <Field label="作者角色" hint="写进 system，例如：后端工程师 / 产品经理">
          <Input placeholder="后端工程师" maxLength={80} value={llm.persona_role ?? ''} onChange={(e) => setLlm({ persona_role: e.target.value })} />
        </Field>
        <Field label="汇报对象" hint="写进 system，例如：技术负责人 / 部门主管">
          <Input placeholder="技术负责人" maxLength={80} value={llm.persona_audience ?? ''} onChange={(e) => setLlm({ persona_audience: e.target.value })} />
        </Field>
        <Field label="文风要求" hint="例如：简报体、少形容词、每条带结果" wide>
          <Input placeholder="简报体：结论先行，少形容词，每条带结果" maxLength={200} value={llm.persona_style ?? ''} onChange={(e) => setLlm({ persona_style: e.target.value })} />
        </Field>
        <Field label="自定义附加要求" hint="追加到 system 末尾（在硬约束之前）" wide>
          <Input.TextArea rows={3} className="tpl-textarea" maxLength={2000} value={llm.system_extra ?? ''} onChange={(e) => setLlm({ system_extra: e.target.value })} placeholder="例如：风险单独成节；不要 emoji" />
        </Field>
        <Field label="Few-shot 参考样例" hint="粘贴 1 篇你觉得好的周报，模型会对照结构与语气学（不照抄事实）" wide>
          <Input.TextArea rows={5} className="tpl-textarea" maxLength={8000} value={llm.examples ?? ''} onChange={(e) => setLlm({ examples: e.target.value })} placeholder={'# 工作周报 · 2026-01-05 ~ 2026-01-11\n\n**概览**：…\n\n## 2026-01-06 周二\n- **项目**：…'} />
        </Field>
        <Field label="温度" hint="0 更稳、1 更活；报告建议 0.2～0.4">
          <Space size={8} wrap>
            <InputNumber min={0} max={1.5} step={0.1} value={llm.temperature ?? 0.3} onChange={(v) => setLlm({ temperature: v ?? 0.3 })} />
            <span style={{ fontSize: 12, color: 'var(--text3)' }}>0 ~ 1.5</span>
          </Space>
        </Field>
        <Field label="Max Tokens" hint="单次回复上限">
          <InputNumber min={256} max={16000} step={256} value={llm.max_tokens ?? 4096} onChange={(v) => setLlm({ max_tokens: v ?? 4096 })} />
        </Field>
        <Field label="超时（秒）" hint="超时自动回落模板">
          <InputNumber min={5} max={120} value={llm.timeout_sec ?? 30} onChange={(v) => setLlm({ timeout_sec: v ?? 30 })} />
        </Field>
        <Field label="周报分段润色" hint="按 ## 章节分块润色，单段失败保留原文，更稳">
          <FieldSwitch checked={!!llm.segmented} onChange={(v) => setLlm({ segmented: v })} />
        </Field>
      </div>
    </div>
  );

  const renderDevlog = () => (
    <div className="set-panel card">
      <PanelHead icon={<BookOutlined />} color="ico-green" title="开发日志" desc="按天成文的长篇日志，与日报的短记录分开存放" />
      <div className="set-grid">
        <Field label="到点提醒" hint="到点检查当天日志，没写就发一条提醒（走「通知渠道」里的配置）">
          <Space size={10} wrap>
            <FieldSwitch checked={devlog.enabled !== false} onChange={(v) => setDevlog({ enabled: v })} />
            <TimePicker
              allowClear={false}
              format="HH:mm:ss"
              value={dayjs(devlog.time || '18:00:00', 'HH:mm:ss')}
              onChange={(v) => v && setDevlog({ time: v.format('HH:mm:ss') })}
            />
          </Space>
        </Field>
        <Field label="自动写草稿" hint="提醒时若当天为空，先用当日记录生成一版再提醒你">
          <FieldSwitch checked={!!devlog.auto_generate} onChange={(v) => setDevlog({ auto_generate: v })} />
        </Field>
        <Field
          label="AI 总结模板"
          hint={`留空即用默认模板。占位符：${(devlog.placeholders || []).map((p) => `${p.key}（${p.desc}）`).join(' · ')}`}
          wide
        >
          <div className="devlog-tpl">
            <Input.TextArea
              rows={5}
              className="tpl-textarea"
              value={devlog.prompt ?? ''}
              placeholder={devlog.default_prompt ?? ''}
              onChange={(e) => setDevlog({ prompt: e.target.value })}
            />
            <Space size={8} wrap>
              <Button size="small" disabled={!devlog.prompt} onClick={() => setDevlog({ prompt: '' })}>
                清空回落默认
              </Button>
              <Button size="small" onClick={() => setDevlog({ prompt: devlog.default_prompt || '' })}>
                把默认模板填入编辑
              </Button>
            </Space>
            <div className="devlog-hard">
              <span className="dh-label">固定追加的硬约束（不可改）</span>
              {devlog.hard_rule}
            </div>
          </div>
        </Field>
      </div>
    </div>
  );

  const renderNotify = () => (
    <div className="set-panel card">
      <PanelHead icon={<BellOutlined />} color="ico-orange" title="通知渠道" desc="桌面提醒弹窗与 Webhook 推送" />
      <div className="set-grid">
        <Field label="桌面提醒弹窗" hint="待办到点、开发日志、监控异常时在桌面右上角弹出提醒卡片，10 秒自动消失，点击可跳到对应页面（默认开启）" wide>
          <FieldSwitch checked={s.notify.desktop_popup !== false} onChange={(v) => set({ notify: { ...s.notify, desktop_popup: v } })} />
        </Field>
        <div className="set-field wide">
          <div className="sf-note">
            待办的到点提醒走以上渠道：重复任务（每天 / 每周 / 工作日 / 每月）完成时自动滚动到下一次；待办本身的增删改在「待办」页面完成。
          </div>
        </div>

        <GroupHead title="Webhook" desc="支持钉钉 / 飞书 / 企业微信 / Discord / Slack" />
        <div className="set-field wide">
          <div className="webhook-list">
            {(s.notify.webhooks ?? []).map((w, idx) => (
              <div key={idx} className="webhook-row">
                <Select
                  value={w.type}
                  style={{ width: 120, flex: 'none' }}
                  options={WEBHOOK_TYPES}
                  onChange={(v) => set({ notify: { ...s.notify, webhooks: s.notify.webhooks.map((x, i) => i === idx ? { ...x, type: v } : x) } })}
                />
                <Input
                  style={{ flex: 1, minWidth: 180 }}
                  placeholder="Webhook 地址"
                  value={w.url}
                  onChange={(e) => set({ notify: { ...s.notify, webhooks: s.notify.webhooks.map((x, i) => i === idx ? { ...x, url: e.target.value } : x) } })}
                />
                <Switch size="small" checked={w.enabled !== false}
                  onChange={(v) => set({ notify: { ...s.notify, webhooks: s.notify.webhooks.map((x, i) => i === idx ? { ...x, enabled: v } : x) } })} />
                <Tooltip title="删除">
                  <Button type="text" size="small" danger icon={<DeleteOutlined />}
                    aria-label="删除 Webhook"
                    onClick={() => set({ notify: { ...s.notify, webhooks: s.notify.webhooks.filter((_, i) => i !== idx) } })} />
                </Tooltip>
              </div>
            ))}
            <Button size="small" onClick={() => set({ notify: { ...s.notify, webhooks: [...(s.notify.webhooks ?? []), { type: 'generic', url: '', enabled: true }] } })}>
              ＋ 添加 Webhook
            </Button>
          </div>
        </div>
      </div>
    </div>
  );

  const renderMail = () => (
    <div className="set-panel card">
      <PanelHead icon={<MailOutlined />} color="ico-orange" title="邮件（SMTP）" desc="异常告警与日报/周报推送共用这一套配置" />
      <div className="set-grid">
        <Field label="启用邮件" wide>
          <FieldSwitch checked={!!mail.enabled} onChange={(v) => setMail({ enabled: v })} />
        </Field>
        <Field label="SMTP 服务器">
          <Input placeholder="smtp.example.com" value={mail.host} onChange={(e) => setMail({ host: e.target.value })} />
        </Field>
        <Field label="端口">
          <InputNumber min={1} max={65535} placeholder="465" value={mail.port ?? 465} onChange={(v) => setMail({ port: v })} />
        </Field>
        <Field label="账号">
          <Input placeholder="user@example.com" value={mail.user} onChange={(e) => setMail({ user: e.target.value })} />
        </Field>
        <Field label="密码 / 授权码" hint={mail.has_password ? '已保存，留空不修改' : '仅保存在本机'}>
          <Input.Password placeholder={mail.has_password ? '已设置，留空不改' : '授权码'} value={mailPass} onChange={(e) => setMailPass(e.target.value)} />
        </Field>
        <Field label="收件人" hint="多个地址用逗号分隔" wide>
          <Input placeholder="a@x.com, b@x.com" value={mail.to} onChange={(e) => setMail({ to: e.target.value })} />
        </Field>
      </div>
    </div>
  );

  const renderClipboard = () => (
    <div className="set-panel card">
      <PanelHead icon={<SnippetsOutlined />} color="ico-blue" title="剪贴板历史" desc="自动记录复制过的内容（热键见「全局热键」）" />
      <div className="set-grid">
        <Field label="监听剪贴板" hint="桌面模式下自动记录复制过的文字 / 图片 / 文件（仅本机存储）" wide>
          <FieldSwitch
            checked={clip.enabled !== false}
            onChange={(v) => setClip({ enabled: v })}
            note="文件与视频只记录路径，不复制内容；复制的内容（含密码）保留 7 天，注意隐私"
          />
        </Field>
        <Field label="历史保留" hint="超过天数的非置顶记录连同图片副本自动清理">
          <Space size={8} wrap>
            <span className="sf-unit">保留</span>
            <InputNumber
              min={1} max={90} style={{ width: 90 }}
              value={clip.keep_days ?? 7}
              onChange={(v) => setClip({ keep_days: v })}
            />
            <span className="sf-unit">天</span>
          </Space>
        </Field>
        <div className="set-field wide">
          <div className="sf-note">
            浏览器模式不监听，历史页面仍可查看与复制；置顶的条目不会被自动清理，清空历史请在「剪贴板」页面右上角操作。
          </div>
        </div>
      </div>
    </div>
  );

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

  const renderData = () => (
    <div className="set-panel card">
      <PanelHead icon={<DatabaseOutlined />} color="ico-cyan" title="存储与备份" desc="数据文件夹、导出归档与历史清理" />
      <div className="set-grid">
        <Field label="数据文件夹" hint="SQLite 单文件，可整目录备份或迁移到其他磁盘" wide>
          <div className="path-row">
            <code className="path-code">{dataDir?.data_dir || '…'}</code>
            <Button icon={<FolderOpenOutlined />} onClick={changeFolder} loading={moving}>更换文件夹</Button>
          </div>
          <div className="sf-note">
            迁移会把全部数据完整复制到新文件夹并校验；旧目录保留作备份。桌面端校验通过后会自动重启生效。
          </div>
        </Field>

        <Field label="导出归档" hint="点击后先选择保存文件夹，日报、周报、待办、监听配置会导出为 daymark-export-日期 文件" wide>
          <Space wrap>
            <Button loading={exporting} onClick={() => downloadExport('json')}>
              导出 JSON
            </Button>
            <Button loading={exporting} onClick={() => downloadExport('md')}>
              导出 Markdown 摘要
            </Button>
          </Space>
          <div className="sf-note">
            JSON 含完整业务数据（密钥已脱敏）；Markdown 按日汇总工作记录与待办，便于人工归档。
            桌面端由本机直接写入所选文件夹；浏览器模式走下载，同一天重复导出会覆盖同名文件。
          </div>
        </Field>

        <Field label="心跳保留" hint="网站/端口监控历史超期自动清理">
          <Space size={8}>
            <InputNumber min={1} max={3650} value={s.retention_days} onChange={(v) => set({ retention_days: v })} />
            <span className="sf-unit">天</span>
          </Space>
        </Field>

        <Field label="本机附件回收" hint="笔记或附件删掉后，本机磁盘上没人引用的图片/视频不会自动消失" wide>
          <Space wrap>
            <Button disabled={!orphans.count} loading={purging} onClick={() => modal.confirm({
              title: orphans.count ? `清理 ${orphans.count} 个未引用附件？` : '没有需要清理的附件',
              content: `只删本机磁盘上已无笔记引用的附件文件（约 ${fmtMb(orphans.bytes)}）。`
                + '云端对象与其他设备不受影响；同一附件若之后从别的设备同步回来，会重新下载。',
              okText: '清理',
              cancelText: '取消',
              onOk: async () => {
                setPurging(true);
                try {
                  const r = await api('POST', '/api/notes/blobs/purge', {});
                  message.success(`已释放 ${fmtMb(r.bytes || 0)}`);
                  loadOrphans();
                } catch (e) { message.error(e.message); } finally { setPurging(false); }
              },
            })}>清理未引用附件</Button>
            <span className="sf-unit">
              {orphans.count ? `${orphans.count} 个 · ${fmtMb(orphans.bytes)}` : '没有未引用的附件'}
            </span>
          </Space>
          <div className="sf-note">
            回收只在本机执行，点一次清一次；正在被笔记引用的附件不会被删。
          </div>
        </Field>
      </div>
    </div>
  );

  const renderSync = () => (
    <div className="set-panel card">
      <PanelHead icon={<CloudServerOutlined />} color="ico-cyan" title="云同步（多设备）" desc="笔记与附件存到你自己的阿里云 OSS 桶，日迹官方不经手数据" />
      <div className="set-grid">
        <Field label="启用云同步" hint="同一空间的多台设备互相同步笔记；换新电脑填好密钥点「检测云端空间」即可一键恢复" wide>
          <div className="sf-switch-row">
            <Switch checked={!!sync.enabled} onChange={(v) => set({ sync: { ...sync, enabled: v } })} />
            <span className="sf-switch-note">
              推送与拉取都手动：改完笔记点「立即上传」，别的电脑点「立即拉取」拿最新。
              小图（≤{sync.image_pull_max_mb ?? 20}MB）拉取时自动补，视频在笔记里手动点「拉取」才下载，省下行流量。
              也可以在笔记页顶栏的「云同步」角标上直接上传 / 拉取。
            </span>
          </div>
        </Field>
        <Field label="阿里云 OSS 配置" hint="建议用 RAM 子账号 AccessKey，只授予 daymark/<空间>/* 前缀的读写权限，别用主账号 AK" wide>
          <Space wrap size={8}>
            <Input style={{ width: 180 }} placeholder="Region：oss-cn-hangzhou"
                   value={sync.region || ''} onChange={(e) => set({ sync: { ...sync, region: e.target.value } })} />
            <Input style={{ width: 190 }} placeholder="Bucket 名称"
                   value={sync.bucket || ''} onChange={(e) => set({ sync: { ...sync, bucket: e.target.value } })} />
            <Input style={{ width: 150 }} placeholder="空间 ID（默认 default）"
                   value={sync.space_id || ''} onChange={(e) => set({ sync: { ...sync, space_id: e.target.value } })} />
          </Space>
          <div style={{ marginTop: 8 }}>
            <Space wrap size={8}>
              <Input.Password style={{ width: 230 }} autoComplete="new-password"
                              placeholder={sync.has_ak ? 'AccessKeyId 已保存，留空不改' : 'AccessKeyId'}
                              value={syncAk}
                              onChange={(e) => { setSyncAk(e.target.value); setSyncAkDirty(true); }} />
              <Input.Password style={{ width: 230 }} autoComplete="new-password"
                              placeholder={sync.has_sk ? 'AccessKeySecret 已保存，留空不改' : 'AccessKeySecret'}
                              value={syncSk}
                              onChange={(e) => { setSyncSk(e.target.value); setSyncSkDirty(true); }} />
            </Space>
          </div>
        </Field>
        <Field label="同步操作" wide>
          <Space wrap size={8}>
            <Button icon={<CloudUploadOutlined />} loading={syncBusy === 'push'} onClick={() => syncAction('push')}>立即上传</Button>
            <Button icon={<CloudDownloadOutlined />} loading={syncBusy === 'pull'} onClick={() => syncAction('pull')}>立即拉取</Button>
            <Button icon={<CloudServerOutlined />} loading={syncBusy === 'discover'} onClick={doDiscover}>检测云端空间</Button>
            <Button danger disabled={!syncStatus?.configured} onClick={doCleanCloud}>清空云端…</Button>
          </Space>
          {syncStatus?.progress?.status === 'running' && (
            <div style={{ marginTop: 10 }}>
              <Progress percent={syncStatus.progress.percent || 0} size="small"
                        status="active"
                        format={(p) => `${p}%`} />
              <div className="sf-note">
                {syncStatus.progress.kind === 'upload' ? '上传' : syncStatus.progress.kind === 'download' ? '下载' : '同步'}
                {' · '}{syncStatus.progress.phase}{' · '}{syncStatus.progress.message}
              </div>
            </div>
          )}
          <div className="sf-note">
            {syncStatus?.configured
              ? `设备 ${syncStatus.device_id} · 最近上传 ${syncStatus.last_push_at ? dayjs(syncStatus.last_push_at).format('MM-DD HH:mm') : '从未'} · 最近拉取 ${syncStatus.last_pull_at ? dayjs(syncStatus.last_pull_at).format('MM-DD HH:mm') : '从未'}`
              : '还没有配置云存储。凭证只保存在本机，云请求全部由后端发起。'}
            {syncStatus?.last_error && (
              <span style={{ color: 'var(--red)' }}>　上次错误：{syncStatus.last_error}</span>)}
          </div>
          <div className="sf-note">
            安全建议：RAM 子账号最小授权；OSS 控制台配一条「7 天未完成分片自动清理」的生命周期规则（未完成分片会一直计费）；
            清空云端是危险操作，每周自动备份在数据目录 backups/ 里留有 4 份兜底。
          </div>
        </Field>
      </div>
    </div>
  );

  const renderSecurity = () => (
    <div className="set-panel card">
      <PanelHead icon={<LockOutlined />} color="ico-red" title="安全" desc="访问密码与会话" />
      <div className="set-grid">
        <GroupHead title="访问密码" desc="PBKDF2 校验 + Cookie 会话；重启服务后需重新登录" />
        <div className="set-field wide">
          <div className="sf-control">
            <Input.Password
              style={{ width: 260, maxWidth: '100%' }}
              placeholder={s.ui_password_set ? '已设置，输入新密码修改' : '未设置'}
              value={uiPass}
              onChange={(e) => setUiPass(e.target.value)}
            />
            {s.ui_password_set && <Button danger onClick={clearPassword}>清除密码</Button>}
          </div>
          <div className="sf-note">
            所有记录与设置只保存在本机，不会上传云端；但邮箱授权码与 API Key 在本地 SQLite 中是明文，请勿把数据目录提交到公开仓库。
          </div>
        </div>
      </div>
    </div>
  );

  const panels = {
    profile: renderProfile,
    appearance: renderAppearance,
    hotkeys: renderHotkeys,
    report: renderReport,
    llm: renderLlm,
    devlog: renderDevlog,
    clipboard: renderClipboard,
    notify: renderNotify,
    mail: renderMail,
    sync: renderSync,
    data: renderData,
    security: renderSecurity,
  };

  return (
    <div className="settings-page">
      <div className="settings-top">
        <div>
          <div className="page-title" style={{ margin: 0 }}>设置</div>
          <div className="settings-top-sub">所有数据保存在本机，不会上传</div>
        </div>
        <div className="settings-top-actions">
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
        </div>
      </div>

      <div className="settings-layout">
        <nav className="settings-nav" aria-label="设置分类">
          {SECTION_GROUPS.map((group) => (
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
        </nav>

        <div className="settings-main page-enter" key={section}>
          {panels[section]()}
        </div>
      </div>

      {dirty && (
        <div className="settings-savebar" role="region" aria-label="保存栏">
          <span className="settings-dirty">● 有未保存修改</span>
          <Button type="primary" icon={<SaveOutlined />} onClick={doSave} loading={saving}>保存设置</Button>
        </div>
      )}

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
        <div style={{ fontSize: 12.5, color: 'var(--text3)', marginBottom: 10 }}>
          当前运行在浏览器模式，无法打开系统文件夹选择器；请粘贴目标文件夹的完整路径。
          使用桌面端可直接选择文件夹。
        </div>
        <Input placeholder="如 D:\\VigilData" value={pickTarget} onChange={(e) => setPickTarget(e.target.value)} />
      </Modal>
    </div>
  );
}
