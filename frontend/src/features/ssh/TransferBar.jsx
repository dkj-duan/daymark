import React, { useEffect, useRef, useState } from 'react';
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
const fmtSpeed = (bs) => {
  if (!bs) return '';
  if (bs < 1024) return `${Math.round(bs)} B/s`;
  if (bs < 1024 * 1024) return `${(bs / 1024).toFixed(0)} KB/s`;
  return `${(bs / 1024 / 1024).toFixed(1)} MB/s`;
};
const fmtEta = (s) => {
  const n = Math.max(0, Math.round(s));
  if (n < 60) return `${n}s`;
  const m = Math.floor(n / 60);
  if (m < 60) return `${m} 分 ${n % 60} 秒`;
  return `${Math.floor(m / 60)} 时 ${m % 60} 分`;
};

/**
 * 一条传输进度（上传 / 下载共用）：图标 + 状态 + 当前文件 + 速度/剩余/总量 + 操作。
 * 后台任务在服务端跑，这里只做「看得见」：行高 32px，进度用贴底 2px 细线，
 * 多条传输（一上一下）会各自占一行，互不挤占文件表格。
 */
export default function TransferBar({ job, onCancel }) {
  const queued = job?.status === 'queued' || job?.status === 'starting';
  const running = job?.status === 'running';
  const done = job?.status === 'done';
  const failedCnt = job?.files_failed || (Array.isArray(job?.errors) ? job.errors.length : 0);
  const total = job?.files_total || 0;
  const doneCnt = (job?.files_done || 0) + (job?.files_skipped || 0);
  const transferred = job?.bytes_done != null ? job.bytes_done : (job?.bytes_sent || 0);
  const pct = Math.max(0, Math.min(100, Math.round(job?.percent || 0)));

  /* 速度：后端只给累计字节，用相邻两次状态的增量求瞬时值（指数平滑防抖）。
     非运行态归零，ETA = 剩余字节 / 速度。 */
  const [speed, setSpeed] = useState(0);
  const sampleRef = useRef({ t: 0, bytes: 0 });
  useEffect(() => {
    if (!running) {
      setSpeed(0);
      sampleRef.current = { t: 0, bytes: 0 };
      return;
    }
    const now = Date.now();
    const prev = sampleRef.current;
    if (!prev.t) {
      sampleRef.current = { t: now, bytes: transferred };
      return;
    }
    const dt = (now - prev.t) / 1000;
    if (dt < 0.25) return;
    const inst = Math.max(0, (transferred - prev.bytes) / dt);
    setSpeed((v) => (v > 0 ? v * 0.6 + inst * 0.4 : inst));
    sampleRef.current = { t: now, bytes: transferred };
  }, [running, transferred]);

  /* 成功不占地方：2.2s 后自动收起；失败/取消保留，等人看清原因。
     job 对象每次进度更新都是新引用，定时器只按稳定字段重置，
     否则上传还没结束、下载一刷新就把倒计时续上了。 */
  const cancelRef = useRef(onCancel);
  cancelRef.current = onCancel;
  const jobRef = useRef(job);
  jobRef.current = job;
  useEffect(() => {
    if (!done) return undefined;
    const t = setTimeout(() => cancelRef.current?.(jobRef.current, true), 2200);
    return () => clearTimeout(t);
  }, [done, job.kind, job.localId]);

  if (!job || !job.status || job.status === 'idle') return null;

  const remain = Math.max(0, (job.bytes_total || 0) - transferred);
  const eta = running && speed > 0 && remain > 0 ? remain / speed : 0;
  const tone = job.status === 'error' ? ' err'
    : done ? ' done'
      : job.status === 'cancelled' ? ' muted'
        : queued ? ' muted' : ' on';
  const errText = job.error || (job.errors && job.errors[0]) || '';
  const label = job.kind === 'down' ? '下载' : '上传';
  const statusText = {
    running: `${job.kind === 'down' ? '下载中' : '上传中'}`,
    queued: '排队中',
    starting: '准备中',
    done: `${label}完成`,
    error: `${label}失败`,
    cancelled: '已取消',
  }[job.status] || job.status;

  return (
    <div className={`ssh-up${tone}`} title={errText || undefined}>
      <span className="ico">
        {running || queued ? <LoadingOutlined />
          : done ? <CheckCircleFilled /> : <CloseCircleFilled />}
      </span>
      <b className="st">
        {statusText}
        {total ? ` ${doneCnt}/${total}` : ''}
      </b>
      {job.current ? (
        <span className="file" title={job.current}>{job.current}</span>
      ) : null}
      <span className="meta">
        {running && speed > 0 ? <i>{fmtSpeed(speed)}</i> : null}
        {running && eta > 0 ? <i>剩 {fmtEta(eta)}</i> : null}
        {job.bytes_total ? (
          <i>{fmtSize(transferred)} / {fmtSize(job.bytes_total)}</i>
        ) : null}
        {queued ? null : <b className="pct">{pct}%</b>}
      </span>
      {failedCnt > 0 && !running ? (
        <span className="bad">失败 {failedCnt}</span>
      ) : null}
      {running ? (
        <Tooltip title={job.kind === 'down' ? '取消下载' : '取消上传'}>
          <Button size="small" type="text" danger
            icon={<PauseOutlined />} onClick={() => onCancel?.(job)} />
        </Tooltip>
      ) : (
        <Tooltip title={queued ? '移出队列' : '收起'}>
          <Button size="small" type="text" icon={<CloseOutlined />}
            onClick={() => onCancel?.(job, true)} />
        </Tooltip>
      )}
      <span className="bar" aria-hidden>
        <i style={{ width: `${queued ? 0 : pct}%` }} />
      </span>
    </div>
  );
}
