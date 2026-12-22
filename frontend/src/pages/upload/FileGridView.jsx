/* 文件库 · 网格视图：缩略图磁贴卡片，支持批量勾选、一键复制链接与悬停操作层。 */
import React, { useState } from 'react';
import { App as AntApp, Button, Checkbox, Progress, Tag, Tooltip } from 'antd';
import {
  CheckOutlined, CopyOutlined, DeleteOutlined, DownloadOutlined, EditOutlined,
  EyeOutlined, ShareAltOutlined,
} from '@ant-design/icons';
import { fmtTime } from '../../lib/util.js';
import { fmtBytes, STATE_TAG, TYPE_GLYPH } from './constants.jsx';

export default function FileGridView({
  rows, freshId, selectMode, selectedIds, onToggleSelect,
  onPreview, onDetail, onShare, onRemove,
}) {
  const { message } = AntApp.useApp();
  const [copiedId, setCopiedId] = useState(null);

  const copyUrl = async (row, e) => {
    e.stopPropagation();
    if (!row.url) return;
    try {
      await navigator.clipboard.writeText(row.url);
      setCopiedId(row.id);
      setTimeout(() => setCopiedId((cur) => (cur === row.id ? null : cur)), 1500);
      message.success('已复制 24 小时直链');
    } catch {
      message.warning('复制失败');
    }
  };

  return (
    <div className="fl-grid">
      {rows.map((row) => {
        const done = row.state === 'done' && !!row.url;
        const checked = Boolean(selectedIds?.has(row.id));
        const openRow = () => {
          if (selectMode) {
            onToggleSelect?.(row.id);
            return;
          }
          if (row.state === 'done') onPreview(row);
          else onDetail(row);
        };
        return (
          <article
            key={row.id}
            className={`fl-card type-${row.type}${freshId === row.id ? ' fresh' : ''}${checked ? ' is-selected' : ''}`}
          >
            <div
              className={`fl-tile${row.state === 'uploading' ? ' has-progress' : ''}`}
              role="button"
              tabIndex={0}
              aria-label={row.state === 'done' ? `查看 ${row.name}` : `打开 ${row.name} 详情`}
              onClick={openRow}
              onKeyDown={(e) => {
                if (e.key === 'Enter' || e.key === ' ') {
                  e.preventDefault();
                  openRow();
                }
              }}
            >
              {selectMode && (
                <div className="fl-tile-check" onClick={(e) => e.stopPropagation()}>
                  <Checkbox checked={checked} onChange={() => onToggleSelect?.(row.id)} />
                </div>
              )}
              {row.thumb_url
                ? <img className="fl-tile-img" src={row.thumb_url} alt=""
                    loading="lazy"
                    onError={(e) => { e.currentTarget.style.display = 'none'; }} />
                : null}
              <span className={`fl-tile-glyph${row.thumb_url ? ' fl-tile-glyph-under' : ''}`}
                aria-hidden>{TYPE_GLYPH[row.type]}</span>
              {row.state !== 'done' && (
                <Tag className="fl-tile-state" color={STATE_TAG[row.state]?.color}>
                  {STATE_TAG[row.state]?.label}
                </Tag>
              )}
              {row.state === 'uploading' && (
                <>
                  <Progress
                    className="fl-tile-progress"
                    percent={row.progress || 0}
                    size="small"
                    showInfo={false}
                    status="active"
                  />
                  <span className="fl-tile-pct">{row.progress || 0}%</span>
                </>
              )}
              {!selectMode && row.state !== 'uploading' && (
                <div className="fl-tile-overlay">
                  {done && (
                    <>
                      <Tooltip title="预览">
                        <Button
                          size="small"
                          type="text"
                          className="fl-tile-btn"
                          icon={<EyeOutlined />}
                          aria-label="预览"
                          onClick={(e) => { e.stopPropagation(); onPreview(row); }}
                        />
                      </Tooltip>
                      <Tooltip title="复制直链">
                        <Button
                          size="small"
                          type="text"
                          className="fl-tile-btn"
                          icon={copiedId === row.id ? <CheckOutlined /> : <CopyOutlined />}
                          aria-label="复制直链"
                          onClick={(e) => copyUrl(row, e)}
                        />
                      </Tooltip>
                      <Tooltip title="下载">
                        <Button
                          size="small"
                          type="text"
                          className="fl-tile-btn"
                          icon={<DownloadOutlined />}
                          aria-label="下载"
                          href={row.download_url || row.url}
                          target="_blank"
                          onClick={(e) => e.stopPropagation()}
                        />
                      </Tooltip>
                      <Tooltip title="分享">
                        <Button
                          size="small"
                          type="text"
                          className="fl-tile-btn"
                          icon={<ShareAltOutlined />}
                          aria-label="分享链接"
                          onClick={(e) => { e.stopPropagation(); onShare(row); }}
                        />
                      </Tooltip>
                    </>
                  )}
                  <Tooltip title="编辑">
                    <Button
                      size="small"
                      type="text"
                      className="fl-tile-btn"
                      icon={<EditOutlined />}
                      aria-label="编辑"
                      onClick={(e) => { e.stopPropagation(); onDetail(row); }}
                    />
                  </Tooltip>
                  <Tooltip title="删除">
                    <Button
                      size="small"
                      type="text"
                      className="fl-tile-btn"
                      danger
                      icon={<DeleteOutlined />}
                      aria-label="删除"
                      onClick={(e) => { e.stopPropagation(); onRemove(row); }}
                    />
                  </Tooltip>
                </div>
              )}
            </div>
            <div className="fl-card-body">
              <h4
                className={`fl-card-name${done ? ' clickable' : ''}`}
                title={row.name}
                onClick={openRow}
              >
                {row.name}
              </h4>
              <p className="fl-card-desc" title={row.desc}>
                {row.desc || <span className="fl-no-desc">未填写描述</span>}
              </p>
              {row.state === 'error' && row.error && (
                <p className="fl-card-err" title={row.error}>{row.error}</p>
              )}
              <div className="fl-card-meta">
                <span>{fmtBytes(row.size)}</span>
                <span>{fmtTime(row.created_at)}</span>
              </div>
            </div>
          </article>
        );
      })}
    </div>
  );
}
