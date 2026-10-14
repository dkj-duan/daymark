/* 文件库 · 网格视图：压矮磁贴卡片（2:1），图片行磁贴显示 OSS 缩略图
   （加载失败回退渐变字形），悬停磁贴浮出操作层。
   每卡五个动作：查看详情 / 下载 / 分享链接 / 编辑 / 删除（done 行）；
   上传中在磁贴底部走细进度条。磁贴渐变与工具箱图标块同一套语言。 */
import React from 'react';
import { Button, Progress, Tag, Tooltip } from 'antd';
import {
  DeleteOutlined, DownloadOutlined, EditOutlined, EyeOutlined,
  ShareAltOutlined,
} from '@ant-design/icons';
import { fmtTime } from '../../lib/util.js';
import { fmtBytes, STATE_TAG, TYPE_GLYPH } from './constants.jsx';

export default function FileGridView({ rows, freshId, onPreview, onDetail, onShare, onRemove }) {
  return (
    <div className="fl-grid">
      {rows.map((row) => {
        const done = row.state === 'done' && !!row.url;
        const openRow = () => (row.state === 'done' ? onPreview(row) : onDetail(row));
        return (
          <article
            key={row.id}
            className={`fl-card type-${row.type}${freshId === row.id ? ' fresh' : ''}`}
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
                  {done && (
                    <>
                      <Tooltip title="查看详情">
                        <Button
                          size="small"
                          type="text"
                          className="fl-tile-btn"
                          icon={<EyeOutlined />}
                          aria-label="查看详情"
                          onClick={(e) => { e.stopPropagation(); onPreview(row); }}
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
                      <Tooltip title="分享链接">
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
        );
      })}
    </div>
  );
}
