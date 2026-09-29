/* 文件库 · 网格视图：压矮磁贴卡片（2:1），图片行磁贴显示 OSS 缩略图
   （加载失败回退渐变字形），悬停磁贴浮出操作层；可预览的文件点磁贴
   直接预览，其余进详情。上传中在磁贴底部走细进度条。
   磁贴渐变与工具箱图标块同一套语言。 */
import React from 'react';
import { Button, Progress, Tag, Tooltip } from 'antd';
import {
  DeleteOutlined, EditOutlined, EyeOutlined, FolderOpenOutlined, LinkOutlined,
} from '@ant-design/icons';
import { fmtTime } from '../../util.js';
import { fmtBytes, previewKindOf, STATE_TAG, TYPE_GLYPH } from './constants.jsx';

export default function FileGridView({ rows, freshId, copiedId, onPreview, onDetail, onCopy, onRemove }) {
  return (
    <div className="fl-grid">
      {rows.map((row) => {
        const kind = previewKindOf(row);
        const openRow = () => (kind ? onPreview(row) : onDetail(row));
        return (
          <article
            key={row.id}
            className={`fl-card type-${row.type}${freshId === row.id ? ' fresh' : ''}`}
          >
            <div
              className={`fl-tile${row.state === 'uploading' ? ' has-progress' : ''}`}
              role="button"
              tabIndex={0}
              aria-label={kind ? `预览 ${row.name}` : `打开 ${row.name} 详情`}
              onClick={openRow}
              onKeyDown={(e) => {
                if (e.key === 'Enter' || e.key === ' ') {
                  e.preventDefault();
                  openRow();
                }
              }}
            >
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
              {row.state !== 'uploading' && (
                <div className="fl-tile-overlay">
                  {kind && (
                    <Tooltip title="预览">
                      <Button
                        size="small"
                        type="text"
                        className="fl-tile-btn"
                        icon={<EyeOutlined />}
                        onClick={(e) => { e.stopPropagation(); onPreview(row); }}
                      />
                    </Tooltip>
                  )}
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
              <h4 className={`fl-card-name${kind ? ' clickable' : ''}`}
                title={kind ? `${row.name}（点击预览）` : row.name}
                onClick={kind ? openRow : undefined}>{row.name}</h4>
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
