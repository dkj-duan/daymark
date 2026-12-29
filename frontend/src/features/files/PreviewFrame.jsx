import React, { useEffect, useRef, useState } from 'react';
import { CloseOutlined, CopyOutlined, ExpandOutlined, ExportOutlined, FolderOpenOutlined,
  InfoCircleOutlined, LeftOutlined, ReloadOutlined, RightOutlined, ShrinkOutlined } from '@ant-design/icons';
import { fmtBytes } from '../../pages/upload/constants.jsx';
import { fmIcon, fmKindLabel, fmtStamp } from './fmShared.jsx';
import FmPreview from './FmPreview.jsx';
import './preview-frame.css';

// 与后端 vigil/peek.py 的 preview_profile 口径一致：按文件类型自适应预览窗尺寸
export function previewProfile(file) {
  if (!file) return 'other';
  const kind = String(file.kind || '');
  const ext = String(file.ext || '').replace(/^\./, '').toLowerCase();
  if (kind === 'image') return 'image';
  if (kind === 'video') return 'video';
  if (kind === 'audio') return 'audio';
  if (kind === 'pdf') return 'pdf';
  if (kind === 'sqlite') return 'sqlite';
  if (kind === 'cad') return 'cad';
  if (kind === 'model3d') return 'model3d';
  if (kind === 'notebook') return 'notebook';
  if (kind === 'email') return 'email';
  if (kind === 'font') return 'font';
  if (kind === 'cert') return 'cert';
  if (kind === 'parquet') return 'table';
  if (kind === 'chm') return 'docx';
  if (kind === 'archive' || kind === 'zip') return 'archive';
  if (kind === 'table' || ['csv', 'tsv', 'tab', 'jsonl', 'ndjson'].includes(ext)) return 'table';
  if (['xlsx', 'xls', 'ods'].includes(ext)) return 'xlsx';
  if (['pptx', 'ppt', 'odp'].includes(ext)) return 'pptx';
  if (['docx', 'doc', 'rtf', 'odt'].includes(ext) || kind === 'office') return 'docx';
  if (kind === 'text' || kind === 'markdown') return 'text';
  return 'other';
}

class PreviewBoundary extends React.Component {
  state = { failed: false };
  static getDerivedStateFromError() { return { failed: true }; }
  render() {
    return this.state.failed ? <div className="pv-empty">无法渲染此文件，请刷新或使用默认程序打开</div> : this.props.children;
  }
}

export default function PreviewFrame({ file, position, total, onStep, onClose, onCopyPath,
  onOpen, onReveal, onDrag, onRefresh, onExpand, expanded, popup = false }) {
  const [details, setDetails] = useState(false);
  const [revision, setRevision] = useState(0);
  const root = useRef(null);
  const key = [file.path, file.mtime, file.size, revision].join('|');
  const [ready, setReady] = useState(key);
  const ext = String(file.ext || '').replace(/^\./, '').toLowerCase();
  const [icon] = fmIcon(file.kind, ext);
  const type = fmKindLabel(file.kind, ext);
  const profile = previewProfile(file);

  // 连按时立即更新标题，停止切换后再挂载渲染器。
  useEffect(() => {
    if (key === ready) return;
    const timer = setTimeout(() => setReady(key), 80);
    return () => clearTimeout(timer);
  }, [key, ready]);
  useEffect(() => {
    const previous = document.activeElement;
    root.current?.focus({ preventScroll: true });
    return () => previous?.focus?.({ preventScroll: true });
  }, []);

  const handleKey = e => {
    if (e.defaultPrevented || e.isComposing) return;
    const interactive = e.target.closest('input,textarea,select,button,a,video,audio,[contenteditable=true]');
    if (popup && e.key === 'F5' && !e.ctrlKey && !e.shiftKey) {
      e.preventDefault();
      if (!e.repeat) { setRevision(v => v + 1); onRefresh?.(); }
    } else if (popup && e.ctrlKey && e.shiftKey && e.key.toLowerCase() === 'c' && !interactive) {
      e.preventDefault();
      if (!e.repeat) onCopyPath(file);
    } else if (e.key === 'Escape' && details) {
      e.preventDefault();
      setDetails(false);
    } else if (e.key === 'Tab') {
      const controls = [...root.current.querySelectorAll('button:not([disabled]),input,a[href],textarea,select,[tabindex="0"]')];
      if (controls.length && (e.shiftKey ? [root.current, controls[0]].includes(e.target) : e.target === controls.at(-1))) {
        e.preventDefault();
        controls[e.shiftKey ? controls.length - 1 : 0].focus();
      }
    } else if (!interactive && e.key === 'Enter' && !e.repeat) {
      e.preventDefault();
      onOpen(file);
    }
  };
  const action = (title, icon, handler, label = '', props = {}) =>
    <button type="button" aria-label={title} title={title} onClick={handler} {...props}>
      {icon}{label && <span>{label}</span>}
    </button>;
  const handleHeadDoubleClick = (e) => {
    if (!onExpand) return;
    if (e.target.closest('button, a, input, select, textarea, nav')) return;
    onExpand();
  };
  return <section className="pv-frame" data-pv-kind={profile} ref={root} tabIndex={-1} role="dialog" aria-modal="true"
    aria-label={'预览 ' + file.name} onKeyDown={handleKey}>
    <header className="pv-head" onMouseDown={onDrag} onDoubleClick={handleHeadDoubleClick}>
      <span className="pv-icon">{icon}</span>
      <div className="pv-caption">
        <strong title={file.path}>{file.name}</strong>
        <small>{type} · {fmtBytes(file.size)}{file.mtime ? ' · ' + fmtStamp(file.mtime) : ''}</small>
      </div>
      <nav>
        {action('刷新预览', <ReloadOutlined />, () => { setRevision(v => v + 1); onRefresh?.(); })}
        {action('文件信息', <InfoCircleOutlined />, () => setDetails(!details), '', { 'aria-pressed': details })}
        {onExpand && action(expanded ? '还原窗口' : '放大窗口', expanded ? <ShrinkOutlined /> : <ExpandOutlined />, onExpand)}
        {action('关闭预览（Esc）', <CloseOutlined />, onClose)}
      </nav>
    </header>
    {details && <div className="pv-details">
      <b>类型</b><span>{type}{ext ? ' (.' + ext + ')' : ''}</span>
      <b>完整路径</b><span>{file.path}</span>
      {popup && <><b>快捷键</b><span>F5 刷新预览　Ctrl+Shift+C 复制路径　双击顶栏放大/还原</span></>}
      <b>文件大小</b><span>{Number(file.size || 0).toLocaleString()} 字节</span>
    </div>}
    <div className="pv-stage">
      {ready === key ? <PreviewBoundary key={key}><FmPreview file={file} /></PreviewBoundary>
        : <div className="pv-empty">正在切换…</div>}
    </div>
    <footer className="pv-foot">
      <nav>
        {action('上一个文件（Alt+←）', <LeftOutlined />, () => onStep(-1), '', { disabled: !(position > 1) })}
        <span className="pv-count" aria-live="polite">{position || 1} / {total || 1}</span>
        {action('下一个文件（Alt+→）', <RightOutlined />, () => onStep(1), '', { disabled: !(position < total) })}
      </nav>
      <small>{popup ? 'Alt + ← → 切换' : '← → 切换'}　Esc 关闭</small>
      <nav>
        {action('复制路径', <CopyOutlined />, () => onCopyPath(file), '', popup ? { title: '复制路径 · Ctrl+Shift+C' } : {})}
        {action('在文件夹中定位', <FolderOpenOutlined />, () => onReveal(file), '定位')}
        {action('用默认程序打开', <ExportOutlined />, () => onOpen(file), '打开', { className: 'pv-open' })}
      </nav>
    </footer>
  </section>;
}
