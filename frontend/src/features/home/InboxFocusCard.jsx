import React, { useState } from 'react';
import { Tooltip } from 'antd';
import {
  ArrowRightOutlined,
  CheckOutlined,
  CheckSquareOutlined,
  FileTextOutlined,
  InboxOutlined,
} from '@ant-design/icons';
import dayjs from 'dayjs';

const SOURCE_LABEL = {
  quick: '速记',
  clipboard: '剪贴板',
  ocr: '识字',
  proxy: '抓包',
  ssh: '终端',
  trending: '热榜',
  lan: '互传',
  site: '监控',
  mshare: '快传',
};

function fmtShortTime(ts, now) {
  if (!ts) return '';
  const d = dayjs(ts);
  if (!d.isValid()) return '';
  if (now && d.isSame(now, 'day')) return d.format('HH:mm');
  return d.format('MM-DD');
}

export default function InboxFocusCard({ items = [], total = 0, now, onAction, go }) {
  const [busyId, setBusyId] = useState(null);

  const handleAction = async (e, item, action) => {
    e.stopPropagation();
    if (!onAction || busyId) return;
    setBusyId(item.id);
    try {
      await onAction(item, action);
    } finally {
      setBusyId(null);
    }
  };

  return (
    <section className={`hm-panel hm-inbox hm-enter${items.length === 0 ? ' is-empty' : ''}`} style={{ '--d': '150ms' }}>
      <div className="hm-panel-head">
        <div className="hm-panel-title-wrap">
          <h2>
            <InboxOutlined />
            待整理收件
            {total > 0 && <i className="hm-badge">{total}</i>}
          </h2>
        </div>
        <button type="button" className="hm-link" onClick={() => go('#/inbox')}>
          全部 <ArrowRightOutlined />
        </button>
      </div>

      {items.length > 0 ? (
        <div className="hm-inbox-list">
          {items.slice(0, 6).map((it) => {
            const src = SOURCE_LABEL[it.source] || '';
            const busy = busyId === it.id;
            const fullTip = src
              ? `[${src}] ${it.title || '未命名收件'}`
              : (it.title || '未命名收件');
            return (
              <div
                key={it.id}
                role="button"
                tabIndex={0}
                className={`hm-inbox-row${busy ? ' is-busy' : ''}`}
                onClick={() => go(`#/inbox/${it.id}`)}
                onKeyDown={(e) => {
                  if (e.key === 'Enter' || e.key === ' ') {
                    e.preventDefault();
                    go(`#/inbox/${it.id}`);
                  }
                }}
              >
                <span className={`hm-inbox-dot src-${it.source || 'quick'}`} aria-hidden="true" />
                <span className="hm-inbox-title" title={fullTip}>{it.title || '未命名收件'}</span>
                <span className="hm-inbox-time">{fmtShortTime(it.created_at, now)}</span>
                {onAction && (
                  <span className="hm-inbox-acts">
                    <Tooltip title="转为待办" placement="top" mouseEnterDelay={0.12}>
                      <button
                        type="button"
                        className="hm-inbox-act"
                        aria-label="转为待办"
                        disabled={busy}
                        onClick={(e) => handleAction(e, it, 'todo')}
                      >
                        <CheckSquareOutlined />
                      </button>
                    </Tooltip>
                    <Tooltip title="转为笔记" placement="top" mouseEnterDelay={0.12}>
                      <button
                        type="button"
                        className="hm-inbox-act"
                        aria-label="转为笔记"
                        disabled={busy}
                        onClick={(e) => handleAction(e, it, 'note')}
                      >
                        <FileTextOutlined />
                      </button>
                    </Tooltip>
                    <Tooltip title="归档（标记已处理）" placement="top" mouseEnterDelay={0.12}>
                      <button
                        type="button"
                        className="hm-inbox-act"
                        aria-label="归档"
                        disabled={busy}
                        onClick={(e) => handleAction(e, it, 'archive')}
                      >
                        <CheckOutlined />
                      </button>
                    </Tooltip>
                  </span>
                )}
              </div>
            );
          })}
        </div>
      ) : (
        <div className="hm-inbox-empty">
          <span className="hm-inbox-empty-ico"><CheckOutlined /></span>
          <span>收件箱已清空，保持轻松</span>
        </div>
      )}
    </section>
  );
}
