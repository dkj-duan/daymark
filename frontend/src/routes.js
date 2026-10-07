/**
 * 路由表 + hash 解析。新增页面的固定步骤：
 * 1. pages/ 下新建页面组件；
 * 2. 在 PAGES 注册 hash/label/icon；
 * 3. 需要进侧栏的，加入 MAIN_NAV_KEYS 或 BOTTOM_NAV_EXTRA；工具页进 TOOLBOX_TOOLS；
 * 4. parseHashRoute 补一条 hash 分支（含旧链接重定向）；
 * 5. App.jsx 的 lazy import + 页面渲染分支各加一行。
 */
import { createElement } from 'react';
import {
  HomeOutlined, FileTextOutlined, EditOutlined, CheckSquareOutlined, SnippetsOutlined,
  PictureOutlined, VideoCameraOutlined, DiffOutlined, ToolOutlined, GithubOutlined,
  GlobalOutlined, ApiOutlined, CloudUploadOutlined, CameraOutlined, SettingOutlined, InfoCircleOutlined, BookOutlined,
  VideoCameraAddOutlined, HistoryOutlined, PartitionOutlined,
  FilePdfOutlined, QrcodeOutlined, AudioOutlined, MobileOutlined, CodeOutlined,
} from '@ant-design/icons';

const ico = (C) => createElement(C);

export const PAGES = {
  home: { hash: '#/', label: '首页', icon: ico(HomeOutlined) },
  records: { hash: '#/records', label: '记录', icon: ico(FileTextOutlined) },
  notes: { hash: '#/notes', label: '笔记', icon: ico(EditOutlined) },
  novel: { hash: '#/novel', label: '小说', icon: ico(BookOutlined) },
  todo: { hash: '#/todo', label: '待办', icon: ico(CheckSquareOutlined) },
  clipboard: { hash: '#/clipboard', label: '剪贴板', icon: ico(SnippetsOutlined) },
  images: { hash: '#/images', label: '图片处理', icon: ico(PictureOutlined) },
  videos: { hash: '#/videos', label: '视频处理', icon: ico(VideoCameraOutlined) },
  compare: { hash: '#/compare', label: '内容对比', icon: ico(DiffOutlined) },
  toolbox: { hash: '#/toolbox', label: '工具箱', icon: ico(ToolOutlined) },
  git: { hash: '#/git', label: 'Git 项目', icon: ico(GithubOutlined) },
  sites: { hash: '#/sites', label: '网站监听', icon: ico(GlobalOutlined) },
  ports: { hash: '#/ports', label: '端口监听', icon: ico(ApiOutlined) },
  upload: { hash: '#/upload', label: '文件上传', icon: ico(CloudUploadOutlined) },
  screenshot: { hash: '#/screenshot', label: '截图 OCR', icon: ico(CameraOutlined) },
  record: { hash: '#/record', label: '屏幕录制', icon: ico(VideoCameraAddOutlined) },
  memory: { hash: '#/memory', label: '屏幕记忆', icon: ico(HistoryOutlined) },
  pdf2cad: { hash: '#/pdf2cad', label: 'PDF 转 CAD', icon: ico(PartitionOutlined) },
  pdftools: { hash: '#/pdftools', label: 'PDF 工具集', icon: ico(FilePdfOutlined) },
  qr: { hash: '#/qr', label: '二维码', icon: ico(QrcodeOutlined) },
  audio: { hash: '#/audio', label: '音频处理', icon: ico(AudioOutlined) },
  mshare: { hash: '#/mshare', label: '手机传文件', icon: ico(MobileOutlined) },
  ssh: { hash: '#/ssh', label: 'SSH 终端', icon: ico(CodeOutlined) },
};

/* 主导航：日报 / 开发日志 / 周报 合并为「记录」页，笔记独立成页；
   低频工具收进「工具箱」独立页，控制菜单长度 */
export const MAIN_NAV_KEYS = ['home', 'records', 'todo', 'notes', 'novel', 'clipboard', 'toolbox', 'git', 'ssh', 'sites'];
/* 底部组：设置 + 关于 */
export const BOTTOM_NAV_EXTRA = [
  { key: 'settings', hash: '#/settings', label: '设置', icon: ico(SettingOutlined) },
  { key: 'about', hash: '#/about', label: '关于', icon: ico(InfoCircleOutlined) },
];

/* 工具箱入口页：从工具箱进入时顶部显示返回条，Esc 也可返回 */
export const TOOLBOX_TOOLS = ['images', 'videos', 'compare', 'ports', 'upload', 'screenshot', 'record', 'memory', 'pdf2cad', 'pdftools', 'qr', 'audio', 'mshare'];

export function parseHash() {
  const base = parseHashRoute();
  // 从工具箱进入的工具页带 ?from=toolbox：工具页顶部显示返回按钮
  const from = /[?&]from=toolbox/.test(location.hash) ? 'toolbox' : null;
  return from ? { ...base, from } : base;
}

export function parseHashRoute() {
  const h = location.hash;
  const rm = h.match(/^#\/records(?:\?(.*))?$/);
  if (rm) {
    const sp = new URLSearchParams(rm[1] || '');
    /* 旧链接兼容：笔记曾是记录页的一个标签，重定向到独立笔记页 */
    if (sp.get('tab') === 'notes') {
      const fm = (sp.get('focus') || '').match(/^note-([\w\-]{8,64})$/);
      return { page: 'notes', uid: fm ? fm[1] : null, focus: sp.get('focus') || null, hl: sp.get('hl') || null };
    }
    return { page: 'records', tab: sp.get('tab') || null, day: sp.get('day') || null,
             q: sp.get('q') || null, focus: sp.get('focus') || null, hl: sp.get('hl') || null };
  }
  /* 小说（独立菜单页）：#/novel 书架 · #/novel/<uid> 工作台 */
  const nvm = h.match(/^#\/novel\/([\w\-]{8,64})$/);
  if (nvm) return { page: 'novel', uid: nvm[1] };
  if (h.startsWith('#/novel')) return { page: 'novel' };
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
    return { page: 'notes', uid: fm ? fm[1] : null, focus: sp.get('focus') || null, hl: sp.get('hl') || null };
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
    return { page: 'todo', q: sp.get('q') || '', openNew: sp.get('new') === '1' };
  }
  const cm2 = h.match(/^#\/clipboard\?q=([^&]+)/);
  if (h.startsWith('#/clipboard')) {
    return { page: 'clipboard', q: cm2 ? decodeURIComponent(cm2[1]) : '' };
  }
  if (h.startsWith('#/compare')) return { page: 'compare' };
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
  if (h.startsWith('#/qr')) return { page: 'qr' };
  if (h.startsWith('#/mshare')) return { page: 'mshare' };
  if (h.startsWith('#/ssh')) return { page: 'ssh' };
  if (h.startsWith('#/videos')) {
    const qi = h.indexOf('?');
    const sp = new URLSearchParams(qi >= 0 ? h.slice(qi + 1) : '');
    return { page: 'videos', tool: sp.get('tool') || null };
  }
  const gm = h.match(/^#\/git\?q=([^&]+)/);
  if (h.startsWith('#/git') || gm) return { page: 'git', q: gm ? decodeURIComponent(gm[1]) : null };
  if (h.startsWith('#/generate') || h.startsWith('#/reports')) {
    const qi = h.indexOf('?');
    const sp = new URLSearchParams(qi >= 0 ? h.slice(qi + 1) : '');
    return { page: 'records', tab: 'weekly', refine: sp.get('refine') === '1',
             q: sp.get('q'), focus: sp.get('focus') };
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
  return { page: 'home' };
}
