import React, { useEffect, useMemo, useRef, useState } from 'react';
import { Button, Tooltip } from 'antd';
import {
  CheckCircleFilled, CloseCircleFilled, CloseOutlined,
  LoadingOutlined, PauseOutlined,
} from '@ant-design/icons';

const fmtSize = (n) => {
  if (n == null) return '—';
  if (n < 1024) return `${n} B`;
  if (n < 1024 * 1024) return `${(n / 1024).toFixed(1)} KB`;
  if (n < 1024 * 1024 * 1024) return `${(n / 1024 / 1024).toFixed(1)} MB`;
  return `${(n / 1024 / 1024 / 1024).toFixed(2)} GB`;
};

const statusText = (status) => ({
  queued: '等待中', starting: '准备中', running: '传输中', done: '已完成',
  error: '失败', cancelled: '已取消',
}[status] || '等待文件列表');

function FileProgress({ file }) {
  const total = Number(file.bytes_total ?? file.size ?? 0);
  const sent = Number(file.bytes_done || 0);
  const pct = file.status === 'done' || file.status === 'skipped' ? 100
    : total > 0 ? Math.min(100, Math.round(sent * 100 / total)) : 0;
  const state = file.status === 'running' ? '正在传输'
    : file.status === 'done' ? '完成'
      : file.status === 'skipped' ? '已跳过'
        : file.status === 'error' ? '失败'
          : file.status === 'cancelled' ? '已取消' : '等待中';
  return (
    <div className={`ssh-transfer-file ${file.status || 'queued'}`} title={file.error || file.name}>
      <div className="ssh-transfer-file-top">
        <span className="name">{file.name}</span>
        <span className="size">{state} · {fmtSize(file.size)}</span>
      </div>
      <div className="ssh-transfer-file-progress" aria-label={`${file.name} ${pct}%`}>
        <i style={{ width: `${pct}%` }} />
      </div>
      {file.error && <div className="ssh-transfer-file-error">{file.error}</div>}
    </div>
  );
}

export default function TransferBar({ job, onCancel }) {
  const queued = job?.status === 'queued' || job?.status === 'starting';
  const running = job?.status === 'running';
  const done = job?.status === 'done';
  const files = Array.isArray(job?.files) ? job.files : [];
  const orderedFiles = useMemo(() => {
    const active = [];
    const successful = [];
    files.forEach((file) => {
      if (file.status === 'done' || file.status === 'skipped') successful.push(file);
      else active.push(file);
    });
    return [...active, ...successful];
  }, [files]);
  const [visibleCount, setVisibleCount] = useState(40);
  useEffect(() => { setVisibleCount(40); }, [job?.localId, job?.job_id]);
  const fileDone = Number(job?.files_done || 0) + Number(job?.files_skipped || 0);
  const totalFiles = job?.files_total || files.length;
  const pct = Math.max(0, Math.min(100, Math.round(job?.percent || 0)));
  const stateLabel = job?.status === 'error' && fileDone > 0 && Number(job?.files_failed || 0) > 0
    ? '部分失败' : statusText(job?.status);

  const cancelRef = useRef(onCancel);
  cancelRef.current = onCancel;
  const jobRef = useRef(job);
  jobRef.current = job;
  useEffect(() => {
    if (!done) return undefined;
    const timer = setTimeout(() => cancelRef.current?.(jobRef.current, true), 5000);
    return () => clearTimeout(timer);
  }, [done, job.localId]);

  if (!job || !job.status || job.status === 'idle') return null;
  const kindLabel = job.kind === 'down' ? '下载' : job.kind === 'cross' ? '跨机直传' : '上传';
  const finished = ['done', 'error', 'cancelled'].includes(job.status);
  const Icon = running || queued ? LoadingOutlined
    : done ? CheckCircleFilled : CloseCircleFilled;
  const directory = job.kind === 'down' ? job.local_dir
    : job.kind === 'cross' ? (job.current || job.dst_path) : job.remote_dir;
  const fmtSpeed = (bps) => (bps > 0 ? `${fmtSize(bps)}/s` : '');
  const fmtEta = (sec) => (sec > 60 ? `${Math.floor(sec / 60)}m${sec % 60}s` : sec > 0 ? `${sec}s` : '');
  const crossSub = job.kind === 'cross'
    ? (job.stalled
      ? '等待远端响应 / 网络较慢…'
      : [
        `${fmtSize(job.bytes_done || 0)} / ${fmtSize(job.bytes_total || 0)}`,
        running && job.speed_bps > 0 ? fmtSpeed(job.speed_bps) : '',
        running && job.eta_sec > 0 ? `剩余 ${fmtEta(job.eta_sec)}` : '',
      ].filter(Boolean).join(' · '))
    : `${fileDone}/${totalFiles || 0} 个文件`;

  return (
    <section className={`ssh-transfer-job ${job.status}`} aria-label={`${kindLabel}任务`}>
      <header className="ssh-transfer-job-head">
        <span className={`ssh-transfer-job-icon ${job.status}`}><Icon /></span>
        <div className="ssh-transfer-job-title">
          <strong>{kindLabel}文件</strong>
          <span title={directory}>{directory || statusText(job.status)}</span>
        </div>
          <span className={`ssh-transfer-status ${job.status}`}>{stateLabel}</span>
        <Tooltip title={running ? `取消${kindLabel}` : '移除任务'}>
          <Button size="small" type="text" danger={running}
            icon={running ? <PauseOutlined /> : <CloseOutlined />}
            aria-label={running ? `取消${kindLabel}` : '移除任务'}
            onClick={() => onCancel?.(job, finished)} />
        </Tooltip>
      </header>
      <div className="ssh-transfer-summary">
        <span>{crossSub}</span>
        <strong>{queued ? '排队中' : `${pct}%`}</strong>
      </div>
      <div className={`ssh-transfer-progress ${job.status}`}><i style={{ width: `${queued ? 0 : pct}%` }} /></div>
      {job.error && <div className="ssh-transfer-error">{job.error}</div>}
      {job.kind !== 'cross' && (
      <div className="ssh-transfer-files">
        {orderedFiles.length ? orderedFiles.slice(0, visibleCount).map((file, index) => (
          <FileProgress key={`${file.name}-${index}`} file={file} />
        )) : <div className="ssh-transfer-empty">{finished ? '没有文件明细' : queued ? '任务启动后显示文件明细' : '正在准备文件列表…'}</div>}
        {files.length > visibleCount && (
          <button type="button" className="ssh-transfer-more"
            onClick={() => setVisibleCount((count) => count + 40)}>
            再显示 40 项 · 还剩 {files.length - visibleCount} 项
          </button>
        )}
      </div>
      )}
    </section>
  );
}
