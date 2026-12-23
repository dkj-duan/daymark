import React, { useEffect, useState } from 'react';
import {
  CameraOutlined, CloudUploadOutlined, DiffOutlined, FilePdfOutlined,
  FileTextOutlined, PictureOutlined, RadarChartOutlined, ShareAltOutlined,
  VideoCameraOutlined, AudioOutlined,
} from '@ant-design/icons';

const IMG_EXT = /\.(png|jpe?g|webp|gif|bmp|svg)$/i;
const PDF_EXT = /\.pdf$/i;
const VID_EXT = /\.(mp4|mov|mkv|avi|webm|flv)$/i;
const AUD_EXT = /\.(mp3|wav|flac|m4a|ogg|aac|ncm)$/i;
const DOC_EXT = /\.(md|markdown|txt|json|csv|log|yml|yaml)$/i;
const HAR_EXT = /\.har$/i;

function actionsForFile(file) {
  const name = file?.name || '';
  if (HAR_EXT.test(name)) {
    return [
      { key: 'proxy', label: '前往网络抓包导入 HAR', icon: <RadarChartOutlined />, href: '#/proxy' },
    ];
  }
  if (IMG_EXT.test(name)) {
    return [
      { key: 'ocr', label: '截图 OCR 识别', icon: <CameraOutlined />, href: '#/screenshot' },
      { key: 'images', label: '图片处理工作台', icon: <PictureOutlined />, href: '#/images' },
      { key: 'upload', label: '上传到文件库', icon: <CloudUploadOutlined />, href: '#/upload' },
    ];
  }
  if (PDF_EXT.test(name)) {
    return [
      { key: 'pdftools', label: 'PDF 工具集', icon: <FilePdfOutlined />, href: '#/pdftools' },
      { key: 'pdf2cad', label: 'PDF 转 CAD', icon: <FilePdfOutlined />, href: '#/pdf2cad' },
    ];
  }
  if (VID_EXT.test(name)) {
    return [
      { key: 'videos', label: '视频处理工作台', icon: <VideoCameraOutlined />, href: '#/videos' },
      { key: 'upload', label: '上传到文件库', icon: <CloudUploadOutlined />, href: '#/upload' },
    ];
  }
  if (AUD_EXT.test(name)) {
    return [
      { key: 'audio', label: '音频处理工作台', icon: <AudioOutlined />, href: '#/audio' },
      { key: 'upload', label: '上传到文件库', icon: <CloudUploadOutlined />, href: '#/upload' },
    ];
  }
  if (DOC_EXT.test(name)) {
    return [
      { key: 'notes', label: '打开笔记', icon: <FileTextOutlined />, href: '#/notes' },
      { key: 'compare', label: '内容对比', icon: <DiffOutlined />, href: '#/compare' },
      { key: 'upload', label: '上传到文件库', icon: <CloudUploadOutlined />, href: '#/upload' },
    ];
  }
  return [
    { key: 'upload', label: '上传到文件库（OSS）', icon: <CloudUploadOutlined />, href: '#/upload' },
    { key: 'lan', label: '局域网直传', icon: <ShareAltOutlined />, href: '#/lan' },
  ];
}

/* 全局外部文件拖放智能分流：仅在非上传/文件/笔记专属拖放页时出现 */
export default function GlobalDropOverlay({ page, go }) {
  const [dragging, setDragging] = useState(false);
  const [picked, setPicked] = useState(null);

  const disabled = ['upload', 'files', 'notes', 'images', 'videos', 'audio', 'compare', 'proxy', 'pdftools', 'qr'].includes(page);

  useEffect(() => {
    if (disabled) {
      setDragging(false);
      return undefined;
    }
    let depth = 0;
    const hasFiles = (e) => Array.from(e.dataTransfer?.types || []).includes('Files');
    const onEnter = (e) => {
      if (!hasFiles(e)) return;
      depth += 1;
      setDragging(true);
    };
    const onOver = (e) => {
      if (!hasFiles(e)) return;
      e.preventDefault();
    };
    const onLeave = (e) => {
      if (!hasFiles(e)) return;
      depth = Math.max(0, depth - 1);
      if (depth === 0) setDragging(false);
    };
    const onDrop = (e) => {
      if (!hasFiles(e)) return;
      e.preventDefault();
      depth = 0;
      setDragging(false);
      const first = e.dataTransfer?.files?.[0];
      if (!first) return;
      setPicked({ name: first.name, size: first.size, actions: actionsForFile(first) });
    };
    window.addEventListener('dragenter', onEnter);
    window.addEventListener('dragover', onOver);
    window.addEventListener('dragleave', onLeave);
    window.addEventListener('drop', onDrop);
    return () => {
      window.removeEventListener('dragenter', onEnter);
      window.removeEventListener('dragover', onOver);
      window.removeEventListener('dragleave', onLeave);
      window.removeEventListener('drop', onDrop);
    };
  }, [disabled]);

  if (!dragging && !picked) return null;

  return (
    <div
      className={`global-drop-overlay${picked ? ' is-picker' : ''}`}
      role="dialog"
      aria-label="拖放文件分流"
      onClick={() => picked && setPicked(null)}
    >
      <div className="global-drop-card" onClick={(e) => e.stopPropagation()}>
        {picked ? (
          <>
            <div className="global-drop-title">选择处理方式</div>
            <div className="global-drop-sub">{picked.name}</div>
            <div className="global-drop-actions">
              {picked.actions.map((act) => (
                <button
                  key={act.key}
                  type="button"
                  className="global-drop-btn"
                  onClick={() => {
                    setPicked(null);
                    go?.(act.href);
                  }}
                >
                  {act.icon}
                  <span>{act.label}</span>
                </button>
              ))}
            </div>
            <button type="button" className="global-drop-cancel" onClick={() => setPicked(null)}>
              取消
            </button>
          </>
        ) : (
          <>
            <CloudUploadOutlined className="global-drop-ico" />
            <div className="global-drop-title">松开即可智能分流</div>
            <div className="global-drop-sub">支持图片 / PDF / 音视频 / HAR / 文档 / 任意文件</div>
          </>
        )}
      </div>
    </div>
  );
}
