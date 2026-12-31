import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { App as AntApp } from 'antd';
import {
  AimOutlined, ApiOutlined, AudioOutlined, BellOutlined, BookOutlined, BulbOutlined,
  CalendarOutlined, CameraOutlined, CheckSquareOutlined, CloudSyncOutlined, CloudUploadOutlined,
  CodeOutlined, CopyOutlined, DiffOutlined, EditOutlined, FilePdfOutlined, FileTextOutlined,
  FolderOpenOutlined, FundProjectionScreenOutlined, GithubOutlined, GlobalOutlined,
  HistoryOutlined, HomeOutlined, HourglassOutlined, InboxOutlined, KeyOutlined, LockOutlined,
  MobileOutlined, PictureOutlined, PlusOutlined, ProfileOutlined, QrcodeOutlined,
  RadarChartOutlined, RobotOutlined, RocketOutlined, SearchOutlined, ShareAltOutlined, SnippetsOutlined,
  ThunderboltOutlined, VideoCameraAddOutlined, VideoCameraOutlined, WifiOutlined,
} from '@ant-design/icons';
import { api } from '../lib/api.js';
import { openUpdateModal } from '../lib/updaterStore.js';
import { Hi, searchSnippet, dueShort } from '../lib/search.jsx';
import { kindLabel } from '../lib/reportPeriod.js';
import { fmtBytes, rowType, TYPE_GLYPH } from '../pages/upload/constants.jsx';

const TYPE_LABEL = {
  action: '操作', quick: '速记', todo: '待办', entry: '日报', devlog: '开发日志', report: '报告归档',
  project: '项目', monitor: '站点', clip: '剪贴板', note: '笔记', file: '文件',
  local_file: '本机文件', auto_task: '自动化',
  frame: '屏幕记忆', port: '本机端口',
  trending: '热榜', inbox: '收件箱', ssh: 'SSH', countdown: '倒数日',
  proxy_rule: '抓包规则', proxy_session: '抓包归档', password: '密码库',
  global_chat: 'AI 对话',
};
const CLIP_KIND_LABEL = { text: '文本', image: '图片', files: '文件', video: '视频' };

const ACTIONS = [
  { id: 'go-home', title: '打开首页', sub: '工作台', icon: <HomeOutlined />, href: '#/' },
  { id: 'go-closeout', title: '今日收尾', sub: '整理今天的素材并保存日报', icon: <CheckSquareOutlined />, href: '#/?closeout=1' },
  { id: 'go-daily', title: '打开日报', sub: '随手记与 Git', icon: <EditOutlined />, href: '#/daily' },
  { id: 'go-notes', title: '打开笔记', sub: '图文记录 · 跨设备同步', icon: <FileTextOutlined />, href: '#/notes' },
  { id: 'go-inbox', title: '打开统一收件箱', sub: '整理截图、剪贴板与速记', icon: <InboxOutlined />, href: '#/inbox' },
  { id: 'go-media-tasks', title: '打开后台任务中心', sub: '音频、视频和 PDF 的进度与结果', icon: <ProfileOutlined />, href: '#/media-tasks' },
  { id: 'go-devlog', title: '打开开发日志', sub: '按天写长文与自动总结', icon: <BookOutlined />, href: '#/devlog' },
  { id: 'go-generate', title: '打开报告', sub: '周报 / 月报 / 季报 / 年报', icon: <FundProjectionScreenOutlined />, href: '#/reports' },
  { id: 'go-todo', title: '打开待办', sub: '任务管理', icon: <CheckSquareOutlined />, href: '#/todo' },
  { id: 'go-clipboard', title: '打开剪贴板', sub: '历史与置顶', icon: <SnippetsOutlined />, href: '#/clipboard' },
  { id: 'go-images', title: '打开图片处理', sub: '压缩 / 变换 / 水印 / 合并', icon: <PictureOutlined />, href: '#/images' },
  { id: 'go-videos', title: '打开视频处理', sub: '压缩 / 裁剪 / 转码 / GIF', icon: <VideoCameraOutlined />, href: '#/videos' },
  { id: 'go-compare', title: '打开内容对比', sub: '文本 / 图片 / Office / PDF 逐行对比', icon: <DiffOutlined />, href: '#/compare' },
  { id: 'go-pdf2cad', title: '打开 PDF 转 CAD', sub: '矢量图纸 → 可编辑 DXF', icon: <FilePdfOutlined />, href: '#/pdf2cad' },
  { id: 'go-pdftools', title: '打开 PDF 工具集', sub: '合并 / 拆分 / 压缩 / 提取文字', icon: <FilePdfOutlined />, href: '#/pdftools' },
  { id: 'go-audio', title: '打开音频处理', sub: '剪辑 / 转换 / 合并 / 分离 / 降噪', icon: <AudioOutlined />, href: '#/audio' },
  { id: 'go-qr', title: '打开二维码', sub: '生成 / 识别，全程本地处理', icon: <QrcodeOutlined />, href: '#/qr' },
  { id: 'go-decision', title: '打开决策器', sub: '抛硬币 / 掷骰子 / 转盘', icon: <AimOutlined />, href: '#/decision' },
  { id: 'go-countdown', title: '打开倒数日', sub: '纪念日 / 倒数日 · 封面与提醒', icon: <CalendarOutlined />, href: '#/countdown' },
  { id: 'go-life', title: '打开人生进度', sub: '一年一格 · 今天 / 本周 / 本月 / 本年', icon: <HourglassOutlined />, href: '#/life' },
  { id: 'go-json', title: '打开 JSON 处理', sub: '格式化 · 查询 · 转换 · 结构对比 · 全程本地', icon: <CodeOutlined />, href: '#/json' },
  { id: 'go-devtools', title: '打开开发者离线工具台', sub: '编解码 · JWT · 正则 · Cron · 哈希 · UUID · 色值', icon: <CodeOutlined />, href: '#/devtools' },
  { id: 'go-passwords', title: '打开密码管理', sub: '主密码 · 本地加密保存账号密码', icon: <LockOutlined />, href: '#/passwords' },
  { id: 'go-mshare', title: '打开手机传文件', sub: '扫码局域网直传，不经云端', icon: <MobileOutlined />, href: '#/mshare' },
  { id: 'go-lan', title: '打开局域网传输', sub: '配对码互认 · 电脑之间直传文件', icon: <ShareAltOutlined />, href: '#/lan' },
  { id: 'go-files', title: '打开文件管理', sub: '浏览 · 预览 · 整理本地文件', icon: <FolderOpenOutlined />, href: '#/files' },
  { id: 'go-upload', title: '打开文件上传', sub: '大文件直传 OSS · 分享链接', icon: <CloudUploadOutlined />, href: '#/upload' },
  { id: 'go-git', title: '打开 Git 项目', sub: '提交记录与项目看板', icon: <GithubOutlined />, href: '#/git' },
  { id: 'go-project-workspace', title: '打开项目视图', sub: '项目提交、关联待办和笔记', icon: <GithubOutlined />, href: '#/git?view=project' },
  { id: 'go-trending', title: '打开 GitHub 热榜', sub: '新贵榜 / 总榜 · AI 解读', icon: <GithubOutlined />, href: '#/trending' },
  { id: 'go-auto', title: '打开自动化任务', sub: '定时取数 · AI 生成报告并提交', icon: <ThunderboltOutlined />, href: '#/auto' },
  { id: 'go-ip', title: '打开 IP 工具', sub: '内网 / 公网 / 延迟 / DNS 出口', icon: <WifiOutlined />, href: '#/ip' },
  { id: 'go-ports', title: '打开端口监听', sub: '进程 · 端口 · CPU / 内存', icon: <ApiOutlined />, href: '#/ports' },
  { id: 'go-proxy', title: '打开网络抓包', sub: 'HTTP/HTTPS/WS 抓包 · Mock / 改写 / 断点 / HAR', icon: <RadarChartOutlined />, href: '#/proxy' },
  { id: 'go-sites', title: '打开站点监控', sub: '服务状态', icon: <GlobalOutlined />, href: '#/sites' },
  { id: 'go-screenshot', title: '打开截图 OCR', sub: '框选标注 · 离线识字 · 钉桌面', icon: <CameraOutlined />, href: '#/screenshot' },
  { id: 'go-record', title: '打开屏幕录制', sub: '全屏 / 窗口 / 区域 · 录制文件库', icon: <VideoCameraAddOutlined />, href: '#/record' },
  { id: 'go-memory', title: '打开屏幕记忆', sub: '搜索看过的画面 · 时间分布', icon: <HistoryOutlined />, href: '#/memory' },
  { id: 'go-ssh', title: '打开 SSH 终端', sub: '多标签远程终端 · SFTP · 端口转发', icon: <CodeOutlined />, href: '#/ssh' },
  { id: 'new-todo', title: '新建待办', sub: '跳转到待办并打开表单', icon: <PlusOutlined />, href: '#/todo?new=1' },
  { id: 'new-note', title: '速记今日工作', sub: '回到首页随手记', icon: <FileTextOutlined />, href: '#/' },
  { id: 'open-settings', title: '打开设置', sub: '热键 / 通知 / 数据', icon: <ThunderboltOutlined />, href: '#/settings' },
  { id: 'go-changelog', title: '打开更新日志', sub: '版本历史 · 功能与修复', icon: <HistoryOutlined />, href: '#/changelog' },
  { id: 'refine-report', title: '报告 AI 精修', sub: '压缩 / 补成果 / 拆结构', icon: <RobotOutlined />, href: '#/reports?refine=1' },
  { id: 'export-data', title: '导出数据', sub: '设置 → 数据与隐私', icon: <CopyOutlined />, href: '#/settings?section=data' },
];

export default function CommandPalette({
  open, onClose, go, themeMode = 'light', onToggleTheme, dnd, onSetDnd,
  onOpenShortcuts, onOpenHistoryQa,
}) {
  const { message } = AntApp.useApp();
  const [q, setQ] = useState('');
  const [items, setItems] = useState([]);
  const [loading, setLoading] = useState(false);
  const [active, setActive] = useState(0);
  const inputRef = useRef(null);
  const listRef = useRef(null);
  const searchRequest = useRef(null);

  const instantActions = useMemo(() => [
    {
      id: 'cmd-history-qa',
      type: 'action',
      title: '打开全局 AI 对话（结合本机知识库）',
      sub: '右侧常驻可调宽对话栏 + 宽屏多会话，支持本机笔记/日志/报告溯源',
      icon: <RobotOutlined />,
      run: () => onOpenHistoryQa?.(''),
    },
    {
      id: 'cmd-theme',
      type: 'action',
      title: themeMode === 'dark' ? '切换到浅色模式' : '切换到深色模式',
      sub: '即时切换外观主题，不离开当前页面',
      icon: <BulbOutlined />,
      run: (event) => onToggleTheme?.(event),
    },
    {
      id: 'cmd-dnd',
      type: 'action',
      title: dnd?.active ? '关闭专注免打扰' : '开启专注免打扰（30 分钟）',
      sub: dnd?.active ? '恢复桌面提醒弹窗与通知' : '30 分钟内静默桌面弹窗，专注工作不被打断',
      icon: <BellOutlined />,
      run: () => onSetDnd?.(dnd?.active ? 0 : 30),
    },
    {
      id: 'cmd-sync-push',
      type: 'action',
      title: '立即云同步（上传）',
      sub: '触发一次云端快照上传',
      icon: <CloudSyncOutlined />,
      run: () => window.dispatchEvent(new CustomEvent('vigil-trigger-sync', { detail: { kind: 'push' } })),
    },
    {
      id: 'cmd-sync-pull',
      type: 'action',
      title: '立即云同步（拉取）',
      sub: '从云端拉取最新快照与附件',
      icon: <CloudSyncOutlined />,
      run: () => window.dispatchEvent(new CustomEvent('vigil-trigger-sync', { detail: { kind: 'pull' } })),
    },
    {
      id: 'cmd-shortcuts',
      type: 'action',
      title: '查看快捷键速查表',
      sub: '按 Shift+? 随时查看全局与应用内快捷键',
      icon: <KeyOutlined />,
      run: () => onOpenShortcuts?.(),
    },
    {
      id: 'cmd-check-update',
      type: 'action',
      title: '检查应用更新',
      sub: '拉取最新版本清单、后台下载并一键重启升级',
      icon: <RocketOutlined />,
      run: () => openUpdateModal({ check: true }),
    },
  ], [themeMode, onToggleTheme, dnd?.active, onSetDnd, onOpenShortcuts, onOpenHistoryQa]);

  const buildCaptureItems = useCallback((rawText) => {
    const text = rawText.trim();
    if (!text) return [];
    const today = new Date();
    const dayStr = `${today.getFullYear()}-${String(today.getMonth() + 1).padStart(2, '0')}-${String(today.getDate()).padStart(2, '0')}`;
    return [
      {
        id: 'cap-daily',
        type: 'quick',
        title: `记入今日日报：${text.slice(0, 48)}`,
        sub: '直接写入日报随手记，不跳转页面',
        icon: <EditOutlined />,
        run: async () => {
          await api('POST', '/api/report/entries', { title: '', content: text, day: dayStr });
          message.success('已写入今日日报');
          window.dispatchEvent(new Event('vigil-badges-refresh'));
        },
      },
      {
        id: 'cap-todo',
        type: 'quick',
        title: `新建待办：${text.slice(0, 48)}`,
        sub: '直接加入待办清单',
        icon: <CheckSquareOutlined />,
        run: async () => {
          await api('POST', '/api/todos', { title: text.slice(0, 200), priority: 1 });
          message.success('已添加待办');
          window.dispatchEvent(new Event('vigil-badges-refresh'));
        },
      },
      {
        id: 'cap-inbox',
        type: 'quick',
        title: `存入统一收件箱：${text.slice(0, 48)}`,
        sub: '先收进来，稍后整理',
        icon: <InboxOutlined />,
        run: async () => {
          await api('POST', '/api/inbox', { source: 'quick', text });
          message.success('已存入统一收件箱');
          window.dispatchEvent(new Event('vigil-badges-refresh'));
        },
      },
    ];
  }, [message]);

  useEffect(() => {
    if (open) {
      setQ('');
      setItems([]);
      setLoading(false);
      setActive(0);
      const timer = setTimeout(() => inputRef.current?.focus(), 30);
      return () => clearTimeout(timer);
    }
    return undefined;
  }, [open]);

  const runSearch = useCallback(async (text, signal) => {
    if (signal.aborted) return;
    const key = text.trim();
    if (!key) {
      setLoading(false);
      setItems([...instantActions, ...ACTIONS.slice(0, 10).map((a) => ({ ...a, type: 'action' }))]);
      setActive(0);
      return;
    }
    if (key.startsWith('>') || key.startsWith('》')) {
      setLoading(false);
      const cap = key.slice(1).trim();
      setItems(cap ? buildCaptureItems(cap) : instantActions);
      setActive(0);
      return;
    }
    setLoading(true);
    try {
      const d = await api('GET', `/api/search?q=${encodeURIComponent(key)}`, undefined, { signal });
      if (signal.aborted) return;
      const out = [];
      if (key.length >= 2) {
        out.push({
          id: `ask-history-${key}`,
          type: 'action',
          title: `问全局 AI：「${key.slice(0, 48)}」`,
          sub: '在右侧常驻对话栏发起提问，自动召回本机笔记/日志/报告并附来源引用',
          icon: <RobotOutlined />,
          run: () => onOpenHistoryQa?.(key),
        });
      }
      const hit = (s) => String(s || '').toLowerCase().includes(key.toLowerCase());
      for (const a of instantActions) {
        if (hit(a.title) || hit(a.sub)) out.push({ ...a, detail: '' });
      }
      for (const t of (d.todos || []).slice(0, 5)) {
        out.push({
          id: `todo-${t.id}`, type: 'todo', title: t.title, icon: <CheckSquareOutlined />,
          sub: t.done
            ? `已完成${t.due_at ? ` · ${dueShort(t.due_at, true)}` : ''}`
            : t.due_at ? `待办 · ${dueShort(t.due_at)}` : '待办 · 未设截止',
          detail: t.notes ? searchSnippet(t.notes, key, 90) : '',
          href: `#/todo?focus=${t.id}`,
        });
      }
      for (const e of (d.entries || []).slice(0, 4)) {
        out.push({
          id: `entry-${e.id}`, type: 'entry', icon: <FileTextOutlined />,
          title: e.title || String(e.content || '').split('\n')[0].slice(0, 40) || '日报',
          sub: `${e.day || ''} · ${e.source === 'git' ? 'Git 提交' : '随手记'}`,
          detail: e.title ? searchSnippet(e.content, key, 110) : '',
          href: `#/records?tab=daily&day=${e.day || ''}&focus=entry-${e.id}&hl=${encodeURIComponent(key)}`,
        });
      }
      for (const v of (d.devlogs || []).slice(0, 3)) {
        out.push({
          id: `devlog-${v.id}`, type: 'devlog', icon: <BookOutlined />,
          title: v.title || `${v.day} 开发日志`,
          sub: `${v.day} · ${v.word_count} 字`,
          detail: searchSnippet(v.excerpt, key, 110),
          href: `#/records?tab=devlog&day=${v.day}&focus=devlog-${v.id}&hl=${encodeURIComponent(key)}`,
        });
      }
      for (const n of (d.notes || []).slice(0, 4)) {
        out.push({
          id: `note-${n.uid}`, type: 'note', icon: <FileTextOutlined />,
          title: n.title || String(n.body || '').split('\n')[0].slice(0, 40) || '笔记',
          sub: `${n.word_count} 字${(n.tags || '').split(',')[0] ? ` · ${(n.tags || '').split(',')[0]}` : ''}`,
          detail: n.title ? searchSnippet(n.body, key, 110) : '',
          href: `#/notes?focus=note-${n.uid}&hl=${encodeURIComponent(key)}`,
        });
      }
      for (const r of (d.reports || []).slice(0, 3)) {
        out.push({
          id: `report-${r.kind}-${r.period}`, type: 'report', icon: <ProfileOutlined />,
          title: `${kindLabel(r.kind)} · ${r.period}`,
          sub: '报告归档', detail: searchSnippet(r.excerpt, key, 110),
          href: r.kind === 'daily' ? `#/?closeout=${encodeURIComponent(r.period)}`
            : `#/reports?kind=${r.kind}&period=${encodeURIComponent(r.period)}`,
        });
      }
      for (const p of (d.projects || []).slice(0, 3)) {
        out.push({
          id: `proj-${p.id}`, type: 'project', title: p.name,
          sub: 'Git 项目', icon: <GithubOutlined />, detail: p.path,
          href: `#/git?q=${encodeURIComponent(p.name)}`,
        });
      }
      for (const m of (d.monitors || []).slice(0, 3)) {
        out.push({
          id: `mon-${m.id}`, type: 'monitor', title: m.name || m.target,
          sub: '站点监控', icon: <GlobalOutlined />, detail: m.target,
          // 直达监控详情（与启动器同一口径）；落到列表还要再找一次
          href: `#/m/${m.id}`,
        });
      }
      for (const c of (d.clips || []).slice(0, 3)) {
        out.push({
          id: `clip-${c.id}`, type: 'clip',
          title: searchSnippet(c.text_preview || c.content || '剪贴板', key, 60),
          sub: CLIP_KIND_LABEL[c.kind] || '剪贴板',
          icon: <SnippetsOutlined />,
          detail: c.kind === 'text' ? searchSnippet(c.content, key, 90) : '',
          href: '#/clipboard',
        });
      }
      for (const f of (d.files || []).slice(0, 4)) {
        const t = rowType(f);
        out.push({
          id: `file-${f.id}`, type: 'file',
          title: f.name,
          sub: `${fmtBytes(f.size)} · 文件库`,
          icon: TYPE_GLYPH[t] || TYPE_GLYPH.other,
          detail: f.desc ? searchSnippet(f.desc, key, 90) : '',
          href: `#/upload?focus=${encodeURIComponent(f.id)}`,
        });
      }
      for (const fr of (d.frames || []).slice(0, 3)) {
        out.push({
          id: `frame-${fr.id}`, type: 'frame',
          title: fr.title || fr.app || '屏幕记忆',
          sub: `屏幕记忆 · ${fr.app || ''}`,
          icon: <HistoryOutlined />,
          detail: fr.snippet ? searchSnippet(fr.snippet, key, 90) : '',
          href: '#/memory',
        });
      }
      for (const pt of (d.ports || []).slice(0, 3)) {
        const qs = new URLSearchParams();
        if (pt.port != null) qs.set('q', [pt.proto, pt.port].filter(Boolean).join(' '));
        if (pt.pid != null) qs.set('pid', String(pt.pid));
        out.push({
          id: `port-${pt.key || `${pt.pid}-${pt.port}`}`, type: 'port',
          title: `${String(pt.proto || '').toUpperCase()} :${pt.port} ${pt.process || pt.name || ''}`.trim(),
          sub: `本机端口 · PID ${pt.pid}`,
          icon: <ApiOutlined />,
          detail: `${pt.addr || ''} · LISTEN`,
          href: `#/ports?${qs.toString()}`,
        });
      }
      for (const g of (d.trending || []).slice(0, 4)) {
        out.push({
          id: `gh-${g.date}-${g.full_name}`, type: 'trending',
          title: g.full_name,
          sub: `GitHub 热榜 · ★${g.stars} · ${g.date}`,
          icon: <GithubOutlined />,
          detail: g.desc ? searchSnippet(g.desc, key, 90) : '',
          href: `#/trending?date=${g.date || ''}${g.lang ? `&lang=${encodeURIComponent(g.lang)}` : ''}`,
        });
      }
      for (const ib of (d.inbox || []).slice(0, 3)) {
        out.push({
          id: `inbox-${ib.id}`, type: 'inbox',
          title: ib.title || '收件记录',
          sub: `统一收件箱 · ${ib.state === 'pending' ? '待整理' : '已转存'}`,
          icon: <InboxOutlined />,
          detail: ib.preview ? searchSnippet(ib.preview, key, 90) : '',
          href: `#/inbox/${ib.id}`,
        });
      }
      for (const sh of (d.ssh || []).slice(0, 3)) {
        out.push({
          id: `ssh-${sh.kind}-${sh.id}`, type: 'ssh',
          title: sh.name || sh.host,
          sub: sh.kind === 'host'
            ? `SSH 主机 · ${sh.username ? `${sh.username}@` : ''}${sh.host}:${sh.port}`
            : 'SSH 快捷命令',
          icon: <CodeOutlined />,
          detail: sh.kind === 'snip' ? sh.command : '',
          href: '#/ssh',
        });
      }
      for (const cd of (d.countdowns || []).slice(0, 3)) {
        out.push({
          id: `cd-${cd.uid}`, type: 'countdown',
          title: cd.title,
          sub: `倒数日 · ${cd.day || ''}`,
          icon: <CalendarOutlined />,
          detail: '',
          href: '#/countdown',
        });
      }
      for (const pr of (d.proxy_rules || []).slice(0, 3)) {
        out.push({
          id: `pr-${pr.id}`, type: 'proxy_rule',
          title: pr.name || pr.pattern,
          sub: `抓包规则 · ${pr.kind || ''} · ${pr.enabled ? '已启用' : '已停用'}`,
          icon: <RadarChartOutlined />,
          detail: pr.pattern || '',
          href: '#/proxy',
        });
      }
      for (const ps of (d.proxy_sessions || []).slice(0, 3)) {
        out.push({
          id: `ps-${ps.id}`, type: 'proxy_session',
          title: ps.name || `会话 #${ps.id}`,
          sub: `抓包归档 · ${ps.flow_count || 0} 条请求`,
          icon: <RadarChartOutlined />,
          detail: '',
          href: '#/proxy',
        });
      }
      for (const pw of (d.passwords || []).slice(0, 3)) {
        out.push({
          id: `pw-${pw.id}`, type: 'password',
          title: pw.title,
          sub: `密码库 · ${pw.username || pw.url || '已加密条目'}`,
          icon: <LockOutlined />,
          detail: '',
          href: '#/passwords',
        });
      }
      for (const at of (d.auto_tasks || []).slice(0, 3)) {
        out.push({
          id: `auto-${at.task_id || at.id}`, type: 'auto_task',
          title: at.title,
          sub: at.sub || '自动化任务',
          icon: <ThunderboltOutlined />,
          detail: '',
          href: `#/auto?task=${at.task_id || ''}`,
        });
      }
      for (const gc of (d.global_chats || []).slice(0, 4)) {
        out.push({
          id: `gchat-${gc.id}`, type: 'global_chat',
          title: gc.title || 'AI 对话',
          sub: '全局 AI 历史问答 · 点击打开会话',
          icon: <RobotOutlined />,
          detail: gc.answer_excerpt
            ? searchSnippet(gc.answer_excerpt, key, 90)
            : (gc.question ? searchSnippet(gc.question, key, 90) : ''),
          run: () => {
            window.dispatchEvent(new CustomEvent('vigil-open-history-qa', { detail: { sessionId: gc.id } }));
          },
        });
      }
      for (const lf of (d.local_files || []).slice(0, 4)) {
        out.push({
          id: `lf-${lf.path}`, type: 'local_file',
          title: lf.name || lf.path,
          sub: `${lf.is_dir ? '文件夹' : fmtBytes(lf.size)} · 本机索引`,
          icon: <FolderOpenOutlined />,
          detail: lf.dir || '',
          href: `#/files?q=${encodeURIComponent(key)}`,
        });
      }
      for (const a of ACTIONS) {
        if (hit(a.title) || hit(a.sub)) out.push({ ...a, type: 'action', detail: '' });
      }
      if (key.length >= 2) {
        out.push(...buildCaptureItems(key).slice(0, 2));
      }
      setItems(out.slice(0, 24));
      setActive(0);
    } catch {
      if (signal.aborted) return;
      setItems([
        ...instantActions.filter((a) => a.title.includes(key) || a.sub.includes(key)),
        ...ACTIONS.filter((a) => a.title.includes(key) || a.sub.includes(key)).map((a) => ({ ...a, type: 'action' })),
      ]);
      setActive(0);
    } finally {
      if (!signal.aborted) setLoading(false);
    }
  }, [instantActions, buildCaptureItems]);

  useEffect(() => {
    if (!open) return;
    const controller = new AbortController();
    searchRequest.current = controller;
    const key = q.trim();
    const localOnly = !key || key.startsWith('>') || key.startsWith('》');
    const t = setTimeout(() => runSearch(q, controller.signal), localOnly ? 0 : 160);
    return () => {
      clearTimeout(t);
      controller.abort();
    };
  }, [q, open, runSearch]);

  const changeQuery = (event) => {
    const next = event.target.value;
    if (next === q) return;
    searchRequest.current?.abort();
    setQ(next);
    setItems([]);
    setActive(0);
    setLoading(true);
  };

  const commit = useCallback(async (item, event) => {
    if (!item) return;
    if (typeof item.run === 'function') {
      onClose();
      try {
        await item.run(event);
      } catch (e) {
        message.error(e.message || '执行快捷指令失败');
      }
      return;
    }
    if (item.href) go(item.href);
    onClose();
  }, [go, onClose, message]);

  useEffect(() => {
    if (!open) return undefined;
    const onKey = (e) => {
      if (e.isComposing || e.keyCode === 229) return;
      if (e.key === 'Escape') {
        e.preventDefault();
        onClose();
      } else if (e.key === 'ArrowDown') {
        e.preventDefault();
        if (items.length) setActive((i) => Math.min(items.length - 1, i + 1));
      } else if (e.key === 'ArrowUp') {
        e.preventDefault();
        setActive((i) => Math.max(0, i - 1));
      } else if (e.key === 'Enter') {
        e.preventDefault();
        commit(items[active]);
      }
    };
    document.addEventListener('keydown', onKey, true);
    return () => document.removeEventListener('keydown', onKey, true);
  }, [open, items, active, commit, onClose]);

  const groups = useMemo(() => {
    const map = new Map();
    items.forEach((it, idx) => {
      const key = it.type === 'quick' ? '直接速记（不离开当前页）'
        : it.type === 'action' ? '快捷操作' : '全站搜索结果';
      if (!map.has(key)) map.set(key, []);
      map.get(key).push({ ...it, _idx: idx });
    });
    return [...map.entries()];
  }, [items]);

  if (!open) return null;

  return (
    <div className="cmdk-overlay" role="presentation" onMouseDown={(e) => {
      if (e.target === e.currentTarget) onClose();
    }}>
      <div className="cmdk card" role="dialog" aria-modal="true" aria-label="命令面板">
        <div className="cmdk-input-row">
          <SearchOutlined className="cmdk-ico" />
          <input
            ref={inputRef}
            value={q}
            onChange={changeQuery}
            placeholder="全站搜索笔记/待办/收件/端口/抓包/SSH… 或输入「> 内容」直接速记"
            aria-label="命令面板搜索"
          />
          <kbd className="cmdk-kbd">Esc</kbd>
        </div>
        <div className="cmdk-list" ref={listRef}>
          {loading && <div className="cmdk-empty">搜索中…</div>}
          {!loading && items.length === 0 && (
            <div className="cmdk-empty">没有匹配结果。试试「图片」「视频」「Git」或「周报」。</div>
          )}
          {!loading && groups.map(([label, list]) => (
            <div key={label}>
              <div className="cmdk-group">{label}</div>
              {list.map((it) => (
                <button
                  key={it.id}
                  type="button"
                  className={`cmdk-item${it._idx === active ? ' active' : ''}`}
                  onMouseEnter={() => setActive(it._idx)}
                  onClick={(event) => commit(it, event)}
                >
                  <span className="cmdk-item-ico">{it.icon}</span>
                  <span className="cmdk-item-body">
                    <span className="cmdk-item-title"><Hi text={it.title} q={q.trim()} /></span>
                    <span className="cmdk-item-sub"><Hi text={it.sub} q={q.trim()} /></span>
                    {it.detail && (
                      <span className="cmdk-item-detail"><Hi text={it.detail} q={q.trim()} /></span>
                    )}
                  </span>
                  <span className="cmdk-item-type">{TYPE_LABEL[it.type] || it.type}</span>
                </button>
              ))}
            </div>
          ))}
        </div>
        <div className="cmdk-foot">
          <span>↑↓ 选择</span>
          <span>Enter 打开</span>
          <span>Esc 关闭</span>
          <span className="cmdk-foot-right">热键可在「设置 → 全局热键」修改</span>
        </div>
      </div>
    </div>
  );
}
