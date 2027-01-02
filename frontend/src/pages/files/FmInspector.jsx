import React, { useEffect, useMemo, useState } from 'react';
import { Button, Space, Spin } from 'antd';
import {
  CloseOutlined, CopyOutlined, EyeOutlined, FolderOpenOutlined, PlayCircleOutlined,
} from '@ant-design/icons';
import { api } from '../../lib/api.js';
import { fmIcon, fmKindLabel, fmtStamp } from '../../features/files/fmShared.jsx';
import { fmtBytes } from '../upload/constants.jsx';

const rawUrl = (p) => `/api/files/raw?path=${encodeURIComponent(p)}`;
const thumbUrl = (p, ext) => (String(ext || '').toLowerCase() === '.svg'
  ? rawUrl(p)
  : `/api/files/thumb?path=${encodeURIComponent(p)}&size=480`);
const pdfThumbUrl = (p) => `/api/files/pdf-page?path=${encodeURIComponent(p)}&page=1&zoom=0.8`;

function fmtMediaDuration(sec) {
  const s = Math.max(0, Math.round(Number(sec) || 0));
  const h = Math.floor(s / 3600);
  const m = Math.floor((s % 3600) / 60);
  const r = s % 60;
  return h > 0
    ? `${h}:${String(m).padStart(2, '0')}:${String(r).padStart(2, '0')}`
    : `${m}:${String(r).padStart(2, '0')}`;
}

/** 右侧可选检视栏（Finder ⌘⇧P / Explorer Alt+P）：缩略图、多选汇总、按需目录大小与媒体元数据。 */
export default function FmInspector({
  entry, selectedCount, selectedEntries = [], onClose, onPreview, onOpen, onReveal, onCopyPath,
}) {
  const [dirSize, setDirSize] = useState(null);
  const [dirBusy, setDirBusy] = useState(false);
  const [mediaMeta, setMediaMeta] = useState(null);

  useEffect(() => {
    setDirSize(null);
    setDirBusy(false);
    setMediaMeta(null);
    if (!entry || entry.is_dir) return undefined;
    if (!['image', 'video', 'audio'].includes(entry.kind)) return undefined;
    if (entry.kind === 'image' && String(entry.ext || '').toLowerCase() === '.svg') return undefined;
    let alive = true;
    const ctrl = new AbortController();
    const endpoint = entry.kind === 'image'
      ? `/api/files/image-meta?path=${encodeURIComponent(entry.path)}`
      : `/api/files/media-probe?path=${encodeURIComponent(entry.path)}`;
    api('GET', endpoint, undefined, { signal: ctrl.signal })
      .then((d) => { if (alive) setMediaMeta(d); })
      .catch(() => {});
    return () => { alive = false; ctrl.abort(); };
  }, [entry?.path, entry?.is_dir, entry?.kind, entry?.ext]);

  const multiStats = useMemo(() => {
    if (selectedCount <= 1) return null;
    let files = 0;
    let dirs = 0;
    let bytes = 0;
    for (const it of selectedEntries) {
      if (it.is_dir) dirs += 1;
      else {
        files += 1;
        bytes += Number(it.size || 0);
      }
    }
    return { files, dirs, bytes };
  }, [selectedCount, selectedEntries]);

  const calcDirSize = async () => {
    if (!entry?.is_dir) return;
    setDirBusy(true);
    try {
      const d = await api('POST', '/api/files/dirsize', { dir: entry.path, fallback: true });
      setDirSize(d);
    } catch (e) {
      setDirSize({ error: e.message || '计算失败' });
    } finally {
      setDirBusy(false);
    }
  };

  const totalDirBytes = dirSize && !dirSize.error ? (dirSize.bytes ?? dirSize.total) : null;

  return (
    <aside className="fm-inspector" aria-label="文件检视栏">
      <div className="fm-ins-head">
        <span>信息预览</span>
        <Button size="small" type="text" icon={<CloseOutlined />} onClick={onClose} title="收起（Alt+P）" />
      </div>

      {!entry ? (
        <div className="fm-ins-empty">
          {multiStats ? (
            <div className="fm-ins-multi">
              <strong>已选中 {selectedCount} 项</strong>
              <span>
                {multiStats.files ? `${multiStats.files} 个文件（${fmtBytes(multiStats.bytes)}）` : ''}
                {multiStats.files && multiStats.dirs ? ' · ' : ''}
                {multiStats.dirs ? `${multiStats.dirs} 个文件夹` : ''}
              </span>
            </div>
          ) : '选中任意文件或文件夹查看详情'}
        </div>
      ) : (
        <div className="fm-ins-body fm-scroll">
          {multiStats && (
            <div className="fm-ins-multi-banner">
              已选 {selectedCount} 项 · {fmtBytes(multiStats.bytes)}
              {multiStats.dirs ? `（含 ${multiStats.dirs} 个文件夹）` : ''}
            </div>
          )}

          <div className="fm-ins-thumb">
            {entry.kind === 'image' ? (
              <img src={thumbUrl(entry.path, entry.ext)} alt={entry.name} />
            ) : entry.kind === 'pdf' ? (
              <img src={pdfThumbUrl(entry.path)} alt={entry.name} />
            ) : entry.kind === 'video' ? (
              <video src={rawUrl(entry.path)} muted preload="metadata" />
            ) : (() => {
              const [icon, tone] = fmIcon(entry.kind, entry.ext);
              return <span className={`fm-ins-ico fm-t-${tone}`}>{icon}</span>;
            })()}
          </div>

          <div className="fm-ins-name" title={entry.name}>{entry.name}</div>
          <div className="fm-ins-type">
            {entry.is_dir ? '文件夹' : fmKindLabel(entry.kind, entry.ext)}
            {selectedCount > 1 ? ` · 共选 ${selectedCount} 项` : ''}
          </div>

          <Space size={6} wrap className="fm-ins-acts">
            {!entry.is_dir && (
              <Button size="small" type="primary" icon={<EyeOutlined />} onClick={() => onPreview(entry)}>
                预览
              </Button>
            )}
            <Button size="small" icon={<PlayCircleOutlined />} onClick={() => onOpen(entry)}>打开</Button>
            <Button size="small" icon={<FolderOpenOutlined />} onClick={() => onReveal(entry)} title="在资源管理器中显示" />
            <Button size="small" icon={<CopyOutlined />} onClick={() => onCopyPath(entry)} title="复制路径" />
          </Space>

          <dl className="fm-ins-meta">
            <div>
              <dt>大小</dt>
              <dd>
                {entry.is_dir ? (
                  totalDirBytes != null ? (
                    `${fmtBytes(totalDirBytes)}（${dirSize.files || 0} 个文件${dirSize.truncated ? '+' : ''}）`
                  ) : dirBusy ? (
                    <><Spin size="small" /> 计算中…</>
                  ) : dirSize?.error ? (
                    <button type="button" className="fm-ins-link" onClick={calcDirSize}>
                      {dirSize.error}，点击重试
                    </button>
                  ) : (
                    <button type="button" className="fm-ins-link" onClick={calcDirSize}>
                      点击计算大小
                    </button>
                  )
                ) : fmtBytes(entry.size)}
              </dd>
            </div>
            {entry.kind === 'image' && mediaMeta?.width > 0 && (
              <div>
                <dt>分辨率</dt>
                <dd>{mediaMeta.width} × {mediaMeta.height}{mediaMeta.mode ? ` · ${mediaMeta.mode}` : ''}</dd>
              </div>
            )}
            {(entry.kind === 'video' || entry.kind === 'audio') && mediaMeta?.duration > 0 && (
              <div>
                <dt>时长</dt>
                <dd>
                  {fmtMediaDuration(mediaMeta.duration)}
                  {mediaMeta.width && mediaMeta.height ? ` · ${mediaMeta.width}×${mediaMeta.height}` : ''}
                </dd>
              </div>
            )}
            <div>
              <dt>修改时间</dt>
              <dd>{fmtStamp(entry.mtime)}</dd>
            </div>
            <div>
              <dt>扩展名</dt>
              <dd>{entry.is_dir ? '—' : (entry.ext || '无')}</dd>
            </div>
            <div>
              <dt>位置</dt>
              <dd className="fm-ins-path" title={entry.path}>{entry.path}</dd>
            </div>
          </dl>
        </div>
      )}
    </aside>
  );
}
