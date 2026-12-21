import React, { useEffect, useState } from 'react';
import { Button, Space, Spin } from 'antd';
import {
  CloseOutlined, CopyOutlined, EyeOutlined, FolderOpenOutlined, PlayCircleOutlined,
} from '@ant-design/icons';
import { api } from '../../lib/api.js';
import { fmIcon, fmKindLabel, fmtStamp } from '../../features/files/fmShared.jsx';
import { fmtBytes } from '../upload/constants.jsx';

const rawUrl = (p) => `/api/files/raw?path=${encodeURIComponent(p)}`;
const pdfThumbUrl = (p) => `/api/files/pdf-page?path=${encodeURIComponent(p)}&page=1&zoom=0.8`;

/** 右侧可选检视栏（Finder ⌘⇧P / Explorer Alt+P）：选中即看缩略图、属性、按需计算文件夹大小与快捷操作。 */
export default function FmInspector({
  entry, selectedCount, onClose, onPreview, onOpen, onReveal, onCopyPath,
}) {
  const [dirSize, setDirSize] = useState(null);
  const [dirBusy, setDirBusy] = useState(false);

  useEffect(() => {
    setDirSize(null);
    setDirBusy(false);
  }, [entry?.path]);

  const calcDirSize = async () => {
    if (!entry?.is_dir) return;
    setDirBusy(true);
    try {
      const d = await api('POST', '/api/files/dirsize', { path: entry.path });
      setDirSize(d);
    } catch {
      setDirSize({ error: true });
    } finally {
      setDirBusy(false);
    }
  };

  return (
    <aside className="fm-inspector" aria-label="文件检视栏">
      <div className="fm-ins-head">
        <span>信息预览</span>
        <Button size="small" type="text" icon={<CloseOutlined />} onClick={onClose} title="收起（Alt+P）" />
      </div>

      {!entry ? (
        <div className="fm-ins-empty">
          {selectedCount > 1 ? `已选中 ${selectedCount} 项` : '选中任意文件或文件夹查看详情'}
        </div>
      ) : (
        <div className="fm-ins-body fm-scroll">
          <div className="fm-ins-thumb">
            {entry.kind === 'image' ? (
              <img src={rawUrl(entry.path)} alt={entry.name} />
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
                  dirSize?.bytes != null ? (
                    `${fmtBytes(dirSize.bytes)}（${dirSize.files || 0} 个文件）`
                  ) : dirBusy ? (
                    <><Spin size="small" /> 计算中…</>
                  ) : (
                    <button type="button" className="fm-ins-link" onClick={calcDirSize}>
                      点击计算大小
                    </button>
                  )
                ) : fmtBytes(entry.size)}
              </dd>
            </div>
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
