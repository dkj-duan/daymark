import React, { useEffect, useState } from 'react';
import { App as AntApp, Spin } from 'antd';
import {
  AudioOutlined, CameraOutlined, CloudUploadOutlined, CodeOutlined, DiffOutlined,
  FilePdfOutlined, FileTextOutlined, InboxOutlined, PictureOutlined, QrcodeOutlined,
  RadarChartOutlined, ShareAltOutlined, VideoCameraOutlined,
} from '@ant-design/icons';
import { api } from '../lib/api.js';
import { setPendingDrop, stageDroppedFile } from '../lib/dropHandoff.js';

const IMG_EXT = /\.(png|jpe?g|webp|gif|bmp|svg)$/i;
const PDF_EXT = /\.pdf$/i;
const VID_EXT = /\.(mp4|mov|mkv|avi|webm|flv)$/i;
const AUD_EXT = /\.(mp3|wav|flac|m4a|ogg|aac|ncm)$/i;
const JSON_EXT = /\.(json|jsonl|ndjson)$/i;
const TEXT_EXT = /\.(md|markdown|txt|json|jsonl|csv|log|yml|yaml|xml|ini|toml|py|js|jsx|ts|tsx|go|rs|java|c|cpp|h|hpp|cs|php|rb|sh|ps1|bat|sql|css|scss|html?)$/i;
const HAR_EXT = /\.har$/i;

function actionsForFiles(files) {
  const first = files[0];
  const name = first?.name || '';
  const multi = files.length > 1;
  const list = [];
  if (HAR_EXT.test(name)) {
    list.push({ key: 'proxy', label: '前往网络抓包导入 HAR', icon: <RadarChartOutlined />, href: '#/proxy', handoff: false });
  } else if (IMG_EXT.test(name)) {
    list.push({ key: 'images', label: multi ? `图片处理工作台（${files.length} 张）` : '图片处理工作台', icon: <PictureOutlined />, href: '#/images', handoff: true });
    if (!multi) {
      list.push({ key: 'qr', label: '识别二维码', icon: <QrcodeOutlined />, href: '#/qr', handoff: true });
      list.push({ key: 'compare', label: '送入内容对比', icon: <DiffOutlined />, href: '#/compare', handoff: true });
      list.push({ key: 'ocr', label: '打开截图 OCR 页', icon: <CameraOutlined />, href: '#/screenshot', handoff: false });
    }
  } else if (PDF_EXT.test(name)) {
    list.push({ key: 'pdftools', label: multi ? `PDF 工具集（${files.length} 份）` : 'PDF 工具集', icon: <FilePdfOutlined />, href: '#/pdftools', handoff: true });
    list.push({ key: 'compare', label: '内容对比', icon: <DiffOutlined />, href: '#/compare', handoff: true });
    list.push({ key: 'pdf2cad', label: 'PDF 转 CAD', icon: <FilePdfOutlined />, href: '#/pdf2cad', handoff: false });
  } else if (VID_EXT.test(name)) {
    list.push({ key: 'videos', label: multi ? `视频处理工作台（${files.length} 个）` : '视频处理工作台', icon: <VideoCameraOutlined />, href: '#/videos', handoff: true });
  } else if (AUD_EXT.test(name)) {
    list.push({ key: 'audio', label: multi ? `音频处理工作台（${files.length} 个）` : '音频处理工作台', icon: <AudioOutlined />, href: '#/audio', handoff: true });
  } else if (JSON_EXT.test(name)) {
    list.push({ key: 'json', label: '在 JSON 工作台打开', icon: <CodeOutlined />, href: '#/json', handoff: true });
    list.push({ key: 'compare', label: '内容对比', icon: <DiffOutlined />, href: '#/compare', handoff: true });
  } else if (TEXT_EXT.test(name)) {
    if (!multi && first.size <= 512 * 1024) {
      list.push({ key: 'import-note', label: '直接导入为新笔记', icon: <FileTextOutlined />, direct: 'note' });
    }
    list.push({ key: 'compare', label: '内容对比', icon: <DiffOutlined />, href: '#/compare', handoff: true });
  }

  list.push({ key: 'inbox', label: '存入统一收件箱', icon: <InboxOutlined />, direct: 'inbox' });
  list.push({ key: 'upload', label: '上传到文件库（OSS）', icon: <CloudUploadOutlined />, href: '#/upload', memoryTarget: 'upload' });
  if (!IMG_EXT.test(name) && !PDF_EXT.test(name)) {
    list.push({ key: 'lan', label: '局域网直传', icon: <ShareAltOutlined />, href: '#/lan', stageTarget: 'lan' });
  }
  return list;
}

/* 全局外部文件拖放智能分流：仅在非上传/文件/笔记专属拖放页时出现 */
export default function GlobalDropOverlay({ page, go }) {
  const { message } = AntApp.useApp();
  const [dragging, setDragging] = useState(false);
  const [picked, setPicked] = useState(null);
  const [busyKey, setBusyKey] = useState('');

  const disabled = [
    'upload', 'files', 'notes', 'images', 'videos', 'audio', 'compare',
    'proxy', 'pdftools', 'pdf2cad', 'qr', 'json', 'devtools', 'ssh', 'lan', 'screenshot', 'auto',
  ].includes(page);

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
      const files = Array.from(e.dataTransfer?.files || []);
      if (!files.length) return;
      setPicked({
        files,
        name: files.length > 1 ? `${files[0].name} 等 ${files.length} 个文件` : files[0].name,
        actions: actionsForFiles(files),
      });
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

  const handleAction = async (act) => {
    if (!picked || busyKey) return;
    setBusyKey(act.key);
    try {
      const files = picked.files;
      if (act.direct === 'note') {
        const file = files[0];
        const body = await file.text();
        const title = (file.name || '导入文档').replace(/\.[^.]+$/, '').slice(0, 100);
        const res = await api('POST', '/api/notes', { title, body: body.slice(0, 200000), tags: '导入' });
        const uid = res?.uid || res?.note?.uid;
        setPicked(null);
        message.success(`已导入为笔记「${title}」`);
        go?.(uid ? `#/notes/${uid}` : '#/notes');
        return;
      }
      if (act.direct === 'inbox') {
        const first = files[0];
        if (files.length === 1 && TEXT_EXT.test(first.name) && first.size <= 100 * 1024) {
          const text = await first.text();
          const res = await api('POST', '/api/inbox', {
            source: 'quick',
            text: `${first.name}\n\n${text}`.slice(0, 99000),
          });
          setPicked(null);
          window.dispatchEvent(new Event('vigil-badges-refresh'));
          message.success('已存入统一收件箱');
          go?.(res?.item?.id ? `#/inbox/${res.item.id}` : '#/inbox');
          return;
        }
        const paths = [];
        for (const f of files.slice(0, 6)) {
          paths.push(await stageDroppedFile(f));
        }
        const res = await api('POST', '/api/inbox', {
          source: 'quick',
          text: `拖入文件：${picked.name}\n\n${paths.map((p) => `- ${p}`).join('\n')}`,
        });
        setPicked(null);
        window.dispatchEvent(new Event('vigil-badges-refresh'));
        message.success('文件已暂存并记录到统一收件箱');
        go?.(res?.item?.id ? `#/inbox/${res.item.id}` : '#/inbox');
        return;
      }
      if (act.memoryTarget) {
        setPendingDrop(act.memoryTarget, files);
        setPicked(null);
        go?.(act.href);
        return;
      }
      if (act.stageTarget) {
        const staged = [];
        for (const f of files.slice(0, 12)) {
          staged.push(await stageDroppedFile(f));
        }
        setPendingDrop(act.stageTarget, staged);
        setPicked(null);
        go?.(act.href);
        return;
      }
      if (act.handoff) {
        const staged = [];
        for (const f of files.slice(0, 12)) {
          staged.push(await stageDroppedFile(f));
        }
        const qs = staged.map((p) => `in=${encodeURIComponent(p)}`).join('&');
        const sep = act.href.includes('?') ? '&' : '?';
        setPicked(null);
        go?.(`${act.href}${sep}${qs}`);
        return;
      }
      setPicked(null);
      go?.(act.href);
    } catch (err) {
      message.error(err.message || '处理拖入文件失败');
    } finally {
      setBusyKey('');
    }
  };

  if (!dragging && !picked) return null;

  return (
    <div
      className={`global-drop-overlay${picked ? ' is-picker' : ''}`}
      role="dialog"
      aria-label="拖放文件分流"
      onClick={() => picked && !busyKey && setPicked(null)}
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
                  disabled={Boolean(busyKey)}
                  onClick={() => handleAction(act)}
                >
                  {busyKey === act.key ? <Spin size="small" /> : act.icon}
                  <span>{act.label}</span>
                </button>
              ))}
            </div>
            <button type="button" className="global-drop-cancel" disabled={Boolean(busyKey)}
              onClick={() => setPicked(null)}>
              取消
            </button>
          </>
        ) : (
          <>
            <CloudUploadOutlined className="global-drop-ico" />
            <div className="global-drop-title">松开即可带文件智能分流</div>
            <div className="global-drop-sub">支持图片 / PDF / 音视频 / JSON / 文档直传到对应工作台或收件箱</div>
          </>
        )}
      </div>
    </div>
  );
}
