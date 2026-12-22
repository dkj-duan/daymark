/* 文件库 · 列表视图：支持批量勾选、一键复制链接、预览/下载/分享/编辑/删除。 */
import React, { useState } from 'react';
import { App as AntApp, Button, Checkbox, Progress, Tag, Tooltip } from 'antd';
import {
  CheckOutlined, CopyOutlined, DeleteOutlined, DownloadOutlined, EditOutlined,
  EyeOutlined, ShareAltOutlined,
} from '@ant-design/icons';
import { fmtTime } from '../../lib/util.js';
import { fmtBytes, STATE_TAG, TYPE_GLYPH } from './constants.jsx';

export default function FileListView({
  rows, freshId, selectMode, selectedIds, onToggleSelect,
  onPreview, onDetail, onShare, onRemove,
}) {
  const { message } = AntApp.useApp();
  const [copiedId, setCopiedId] = useState(null);

  const copyUrl = async (row) => {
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
    <div className="fl-list" role="list">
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
            role="listitem"
            className={`fl-row type-${row.type}${freshId === row.id ? ' fresh' : ''}${checked ? ' is-selected' : ''}`}
          >
            {selectMode && (
              <Checkbox
                checked={checked}
                onChange={() => onToggleSelect?.(row.id)}
                className="fl-row-check"
              />
            )}
            <button
              type="button"
              className="fl-row-tile"
              onClick={openRow}
              aria-label={row.state === 'done' ? `查看 ${row.name}` : `打开 ${row.name} 详情`}
            >
              {row.thumb_url
                ? <img className="fl-tile-img" src={row.thumb_url} alt=""
                    loading="lazy"
                    onError={(e) => { e.currentTarget.style.display = 'none'; }} />
                : null}
              <span className={`fl-tile-glyph${row.thumb_url ? ' fl-tile-glyph-under' : ''}`}
                aria-hidden>{TYPE_GLYPH[row.type]}</span>
            </button>
            <div className="fl-row-main" onClick={selectMode ? openRow : undefined}>
              <div className="fl-row-name-line">
                <h4
                  className={`fl-row-name${done ? ' clickable' : ''}`}
                  title={row.name}
                  onClick={openRow}
                >
                  {row.name}
                </h4>
                {row.state !== 'done' && (
                  <Tag className="fl-row-state" color={STATE_TAG[row.state]?.color}>
                    {STATE_TAG[row.state]?.label}
                  </Tag>
                )}
              </div>
              <p className="fl-row-desc" title={row.desc}>
                {row.desc || <span className="fl-no-desc">未填写描述</span>}
              </p>
              {row.state === 'uploading' && (
                <Progress
                  className="fl-row-progress"
                  percent={row.progress || 0}
                  size="small"
                  status="active"
                />
              )}
              {row.state === 'error' && row.error && (
                <p className="fl-row-err" title={row.error}>{row.error}</p>
              )}
            </div>
            <div className="fl-row-side">
              <span className="fl-row-meta">
                <span>{fmtBytes(row.size)}</span>
                <span className="fl-row-sep">·</span>
                <span className="fl-row-time">{fmtTime(row.created_at)}</span>
              </span>
              {!selectMode && (
                <div className="fl-row-actions">
                  {done && (
                    <>
                      <Tooltip title="预览">
                        <Button
                          size="small"
                          type="text"
                          icon={<EyeOutlined />}
                          aria-label="预览"
                          onClick={() => onPreview(row)}
                        />
                      </Tooltip>
                      <Tooltip title="复制直链">
                        <Button
                          size="small"
                          type="text"
                          style={copiedId === row.id ? { color: 'var(--green)' } : undefined}
                          icon={copiedId === row.id ? <CheckOutlined /> : <CopyOutlined />}
                          aria-label="复制直链"
                          onClick={() => copyUrl(row)}
                        />
                      </Tooltip>
                      <Tooltip title="下载">
                        <Button
                          size="small"
                          type="text"
                          icon={<DownloadOutlined />}
                          aria-label="下载"
                          href={row.download_url || row.url}
                          target="_blank"
                        />
                      </Tooltip>
                      <Tooltip title="分享二维码 / 链接">
                        <Button
                          size="small"
                          type="text"
                          icon={<ShareAltOutlined />}
                          aria-label="分享链接"
                          onClick={() => onShare(row)}
                        />
                      </Tooltip>
                    </>
                  )}
                  <Tooltip title="编辑">
                    <Button
                      size="small"
                      type="text"
                      icon={<EditOutlined />}
                      aria-label="编辑"
                      onClick={() => onDetail(row)}
                    />
                  </Tooltip>
                  {row.state !== 'uploading' && (
                    <Tooltip title="删除">
                      <Button
                        size="small"
                        type="text"
                        danger
                        icon={<DeleteOutlined />}
                        aria-label="删除"
                        onClick={() => onRemove(row)}
                      />
                    </Tooltip>
                  )}
                </div>
              )}
            </div>
          </article>
        );
      })}
    </div>
  );
}
