/* 文件库 · 列表视图：文件管理器式紧凑行——渐变类型块（图片行显示
   OSS 缩略图）+ 名称/描述 + 大小/时间。
   每行五个动作：查看详情（eye，done 行点开预览弹窗，其余打开编辑）、
   下载（签名 disposition 链接）、分享链接、编辑、删除；
   悬停行时右侧元信息切换为操作按钮。 */
import React from 'react';
import { Button, Progress, Tag, Tooltip } from 'antd';
import {
  DeleteOutlined, DownloadOutlined, EditOutlined, EyeOutlined,
  ShareAltOutlined,
} from '@ant-design/icons';
import { fmtTime } from '../../lib/util.js';
import { fmtBytes, STATE_TAG, TYPE_GLYPH } from './constants.jsx';

export default function FileListView({ rows, freshId, onPreview, onDetail, onShare, onRemove }) {
  return (
    <div className="fl-list" role="list">
      {rows.map((row) => {
        const done = row.state === 'done' && !!row.url;
        const openRow = () => (row.state === 'done' ? onPreview(row) : onDetail(row));
        return (
          <article
            key={row.id}
            role="listitem"
            className={`fl-row type-${row.type}${freshId === row.id ? ' fresh' : ''}`}
          >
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
            <div className="fl-row-main">
              <div className="fl-row-name-line">
                <h4 className="fl-row-name" title={row.name}>{row.name}</h4>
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
              <div className="fl-row-actions">
                {done && (
                  <>
                    <Tooltip title="查看详情">
                      <Button
                        size="small"
                        type="text"
                        icon={<EyeOutlined />}
                        aria-label="查看详情"
                        onClick={() => onPreview(row)}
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
                    <Tooltip title="分享链接">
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
            </div>
          </article>
        );
      })}
    </div>
  );
}
