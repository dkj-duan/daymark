import React, { useLayoutEffect, useRef } from 'react';
import { Alert, Button, Pagination, Segmented, Spin } from 'antd';
import { ArrowLeftOutlined, RightOutlined } from '@ant-design/icons';
import '../styles/record-workspace.css';

export const WORKSPACE_PAGE_SIZE = 30;

export function useWorkspaceTransition(value, pending) {
  const lastShown = useRef(null);
  useLayoutEffect(() => {
    // 跨列表和详情两次请求时只保留最后一次已经渲染的内容。
    if (!pending) lastShown.current = value;
  }, [value, pending]);
  return pending ? lastShown.current : value;
}

export function WorkspaceIcon({ icon, tone = 'blue' }) {
  return <span className="rw-icon" data-tone={tone} aria-hidden="true">{icon}</span>;
}

export function WorkspaceDetailHead({ icon, tone, title, subtitle, status }) {
  return <header className="rw-detail-head">
    <WorkspaceIcon icon={icon} tone={tone} />
    <div className="rw-detail-title"><h2>{title}</h2><p>{subtitle}</p></div>
    <div className="rw-detail-status">{status}</div>
  </header>;
}

export function WorkspaceState({ icon, title, desc, loading = false }) {
  return <div className={`rw-state${loading ? ' is-loading' : ''}`}>
    {loading ? <Spin /> : <>
      <WorkspaceIcon icon={icon} />
      <p className="rw-state-title">{title}</p>
      {desc && <p className="rw-state-desc">{desc}</p>}
    </>}
  </div>;
}

export function WorkspaceError({ message, onRetry }) {
  return <Alert className="rw-error" type="error" showIcon message={message}
    action={<Button size="small" onClick={onRetry}>重试</Button>} />;
}

export function WorkspaceDetailPane({ selected, snapshot, pending, empty, onRetry, children }) {
  const next = snapshot?.result ? { id: selected, result: snapshot.result }
    : snapshot?.error ? null : { id: 'empty' };
  const shown = useWorkspaceTransition(next, pending);
  return <>
    {snapshot?.error && <WorkspaceError message={snapshot.error} onRetry={onRetry} />}
    {shown ? <div key={shown.id} className="rw-detail-view" aria-busy={pending} inert={pending ? '' : undefined}>
      {shown.result ? children(shown.result) : empty}
    </div> : pending && <WorkspaceState loading />}
  </>;
}

export function WorkspaceFilters({ label, value, options, onChange }) {
  return <Segmented block className="rw-filters" aria-label={label} value={value} options={options} onChange={onChange} />;
}

export function WorkspaceRow({ className = '', icon, tone, current, onClick, children, aside }) {
  return <button type="button" className={`rw-row ${className}`} aria-current={current ? 'true' : undefined} onClick={onClick}>
    <WorkspaceIcon icon={icon} tone={tone} />
    <span className="rw-row-main">{children}</span>
    {aside || <RightOutlined className="rw-chevron" aria-hidden="true" />}
  </button>;
}

export function WorkspaceList({ header, children, total, page, onPage, noun, pending = false }) {
  return <>
    <div className="rw-list-head">{header}</div>
    <div className="rw-list-view" inert={pending ? '' : undefined} aria-busy={pending || undefined}>
      {children}
      {total > 0 && <footer className="rw-list-foot">
        <span>{total} {noun}</span>
        {total > WORKSPACE_PAGE_SIZE && <Pagination size="small" current={page} pageSize={WORKSPACE_PAGE_SIZE}
          total={total} onChange={onPage} showSizeChanger={false} showLessItems />}
      </footer>}
    </div>
  </>;
}

export default function RecordWorkspace({ hasRouteSelection, listLabel, detailLabel, list, detail, onBack }) {
  return <div className="rw-container">
    <div className="rw-split" data-record-open={hasRouteSelection}>
      <section className="rw-list" aria-label={listLabel}>{list}</section>
      <section className="rw-detail" aria-label={detailLabel}>
        <div className="rw-back"><Button type="text" icon={<ArrowLeftOutlined />} onClick={onBack}>返回列表</Button></div>
        {detail}
      </section>
    </div>
  </div>;
}
