/* 文件库 · 列表视图：文件管理器式紧凑行——渐变类型块 + 名称/描述 +
   大小/时间；悬停行时右侧元信息切换为操作按钮。 */
import React from 'react';
import { Button, Progress, Tag, Tooltip } from 'antd';
import {
  DeleteOutlined, EditOutlined, FolderOpenOutlined, LinkOutlined,
} from '@ant-design/icons';
import { fmtTime } from '../../util.js';
import { fmtBytes, STATE_TAG, TYPE_GLYPH } from './constants.jsx';

export default function FileListView({ rows, freshId, copiedId, onDetail, onCopy, onRemove }) {
  return (
    <div className="fl-list" role="list">
      {rows.map((row) => (
        <article
          key={row.id}
          role="listitem"
          className={`fl-row type-${row.type}${freshId === row.id ? ' fresh' : ''}`}
        >
          <button
            type="button"
            className="fl-row-tile"
            onClick={() => onDetail(row)}
            aria-label={`打开 ${row.name} 详情`}
          >
            {TYPE_GLYPH[row.type]}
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
      ))}
    </div>
  );
}
