/* 文件库 · 列表视图：文件管理器式紧凑行——渐变类型块（图片行显示
   OSS 缩略图）+ 名称/描述 + 大小/时间；可预览的文件点名称/磁贴直接
   预览，其余进详情；悬停行时右侧元信息切换为操作按钮。 */
import React from 'react';
import { Button, Progress, Tag, Tooltip } from 'antd';
import {
  DeleteOutlined, EditOutlined, EyeOutlined, FolderOpenOutlined, LinkOutlined,
} from '@ant-design/icons';
import { fmtTime } from '../../util.js';
import { fmtBytes, previewKindOf, STATE_TAG, TYPE_GLYPH } from './constants.jsx';

export default function FileListView({ rows, freshId, copiedId, onPreview, onDetail, onCopy, onRemove }) {
  return (
    <div className="fl-list" role="list">
      {rows.map((row) => {
        const kind = previewKindOf(row);
        const openRow = () => (kind ? onPreview(row) : onDetail(row));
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
              aria-label={kind ? `预览 ${row.name}` : `打开 ${row.name} 详情`}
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
                <h4 className={`fl-row-name${kind ? ' clickable' : ''}`}
                  title={kind ? `${row.name}（点击预览）` : row.name}
                  onClick={kind ? openRow : undefined}>{row.name}</h4>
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
                {kind && (
                  <Tooltip title="预览">
                    <Button
                      size="small"
                      type="text"
                      icon={<EyeOutlined />}
                      onClick={() => onPreview(row)}
                    />
                  </Tooltip>
                )}
                {row.state === 'done' && row.url && (
                  <>
                    <Tooltip title={copiedId === row.id ? '已复制' : '复制链接'}>
                      <Button
                        size="small"
                        type="text"
                        icon={<LinkOutlined />}
                        onClick={() => onCopy(row)}
                      />
                    </Tooltip>
                    <Tooltip title="打开链接">
                      <Button
                        size="small"
                        type="text"
                        icon={<FolderOpenOutlined />}
                        href={row.url}
                        target="_blank"
                      />
                    </Tooltip>
                  </>
                )}
                <Tooltip title="详情 / 编辑">
                  <Button
                    size="small"
                    type="text"
                    icon={<EditOutlined />}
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
