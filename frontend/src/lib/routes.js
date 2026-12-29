/**
 * 路由表 + hash 解析。新增页面的固定步骤：
 * 1. pages/ 下新建页面组件；
 * 2. 在 PAGES 注册 hash/label/icon；
 * 3. 需要进侧栏的，加入 MAIN_NAV_KEYS 或 BOTTOM_NAV_EXTRA；工具页进 TOOLBOX_TOOLS；
 * 4. parseHashRoute 补一条 hash 分支（含旧链接重定向）；
 * 5. App.jsx 的 lazy import + 页面渲染分支各加一行；
 * 6. 启动器 launcher.py 的 ACTIONS 加一条 page 动作 + 命令面板 CommandPalette.jsx
 *    加 go-* 条目（两张手写清单，漏了就搜不到——真实反馈踩过两次）；
 * 7. 有「可搜的内容数据」才接全局搜索 /api/search（纯页面入口不用）；
 * 8. 关于页 / README / 更新日志三处同步：AboutPage 功能全景补一行、
 *    README 功能总览同口径、features/changelog/releases.js 当前版本补条目。
 */
import { createElement } from 'react';
import {
  HomeOutlined, FileTextOutlined, EditOutlined, CheckSquareOutlined, SnippetsOutlined,
  PictureOutlined, VideoCameraOutlined, DiffOutlined, ToolOutlined, GithubOutlined,
  GlobalOutlined, ApiOutlined, CloudUploadOutlined, CameraOutlined, SettingOutlined, InfoCircleOutlined,
  VideoCameraAddOutlined, HistoryOutlined, PartitionOutlined, FireOutlined, CalendarOutlined,
  FilePdfOutlined, QrcodeOutlined, AudioOutlined, MobileOutlined, CodeOutlined, WifiOutlined,
  ThunderboltOutlined, FolderOpenOutlined, AimOutlined, HourglassOutlined,
  LockOutlined, FundProjectionScreenOutlined, ShareAltOutlined, InboxOutlined, ProfileOutlined,
  RadarChartOutlined,
} from '@ant-design/icons';

const ico = (C) => createElement(C);

/* 侧栏标签一律 2 个汉字——长短对齐，一排节奏才齐（2026-10 真实反馈：
   「Git 项目 / GitHub 热榜 / SSH 终端」带英文前缀，宽度长短不一）。
   被缩掉的语义写进 tip（hover 全称），别把英文前缀写回 label。 */
export const PAGES = {
  home: { hash: '#/', label: '首页', icon: ico(HomeOutlined) },
  records: { hash: '#/records', label: '记录', icon: ico(FileTextOutlined) },
  reports: { hash: '#/reports', label: '报告', tip: '周期报告', icon: ico(FundProjectionScreenOutlined) },
  notes: { hash: '#/notes', label: '笔记', icon: ico(EditOutlined) },
  inbox: { hash: '#/inbox', label: '收件', tip: '统一收件箱', icon: ico(InboxOutlined) },
  mediaTasks: { hash: '#/media-tasks', label: '任务', tip: '后台任务中心', icon: ico(ProfileOutlined) },
  todo: { hash: '#/todo', label: '待办', icon: ico(CheckSquareOutlined) },
  clipboard: { hash: '#/clipboard', label: '剪贴板', icon: ico(SnippetsOutlined) },
  images: { hash: '#/images', label: '图片处理', icon: ico(PictureOutlined) },
  videos: { hash: '#/videos', label: '视频处理', icon: ico(VideoCameraOutlined) },
  compare: { hash: '#/compare', label: '内容对比', icon: ico(DiffOutlined) },
  toolbox: { hash: '#/toolbox', label: '工具', tip: '工具箱', icon: ico(ToolOutlined) },
  git: { hash: '#/git', label: '仓库', tip: 'Git 项目', icon: ico(GithubOutlined) },
  sites: { hash: '#/sites', label: '站点', tip: '站点监控', icon: ico(GlobalOutlined) },
  ports: { hash: '#/ports', label: '端口监听', icon: ico(ApiOutlined) },
  proxy: { hash: '#/proxy', label: '网络抓包', icon: ico(RadarChartOutlined) },
  upload: { hash: '#/upload', label: '文件上传', icon: ico(CloudUploadOutlined) },
  screenshot: { hash: '#/screenshot', label: '截图 OCR', icon: ico(CameraOutlined) },
  record: { hash: '#/record', label: '屏幕录制', icon: ico(VideoCameraAddOutlined) },
  memory: { hash: '#/memory', label: '屏幕记忆', icon: ico(HistoryOutlined) },
  pdf2cad: { hash: '#/pdf2cad', label: 'PDF 转 CAD', icon: ico(PartitionOutlined) },
  pdftools: { hash: '#/pdftools', label: 'PDF 工具集', icon: ico(FilePdfOutlined) },
  qr: { hash: '#/qr', label: '二维码', icon: ico(QrcodeOutlined) },
  decision: { hash: '#/decision', label: '决策', tip: '决策器', icon: ico(AimOutlined) },
  countdown: { hash: '#/countdown', label: '倒数日', icon: ico(CalendarOutlined) },
  life: { hash: '#/life', label: '人生', tip: '人生进度', icon: ico(HourglassOutlined) },
  files: { hash: '#/files', label: '文件', tip: '文件管理', icon: ico(FolderOpenOutlined) },
  json: { hash: '#/json', label: 'JSON', tip: 'JSON 处理', icon: ico(CodeOutlined) },
  devtools: { hash: '#/devtools', label: '开发', tip: '开发者离线工具台', icon: ico(CodeOutlined) },
  passwords: { hash: '#/passwords', label: '密码', tip: '密码管理', icon: ico(LockOutlined) },
  audio: { hash: '#/audio', label: '音频处理', icon: ico(AudioOutlined) },
  mshare: { hash: '#/mshare', label: '手机传文件', icon: ico(MobileOutlined) },
  lan: { hash: '#/lan', label: '局域网传输', tip: '设备直传', icon: ico(ShareAltOutlined) },
  ip: { hash: '#/ip', label: 'IP', tip: 'IP 工具', icon: ico(WifiOutlined) },
  ssh: { hash: '#/ssh', label: '终端', tip: 'SSH 终端', icon: ico(CodeOutlined) },
  trending: { hash: '#/trending', label: '热榜', tip: 'GitHub 热榜', icon: ico(FireOutlined) },
  auto: { hash: '#/auto', label: '自动', tip: '自动化任务', icon: ico(ThunderboltOutlined) },
  changelog: { hash: '#/changelog', label: '更新日志', icon: ico(HistoryOutlined) },
};

/* 主导航分两段心智：日常（首页/记录/待办/笔记）→
   工作台（仓库/热榜/自动/终端/站点/工具）。
   剪贴板已收进工具箱：热键小窗 + 顶栏搜索是主入口，全量历史页低频。
   分组只在这里定义一次——侧栏渲染、AGENTS 的落点表都读它，别再手写第二份顺序。 */
export const NAV_GROUPS = [
  { title: '日常', keys: ['home', 'inbox', 'records', 'reports', 'todo', 'notes'] },
  { title: '工作台', keys: ['git', 'trending', 'auto', 'mediaTasks', 'ssh', 'sites', 'toolbox'] },
];
/* 兼容旧引用：顺序与分组一一对应（面板/测试仍可按扁平列表取） */
export const MAIN_NAV_KEYS = NAV_GROUPS.flatMap((g) => g.keys);
/* 底部组：设置 + 关于 */
export const BOTTOM_NAV_EXTRA = [
  { key: 'settings', hash: '#/settings', label: '设置', icon: ico(SettingOutlined) },
  { key: 'about', hash: '#/about', label: '关于', icon: ico(InfoCircleOutlined) },
];

/* 工具箱分组与卡片文案的唯一真源（2026-10 收口）：
   以前 ToolboxPage 里还手写了一份 hash 清单，加工具要同步两处、必然漂移。
   现在卡片 = PAGES[key] 的 icon/hash + 这里的 title/tone/desc；
   TOOLBOX_TOOLS 由分组派生，App 的工具页判定与 Esc 返回都读它——
   新增工具只改 routes.js（PAGES 加页面 + 这里加一张卡）。 */
export const TOOLBOX_GROUPS = [
  {
    title: '记录与捕捉',
    tools: [
      {
        key: 'countdown', title: '倒数日', tone: 'amber',
        desc: '纪念日与倒数日卡片墙：封面、剩余天数、到点提醒，跨设备经 OSS 同步',
      },
      {
        key: 'clipboard', title: '剪贴板历史', tone: 'blue',
        desc: '文字 / 图片 / 文件全在这，热键 Ctrl+Alt+V 小窗更快，支持置顶与全量搜索',
      },
      {
        key: 'passwords', title: '密码管理', tone: 'indigo',
        desc: '主密码解锁，AES-256-GCM 本地加密保存网站账号与密码；支持搜索、复制、生成强密码，仅存本机',
      },
      {
        key: 'screenshot', title: '截图 OCR', tone: 'rose',
        desc: '框选标注、离线识字一键复制，截图可钉到桌面置顶',
      },
      {
        key: 'record', title: '屏幕录制', tone: 'indigo',
        desc: '全屏 / 多屏 / 框选区域，倒计时与悬浮条控制，输出 H.264 MP4',
      },
      {
        key: 'memory', title: '屏幕记忆', tone: 'blue',
        desc: '后台截存画面可搜「看过的任何东西」，时间追踪自动写进日报',
      },
    ],
  },
  {
    title: '媒体处理',
    tools: [
      {
        key: 'images', title: '图片处理', tone: 'blue',
        desc: '批量压缩 / 转格式 / 水印 / 合并，AI 去水印、物体消除、旧照修复',
      },
      {
        key: 'videos', title: '视频处理', tone: 'purple',
        desc: '压缩、裁剪、转格式、封面、GIF、音频提取、抽帧（需 FFmpeg）',
      },
      {
        key: 'audio', title: '音频处理', tone: 'indigo',
        desc: '人声分离、降噪、剪辑合并、均衡器、转码导出（需 FFmpeg）',
      },
    ],
  },
  {
    title: '文档与对比',
    tools: [
      {
        key: 'compare', title: '内容对比', tone: 'green',
        desc: '文本 / 图片 / Office / PDF 逐行对比，目录树对比找差异文件',
      },
      {
        key: 'pdftools', title: 'PDF 工具集', tone: 'red',
        desc: '合并、拆分、压缩、转图片、提取文字、加密解密，全程本地处理',
      },
      {
        key: 'pdf2cad', title: 'PDF 转 CAD', tone: 'rose',
        desc: '矢量图纸还原可编辑 DXF：圆弧微米级拟合、文字与图层线型保留',
      },
      {
        key: 'files', title: '文件管理', tone: 'blue',
        desc: '任意目录浏览整理，空格快速预览，索引秒搜（Ctrl+Alt+F），批量重命名与空间分析，删除进回收站',
      },
      {
        key: 'json', title: 'JSON 处理', tone: 'teal',
        desc: '格式化 / 压缩 / 校验、树视图编辑、JSONPath 查询、YAML / CSV / TS / Schema 转换、结构对比与批量处理，全程本地',
      },
      {
        key: 'devtools', title: '开发者离线工具台', tone: 'indigo',
        desc: 'Base64 / URL / Unicode / HTML 编解码、JWT 过期解析、正则高亮实验室、Cron 中文翻译与触发预览、MD5 / SHA / HMAC 哈希、UUID / ULID / 密钥与色值转换',
      },
    ],
  },
  {
    title: '网络与传输',
    tools: [
      {
        key: 'proxy', title: '网络抓包', tone: 'blue',
        desc: 'HTTP/HTTPS/WebSocket 代理抓包、进程归属、Mock/转发/改写/断点、重放发包与 HAR 归档',
      },
      {
        key: 'ports', title: '端口监听', tone: 'amber',
        desc: '查看本机 TCP 监听与 UDP 绑定，定位占用进程，追踪端口变化',
      },
      {
        key: 'ip', title: 'IP 工具', tone: 'cyan',
        desc: '内网 / 国内外双出口 / 站点延迟 / DNS 出口，点 IP 复制（Ctrl+Alt+I）',
      },
      {
        key: 'mshare', title: '手机传文件', tone: 'indigo',
        desc: '扫码手机浏览器直传，局域网直连不经云端',
      },
      {
        key: 'lan', title: '局域网传输', tone: 'cyan',
        desc: '配对码互认，把文件直接推给同网段的另一台电脑，不开就不占端口',
      },
      {
        key: 'qr', title: '二维码', tone: 'teal',
        desc: '链接 / 文本生成二维码；图片、拖放或截图粘贴识别内容',
      },
      {
        key: 'upload', title: '文件上传', tone: 'cyan',
        desc: '大文件直传你自己的阿里云 OSS，分片上传并生成分享链接',
      },
    ],
  },
  {
    title: '趣味与决策',
    tools: [
      {
        key: 'life', title: '人生进度', tone: 'teal',
        desc: '一年一格的点阵轴 + 今天 / 本周 / 本月 / 本年，生日可按农历录入，还有退休倒计时与「紧迫感模式」，纯本地不联网',
      },
      {
        key: 'decision', title: '决策器', tone: 'purple',
        desc: '抛硬币 / 掷骰子 / 转盘：硬币两面能自己写字，转盘选项随填随转，纯本地不联网',
      },
    ],
  },
];

/* 工具箱入口页：从工具箱进入时顶部显示返回条，Esc 也可返回。
   扁平清单由分组派生，别再手写第二份。 */
export const TOOLBOX_TOOLS = TOOLBOX_GROUPS.flatMap((g) => g.tools.map((t) => t.key));

/* 详情页：不在导航 / 工具箱 / 启动器静态动作里（必须带 id 由列表点进来），
   但必须有页面元数据，避免被当成「路由漏注册」。 */
export const DETAIL_PAGES = {
  monitor: { label: '站点详情', icon: ico(GlobalOutlined) },
};

export function parseHash() {
  const base = parseHashRoute();
  const qi = location.hash.indexOf('?');
  const sp = new URLSearchParams(qi >= 0 ? location.hash.slice(qi + 1) : '');
  // 从工具箱进入的工具页带 ?from=toolbox：工具页顶部显示返回按钮
  const from = sp.get('from') === 'toolbox' ? 'toolbox' : null;
  /* 工具间文件交棒（文件管理「发去图片处理 / 音频 / 视频 / 二维码 / 内容对比」）：
     ?in=<绝对路径>，可重复出现（多选发送）；目标页消费后自行 replaceState 清参，
     避免重进重复触发。`in` 保留为第一条（旧单文件逻辑兼容），`ins` 是全量数组 */
  const ins = sp.getAll('in').filter(Boolean);
  return {
    ...base,
    ...(from ? { from } : null),
    ...(ins.length ? { in: ins[0], ins } : null),
  };
}

export function parseHashRoute() {
  const h = location.hash;
  const closeout = h.match(/^#\/\?closeout=(1|\d{4}-\d{2}-\d{2})$/);
  if (closeout) return { page: 'home', closeout: closeout[1] };
  const inbox = h.match(/^#\/inbox(?:\/([a-f0-9]{32}))?$/);
  if (inbox) return { page: 'inbox', id: inbox[1] || null };
  const mediaTask = h.match(/^#\/media-tasks(?:\/([a-f0-9]{32}))?$/);
  if (mediaTask) return { page: 'mediaTasks', id: mediaTask[1] || null };
  const rm = h.match(/^#\/records(?:\?(.*))?$/);
  if (rm) {
    const sp = new URLSearchParams(rm[1] || '');
    /* 旧链接兼容：笔记曾是记录页的一个标签，重定向到独立笔记页 */
    if (sp.get('tab') === 'notes') {
      const fm = (sp.get('focus') || '').match(/^note-([\w\-]{8,64})$/);
      return { page: 'notes', uid: fm ? fm[1] : null, focus: sp.get('focus') || null, hl: sp.get('hl') || null };
    }
    /* 周报曾是记录页的标签：独立报告页上线后旧链一律迁移过去 */
    if (sp.get('tab') === 'weekly' || sp.get('tab') === 'reports') {
      return { page: 'reports', kind: 'weekly', period: sp.get('day') || null,
               refine: sp.get('refine') === '1', current: !sp.get('day'),
               q: sp.get('q') || null, hl: sp.get('hl') || null };
    }
    return { page: 'records', tab: sp.get('tab') || null, day: sp.get('day') || null,
             q: sp.get('q') || null, focus: sp.get('focus') || null, hl: sp.get('hl') || null };
  }
  /* 笔记（独立菜单页）：#/notes 列表页 · #/notes/<uid> 全屏编辑页 */
  const nm = h.match(/^#\/notes\/([\w\-]{8,64})(?:\?(.*))?$/);
  if (nm) {
    const sp = new URLSearchParams(nm[2] || '');
    return { page: 'notes', uid: nm[1], focus: sp.get('focus') || null, hl: sp.get('hl') || null };
  }
  const nl = h.match(/^#\/notes(?:\?(.*))?$/);
  if (nl) {
    const sp = new URLSearchParams(nl[1] || '');
    /* 旧深链 focus=note-<uid>：直接进编辑页 */
    const fm = (sp.get('focus') || '').match(/^note-([\w\-]{8,64})$/);
    /* new=1：侧栏新建入口，先打开草稿窗口，填写后再创建。 */
    return { page: 'notes', uid: fm ? fm[1] : null, focus: sp.get('focus') || null,
             hl: sp.get('hl') || null, isNew: sp.get('new') === '1' };
  }
  /* 旧入口（首页卡片 / 命令面板 / 通知时间线）映射到记录页对应标签 */
  const dm = h.match(/^#\/daily(?:\?(.*))?$/);
  if (dm) {
    const sp = new URLSearchParams(dm[1] || '');
    return { page: 'records', tab: 'daily', day: sp.get('day'), q: sp.get('q'),
             focus: sp.get('focus'), hl: sp.get('hl') };
  }
  const lm = h.match(/^#\/devlog(?:\?(.*))?$/);
  if (lm) {
    const sp = new URLSearchParams(lm[1] || '');
    return { page: 'records', tab: 'devlog', day: sp.get('day'), q: sp.get('q'),
             focus: sp.get('focus'), hl: sp.get('hl') };
  }
  if (h.startsWith('#/todo')) {
    const qi = h.indexOf('?');
    const sp = new URLSearchParams(qi >= 0 ? h.slice(qi + 1) : '');
    const focus = sp.get('focus') || '';
    return { page: 'todo', q: sp.get('q') || '', openNew: sp.get('new') === '1',
             focus: /^[0-9]{1,19}$/.test(focus) ? focus : '' };
  }
  const cm2 = h.match(/^#\/clipboard\?q=([^&]+)/);
  if (h.startsWith('#/clipboard')) {
    return { page: 'clipboard', q: cm2 ? decodeURIComponent(cm2[1]) : '' };
  }
  if (h.startsWith('#/compare')) {
    const q = new URLSearchParams(h.split('?')[1] || '');
    return {
      page: 'compare',
      clipA: q.get('clip_a') || '',
      clipB: q.get('clip_b') || '',
    };
  }
  if (h.startsWith('#/files')) return { page: 'files' };
  if (h.startsWith('#/json')) return { page: 'json' };
  if (h.startsWith('#/passwords')) return { page: 'passwords' };
  if (h.startsWith('#/toolbox')) return { page: 'toolbox' };
  if (h.startsWith('#/upload')) {
    const qi = h.indexOf('?');
    const sp = new URLSearchParams(qi >= 0 ? h.slice(qi + 1) : '');
    return { page: 'upload', focus: sp.get('focus') };
  }
  if (h.startsWith('#/images')) return { page: 'images' };
  if (h.startsWith('#/screenshot')) return { page: 'screenshot' };
  if (h.startsWith('#/record')) return { page: 'record' };
  if (h.startsWith('#/memory')) return { page: 'memory' };
  if (h.startsWith('#/pdf2cad')) return { page: 'pdf2cad' };
  if (h.startsWith('#/pdftools')) return { page: 'pdftools' };
  if (h.startsWith('#/audio')) return { page: 'audio' };
  const qrm = h.match(/^#\/qr(?:\?(.*))?$/);
  if (qrm) {
    const sp = new URLSearchParams(qrm[1] || '');
    return { page: 'qr', text: sp.get('text') || null };
  }
  const dcm = h.match(/^#\/decision(?:\?(.*))?$/);
  if (dcm) {
    const sp = new URLSearchParams(dcm[1] || '');
    return { page: 'decision', tool: sp.get('tool') };   // #/decision?tool=dice 直达某个签
  }
  const dtm = h.match(/^#\/devtools(?:\?(.*))?$/);
  if (dtm) {
    const sp = new URLSearchParams(dtm[1] || '');
    return { page: 'devtools', tool: sp.get('tool') || null };
  }
  if (h.startsWith('#/mshare')) return { page: 'mshare' };
  if (h.startsWith('#/lan')) return { page: 'lan' };
  if (h.startsWith('#/countdown')) return { page: 'countdown' };
  if (h.startsWith('#/life')) return { page: 'life' };
  if (h.startsWith('#/ip')) return { page: 'ip' };
  if (h.startsWith('#/proxy')) return { page: 'proxy' };
  if (h.startsWith('#/trending')) {
    const qi = h.indexOf('?');
    const sp = qi >= 0 ? new URLSearchParams(h.slice(qi + 1)) : null;
    // lang 一起带：搜索命中的可能是某语言榜里的项，不带语言跳过去会在「全部」那份里找不到
    return {
      page: 'trending',
      date: sp ? sp.get('date') : null,
      lang: sp ? sp.get('lang') : null,
      tab: sp ? sp.get('tab') : null,
      repo: sp ? sp.get('repo') : null,
      repoSection: sp ? sp.get('repo_section') : null,
    };
  }
  if (h.startsWith('#/auto')) {
    const qi = h.indexOf('?');
    const sp = new URLSearchParams(qi >= 0 ? h.slice(qi + 1) : '');
    // 启动器「运行自动化」深链：打开对应任务并接上这次执行的轮询
    return {
      page: 'auto',
      taskId: Number(sp.get('task')) || null,
      runId: Number(sp.get('run')) || null,
    };
  }
  if (h.startsWith('#/ssh')) return { page: 'ssh' };
  if (h.startsWith('#/videos')) {
    const qi = h.indexOf('?');
    const sp = new URLSearchParams(qi >= 0 ? h.slice(qi + 1) : '');
    return { page: 'videos', tool: sp.get('tool') || null };
  }
  const gm = h.match(/^#\/git(?:\?(.*))?$/);
  if (gm) {
    const sp = new URLSearchParams(gm[1] || '');
    const projectId = sp.get('project_id') || '';
    return { page: 'git', q: sp.get('q'), projectId: /^\d{1,15}$/.test(projectId) ? Number(projectId) : null,
             projectView: sp.get('view') === 'project', projectSection: sp.get('section') };
  }
  /* 报告独立菜单：kind/period 由左侧报告库与周期导航共同决定 */
  const rp = h.match(/^#\/reports(?:\?(.*))?$/);
  if (rp) {
    const sp = new URLSearchParams(rp[1] || '');
    return {
      page: 'reports',
      kind: sp.get('kind') || null,
      period: sp.get('period') || sp.get('day') || null,
      current: sp.get('current') === '1',
      refine: sp.get('refine') === '1',
      q: sp.get('q') || null,
      hl: sp.get('hl') || null,
    };
  }
  /* 旧「生成周报」入口：落到报告页的本期周报 */
  if (h.startsWith('#/generate')) {
    const qi = h.indexOf('?');
    const sp = new URLSearchParams(qi >= 0 ? h.slice(qi + 1) : '');
    return {
      page: 'reports',
      kind: sp.get('kind') || 'weekly',
      period: sp.get('period') || null,
      current: !sp.get('period'),
      refine: sp.get('refine') === '1',
      q: sp.get('q') || null,
      hl: sp.get('hl') || null,
    };
  }
  const mm = h.match(/^#\/m\/(\d+)/);
  if (mm) return { page: 'monitor', monitorId: Number(mm[1]) };
  if (h.startsWith('#/sites')) return { page: 'sites' };
  if (h.startsWith('#/ports')) {
    const qi = h.indexOf('?');
    const sp = new URLSearchParams(qi >= 0 ? h.slice(qi + 1) : '');
    return {
      page: 'ports',
      q: sp.get('q') || '',
      pid: sp.get('pid') ? Number(sp.get('pid')) : null,
    };
  }
  if (h.startsWith('#/settings')) {
    const qi = h.indexOf('?');
    const sp = new URLSearchParams(qi >= 0 ? h.slice(qi + 1) : '');
    return { page: 'settings', section: sp.get('section') || null };
  }
  if (h.startsWith('#/about')) return { page: 'about' };
  if (h.startsWith('#/changelog')) return { page: 'changelog' };
  return { page: 'home' };
}
