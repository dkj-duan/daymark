/* 文件类型图标：扩展名 → 形状 / 格式徽标 / 颜色（唯一注册表）。
 *
 * 样式语言（对齐资源管理器的文件类型图标）：
 * - 图片 / 文档 / 压缩包 / 代码 / 音视频：文件轮廓 + 底部彩色格式徽标
 *   （PNG / JPG / PDF / DOC / ZIP / MP4 / SH …），图片因此直接显示自己的格式；
 * - 纯文本（txt / log / conf …）：带文本行的文件页；
 * - 未知扩展名：空白文件轮廓。
 *
 * 文件页 fmShared 的 CODE_EXTS 也从这里引——扩展名表只维护一份。
 */
import React from 'react';

export const CODE_EXTS = new Set(['js', 'mjs', 'cjs', 'jsx', 'ts', 'tsx', 'vue', 'svelte',
  'astro', 'mdx', 'py', 'java', 'kt', 'kts', 'dart', 'lua', 'swift', 'scala', 'r', 'pl',
  'c', 'cpp', 'h', 'hpp', 'go', 'rs', 'cs', 'php', 'rb', 'sql', 'sh', 'zsh', 'fish',
  'bat', 'ps1', 'psm1', 'cmd', 'html', 'htm', 'css', 'json', 'xml', 'yml', 'yaml',
  'gradle', 'groovy', 'tex', 'graphql', 'gql', 'proto', 'cmake', 'mk']);

const IMG_EXTS = new Set(['png', 'jpg', 'jpeg', 'gif', 'webp', 'bmp', 'svg', 'ico',
  'tif', 'tiff', 'avif', 'heic']);

const VID_EXTS = new Set(['mp4', 'mkv', 'mov', 'avi', 'wmv', 'flv', 'webm',
  'm4v', 'mpg', 'mpeg', 'rmvb']);

const AUD_EXTS = new Set(['mp3', 'wav', 'flac', 'aac', 'ogg', 'm4a', 'wma',
  'ape', 'opus', 'ncm']);

const ZIP_EXTS = new Set(['zip', 'rar', '7z', 'tar', 'gz', 'bz2', 'xz', 'tgz',
  'tbz2', 'zst', 'jar']);

const DOC_EXTS = new Set(['doc', 'docx', 'xls', 'xlsx', 'ppt', 'pptx']);

const MD_EXTS = new Set(['md', 'markdown']);

const TEXT_EXTS = new Set(['txt', 'log', 'conf', 'cfg', 'ini', 'env',
  'properties', 'csv', 'tsv', 'srt', 'ass', 'rst', 'lock', 'service']);

/* 徽标颜色：色板与全局设计令牌一致，深浅色主题自动适配 */
const C_IMG = 'var(--green)';
const C_JPG = 'var(--primary)';
const C_GIF = 'var(--purple)';
const C_SVG = 'var(--orange)';
const C_PIC = 'var(--cyan)';
const C_PDF = 'var(--red)';
const C_DOC = 'var(--primary)';
const C_ZIP = 'var(--orange)';
const C_CODE = 'var(--purple)';
const C_VID = 'var(--purple)';
const C_AUD = 'var(--cyan)';
const C_MD = 'var(--cyan)';

/** 取扩展名（小写、不带点）；点文件（.env）把点后当扩展名，无扩展名返回空串。 */
export function extOf(name) {
  const s = String(name || '');
  const i = s.lastIndexOf('.');
  return i >= 0 ? s.slice(i + 1).toLowerCase() : '';
}

function badgeFor(ext) {
  if (!ext) return null;
  const label = ext.toUpperCase();
  if (IMG_EXTS.has(ext)) {
    const color = ext === 'png' ? C_IMG
      : (ext === 'jpg' || ext === 'jpeg') ? C_JPG
        : ext === 'gif' ? C_GIF
          : ext === 'svg' ? C_SVG : C_PIC;
    return { label, color };
  }
  if (ext === 'pdf') return { label, color: C_PDF };
  if (DOC_EXTS.has(ext)) return { label, color: C_DOC };
  if (ZIP_EXTS.has(ext)) return { label, color: C_ZIP };
  if (MD_EXTS.has(ext)) return { label: 'MD', color: C_MD };
  if (VID_EXTS.has(ext)) return { label, color: C_VID };
  if (AUD_EXTS.has(ext)) return { label, color: C_AUD };
  if (CODE_EXTS.has(ext)) return { label, color: C_CODE };
  return null;   // 文本 / 未知：不用徽标
}

/** 文件类型图标（SVG，20px）。目录图标仍由调用方给 FolderFilled。 */
export function FileTypeIcon({ name }) {
  const ext = extOf(name);
  const badge = badgeFor(ext);
  const textLike = !badge && TEXT_EXTS.has(ext);
  const fs = badge ? (badge.label.length > 3 ? 5.2 : 6.8) : 0;
  return (
    <svg className={`ft-ico${textLike ? ' ft-text' : ''}`} viewBox="0 0 24 24"
      width="20" height="20" aria-hidden="true">
      <path className="ft-page"
        d="M6.2 2.6h7.1l4.5 4.5v14.3H6.2z" />
      <path className="ft-fold" d="M13.3 2.6v4.5h4.5" />
      {textLike && (
        <>
          <path className="ft-line" d="M8.8 11.4h6.4" />
          <path className="ft-line" d="M8.8 14.4h6.4" />
          <path className="ft-line" d="M8.8 17.4h4.4" />
        </>
      )}
      {badge && (
        <>
          <rect className="ft-badge" x="3.2" y="11.6" width="17.6" height="10"
            rx="2.4" style={{ fill: badge.color }} />
          <text className="ft-label" x="12" y="19.2" textAnchor="middle"
            fontSize={fs} fontFamily="ui-sans-serif, system-ui, sans-serif">
            {badge.label}
          </text>
        </>
      )}
    </svg>
  );
}
