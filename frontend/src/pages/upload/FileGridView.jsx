/* 文件库 · 网格视图：压矮磁贴卡片（2:1），悬停磁贴浮出操作层；
   上传中在磁贴底部走细进度条。磁贴渐变与工具箱图标块同一套语言。 */
import React from 'react';
import { Button, Progress, Tag, Tooltip } from 'antd';
import {
  DeleteOutlined, EditOutlined, FolderOpenOutlined, LinkOutlined,
} from '@ant-design/icons';
import { fmtTime } from '../../util.js';
import { fmtBytes, STATE_TAG, TYPE_GLYPH } from './constants.jsx';

export default function FileGridView({ rows, freshId, copiedId, onDetail, onCopy, onRemove }) {
  return (
    <div className="fl-grid">
      {rows.map((row) => (
        <article
          key={row.id}
          className={`fl-card type-${row.type}${freshId === row.id ? ' fresh' : ''}`}
        >
          <div
            className={`fl-tile${row.state === 'uploading' ? ' has-progress' : ''}`}
            role="button"
            tabIndex={0}
            aria-label={`打开 ${row.name} 详情`}
            onClick={() => onDetail(row)}
            onKeyDown={(e) => {
              if (e.key === 'Enter' || e.key === ' ') {
                e.preventDefault();
                onDetail(row);
              }
            }}
          >
            <span className="fl-tile-glyph" aria-hidden>{TYPE_GLYPH[row.type]}</span>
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
            {row.state !== 'uploading' && (
              <div className="fl-tile-overlay">
                {row.state === 'done' && row.url && (
                  <>
                    <Tooltip title={copiedId === row.id ? '已复制' : '复制链接'}>
                      <Button
                        size="small"
                        type="text"
                        className="fl-tile-btn"
                        icon={<LinkOutlined />}
                        onClick={(e) => { e.stopPropagation(); onCopy(row); }}
                      />
                    </Tooltip>
                    <Tooltip title="打开链接">
                      <Button
                        size="small"
                        type="text"
                        className="fl-tile-btn"
                        icon={<FolderOpenOutlined />}
                        href={row.url}
                        target="_blank"
                        onClick={(e) => e.stopPropagation()}
                      />
                    </Tooltip>
                  </>
                )}
                <Tooltip title="详情 / 编辑">
                  <Button
                    size="small"
                    type="text"
                    className="fl-tile-btn"
                    icon={<EditOutlined />}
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
                    onClick={(e) => { e.stopPropagation(); onRemove(row); }}
                  />
                </Tooltip>
              </div>
            )}
          </div>
          <div className="fl-card-body">
            <h4 className="fl-card-name" title={row.name}>{row.name}</h4>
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
      ))}
    </div>
  );
}
