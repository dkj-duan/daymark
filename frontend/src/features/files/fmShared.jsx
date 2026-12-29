/* 文件管理共享工具：路径处理 / 类型图标注册表 / 时间格式化。
   图标注册表按「后端 kind + 扩展名细分」映射，加新类型只改这里一处。 */
import React from 'react';
import {
  BookOutlined, CodeOutlined, CompassOutlined, CustomerServiceOutlined,
  DatabaseOutlined, DeploymentUnitOutlined, FileExcelOutlined, FileImageOutlined,
  FileMarkdownOutlined, FilePdfOutlined, FilePptOutlined, FileTextOutlined,
  FileUnknownOutlined, FileWordOutlined, FileZipOutlined, FolderFilled,
  FontSizeOutlined, MailOutlined, SafetyCertificateOutlined, TableOutlined,
  VideoCameraOutlined,
} from '@ant-design/icons';
import { CODE_EXTS } from '../../lib/fileIcons.jsx';

const DOC_ICON = {
  docx: <FileWordOutlined />,
  doc: <FileWordOutlined />,
  odt: <FileWordOutlined />,
  rtf: <FileTextOutlined />,
  xlsx: <FileExcelOutlined />,
  xls: <FileExcelOutlined />,
  ods: <FileExcelOutlined />,
  pptx: <FilePptOutlined />,
  odp: <FilePptOutlined />,
};

/* 返回 [图标节点, tone 类名]；tone 供 CSS 上色（fm-t-*） */
export function fmIcon(kind, ext) {
  const e = String(ext || '').toLowerCase();
  if (kind === 'dir') return [<FolderFilled />, 'dir'];
  if (kind === 'image') return [<FileImageOutlined />, 'img'];
  if (kind === 'video') return [<VideoCameraOutlined />, 'vid'];
  if (kind === 'audio') return [<CustomerServiceOutlined />, 'aud'];
  if (kind === 'pdf') return [e === 'pdf' ? <FilePdfOutlined /> : <BookOutlined />, 'pdf'];
  if (kind === 'office') return [DOC_ICON[e] || <FileTextOutlined />, 'doc'];
  if (kind === 'sqlite') return [<DatabaseOutlined />, 'doc'];
  if (kind === 'font') return [<FontSizeOutlined />, 'md'];
  if (kind === 'cert') return [<SafetyCertificateOutlined />, 'txt'];
  if (kind === 'email') return [<MailOutlined />, 'doc'];
  if (kind === 'notebook') return [<CodeOutlined />, 'md'];
  if (kind === 'cad') return [<CompassOutlined />, 'img'];
  if (kind === 'model3d') return [<DeploymentUnitOutlined />, 'vid'];
  if (kind === 'parquet') return [<TableOutlined />, 'doc'];
  if (kind === 'chm') return [<BookOutlined />, 'doc'];
  if (kind === 'archive' || kind === 'zip') return [<FileZipOutlined />, 'zip'];
  if (kind === 'table') return [<FileExcelOutlined />, 'doc'];
  if (kind === 'markdown') return [<FileMarkdownOutlined />, 'md'];
  if (kind === 'text') return [CODE_EXTS.has(e) ? <CodeOutlined /> : <FileTextOutlined />, 'txt'];
  return [<FileUnknownOutlined />, 'other'];
}

/* 列表第二行的人类可读类型（图标已经有了形状，这里补文字） */
const KIND_LABEL = {
  dir: '文件夹', image: '图片', video: '视频', audio: '音频', pdf: 'PDF 文档',
  archive: '压缩包', zip: '压缩包', markdown: 'Markdown', text: '文本',
  office: 'Office 文档', table: '表格', sqlite: 'SQLite 数据库', font: '字体文件',
  cert: 'SSL 证书', email: '邮件', notebook: 'Jupyter Notebook', cad: 'CAD 图纸',
  model3d: '3D 模型', parquet: 'Parquet 数据表', chm: 'CHM 帮助文档', unknown: '二进制文件',
};
const OFFICE_LABEL = {
  docx: 'Word 文档', doc: 'Word 97-2003 文档', odt: 'OpenDocument 文档', rtf: 'RTF 富文本',
  xlsx: 'Excel 表格', xls: 'Excel 97-2003 表格', ods: 'OpenDocument 表格',
  pptx: 'PPT 演示', odp: 'OpenDocument 演示',
};
const PAGED_LABEL = {
  pdf: 'PDF 文档', epub: 'EPUB 电子书', xps: 'XPS 文档', oxps: 'OXPS 文档',
  cbz: 'CBZ 漫画包', fb2: 'FB2 电子书',
};

export function fmKindLabel(kind, ext) {
  const e = String(ext || '').toLowerCase().replace(/^\./, '');
  if (kind === 'office') return OFFICE_LABEL[e] || KIND_LABEL.office;
  if (kind === 'pdf') return PAGED_LABEL[e] || KIND_LABEL.pdf;
  if (kind === 'table') {
    if (e === 'jsonl' || e === 'ndjson') return 'JSON Lines';
    if (e === 'csv') return 'CSV 表格';
    if (e === 'tsv' || e === 'tab') return 'TSV 表格';
  }
  if (kind === 'text' && CODE_EXTS.has(e)) return '代码';
  return KIND_LABEL[kind] || KIND_LABEL.unknown;
}

export function baseName(p) {
  const s = String(p || '').replace(/[\\/]+$/, '');
  const i = Math.max(s.lastIndexOf('\\'), s.lastIndexOf('/'));
  return i >= 0 ? s.slice(i + 1) : s;
}

/* 长路径保尾截断：最有信息量的是尾段（…\msg\file\2026-09），
   别把尾部截掉——用户在搜索结果里就是靠它认位置 */
export function tailPath(path, max = 58) {
  const s = String(path || '');
  if (s.length <= max) return s;
  return '…' + s.slice(-(max - 1));
}

/* 名称高亮用的命中词：剔掉语法词（ext:/size:/内容: 这类），只留裸词 */
export function nameTokensOf(q) {
  return String(q || '').trim().split(/\s+/).filter((t) => t && !t.includes(':'));
}

export function joinPath(dir, name) {
  const d = String(dir || '');
  if (!d) return name;
  return d.endsWith('\\') || d.endsWith('/') ? d + name : `${d}\\${name}`;
}

/* 面包屑：盘符路径与 UNC 都拆成 [{label, path}]，根段可点回根 */
export function segmentsOf(path) {
  const norm = String(path || '').replace(/\//g, '\\').replace(/\\+$/, '');
  if (!norm) return [];
  let root = '';
  let rest = norm;
  const drive = norm.match(/^([A-Za-z]:)/);
  if (drive) {
    root = drive[1] + '\\';
    rest = norm.slice(drive[1].length).replace(/^\\+/, '');
  } else if (norm.startsWith('\\\\')) {
    const parts = norm.slice(2).split('\\').filter(Boolean);
    root = '\\\\' + parts.slice(0, 2).join('\\');
    rest = parts.slice(2).join('\\');
  } else {
    return [{ label: norm, path: norm }];
  }
  const out = [{ label: root, path: root }];
  let acc = root;
  for (const seg of rest.split('\\').filter(Boolean)) {
    acc = joinPath(acc, seg);
    out.push({ label: seg, path: acc });
  }
  return out;
}

export function fmtStamp(ms) {
  if (ms == null) return '—';
  const d = new Date(ms);
  const pad = (n) => String(n).padStart(2, '0');
  return `${d.getFullYear()}/${pad(d.getMonth() + 1)}/${pad(d.getDate())} `
    + `${pad(d.getHours())}:${pad(d.getMinutes())}`;
}

export function fmtDay(ms) {
  if (ms == null) return '—';
  const d = new Date(ms);
  const pad = (n) => String(n).padStart(2, '0');
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
}

/* 本会话收藏的路径（书签），localStorage 单键整存整取 */
const MARKS_KEY = 'vigil_fm_marks';

export function loadMarks() {
  try {
    const raw = JSON.parse(localStorage.getItem(MARKS_KEY) || '[]');
    return Array.isArray(raw) ? raw.filter((m) => m && m.path) : [];
  } catch {
    return [];
  }
}

export function saveMarks(marks) {
  try { localStorage.setItem(MARKS_KEY, JSON.stringify(marks)); } catch { /* 存不上不致命 */ }
}

/* 工具交棒消费后把 ?in= 从 hash 里摘掉（replaceState 不触发 hashchange，
   当前路由状态不受影响；下次经过此页（重新导航）不会重复触发） */
export function stripInParam() {
  if (!location.hash.includes('in=')) return;
  const qi = location.hash.indexOf('?');
  if (qi < 0) return;
  const sp = new URLSearchParams(location.hash.slice(qi + 1));
  sp.delete('in');
  const rest = sp.toString();
  history.replaceState(null, '', location.hash.slice(0, qi) + (rest ? `?${rest}` : ''));
}

/* ---------- 对比页 A/B 槽位（文件页「发去内容对比」与对比页共用一份口径） ----------
   槽位 = { text: {A,B}, image: {A,B} }，每槽 {text, path, name}——图片与文本各一组
   （对应对比页两个页签）。存 localStorage：对比页离开路由即卸载，跨目录收集
   （目录 1 发一个、目录 2 再发一个）必须活在组件外。 */
const CMP_SLOTS_KEY = 'vigil_cmp_slots';
const CMP_MODE_KEY = 'vigil_cmp_mode';
const CMP_IMG_EXTS = ['.png', '.jpg', '.jpeg', '.webp', '.gif', '.bmp'];

export function emptyCmpSlots() {
  const side = () => ({ text: '', path: '', name: '' });
  return { text: { A: side(), B: side() }, image: { A: side(), B: side() } };
}

export function loadCmpSlots() {
  try {
    const raw = JSON.parse(localStorage.getItem(CMP_SLOTS_KEY) || 'null');
    return raw && typeof raw === 'object' ? raw : emptyCmpSlots();
  } catch {
    return emptyCmpSlots();
  }
}

export function saveCmpSlots(slots) {
  try {
    localStorage.setItem(CMP_SLOTS_KEY, JSON.stringify({
      text: { A: slots.text.A, B: slots.text.B },
      image: { A: slots.image.A, B: slots.image.B },
    }));
  } catch { /* 存不上不致命 */ }
}

export function cmpSide(v) {
  return v && (v.path || v.text)
    ? { text: v.text || '', path: v.path || '', name: v.name || '' }
    : { text: '', path: '', name: '' };
}

export function cmpSlotEmpty(s) {
  return !s || (!s.path && !s.text);
}

/* 对比页当前页签（文本/图片/文件夹）：记住上次用的；重进时若它没内容、另一个有，就落有内容的 */
export function loadCmpMode() {
  try { return localStorage.getItem(CMP_MODE_KEY) || ''; } catch { return ''; }
}

export function saveCmpMode(mode) {
  try { localStorage.setItem(CMP_MODE_KEY, String(mode || '')); } catch { /* 存不上不致命 */ }
}

/* ---------- PDF 工具收集篮（文件页「发去 PDF 工具」跨目录累积，PDF 工具页消费） ----------
   和对比槽位同款思路：文件页不跳转只收集、右下角常驻卡点「去处理」去消费；
   PDF 工具页挂载时并入文件列表即清空（回文件页通知卡随之消失）。 */
const PDF_INBOX_KEY = 'vigil_pdf_inbox';

export function loadPdfInbox() {
  try {
    const raw = JSON.parse(localStorage.getItem(PDF_INBOX_KEY) || '[]');
    return Array.isArray(raw) ? raw.filter((p) => typeof p === 'string' && p) : [];
  } catch {
    return [];
  }
}

export function addPdfInbox(paths) {
  const list = loadPdfInbox();
  const seen = new Set(list.map((p) => p.toLowerCase()));
  for (const p of paths || []) {
    const s = String(p || '').trim();
    if (!s || seen.has(s.toLowerCase())) continue;
    seen.add(s.toLowerCase());
    list.push(s);
  }
  try { localStorage.setItem(PDF_INBOX_KEY, JSON.stringify(list)); } catch { /* 存不上不致命 */ }
  return list.length;
}

export function clearPdfInbox() {
  try { localStorage.removeItem(PDF_INBOX_KEY); } catch { /* 清不掉不致命 */ }
}

export function pdfInboxCounts() {
  const list = loadPdfInbox();
  const pdf = list.filter((p) => /\.pdf$/i.test(p)).length;
  return { total: list.length, pdf, img: list.length - pdf };
}

/* 逐条按类型填「第一个空槽」（A 空填 A、否则 B）。纯函数：文件页直接拿它写
   localStorage（单发不跳转时对比页不挂载），对比页拿它喂组件状态——两边同一口径。 */
export function placeCmpSlots(slots, paths) {
  let next = slots;
  let placed = 0;
  let leftover = 0;
  let mode = null;
  let side = null;
  for (const p of paths) {
    const path = String(p || '');
    if (!path) continue;
    const ext = path.toLowerCase().match(/\.[^\\/.]*$/)?.[0] || '';
    const m = CMP_IMG_EXTS.includes(ext) ? 'image' : 'text';
    const free = ['A', 'B'].find((s) => cmpSlotEmpty(next[m][s]));
    if (!free) { leftover += 1; continue; }
    next = {
      ...next,
      [m]: { ...next[m], [free]: { text: '', path, name: baseName(path) } },
    };
    placed += 1;
    mode = m;
    side = free;
  }
  const complete = mode
    ? !cmpSlotEmpty(next[mode].A) && !cmpSlotEmpty(next[mode].B)
    : false;
  return { next, placed, leftover, mode, side, complete };
}
