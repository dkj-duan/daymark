import React from 'react';
import { Alert, Button, Input, Modal, Progress, Space } from 'antd';
import {
  AudioOutlined, CheckCircleOutlined, ClockCircleOutlined, CloseCircleOutlined, DeleteOutlined,
  ExclamationCircleOutlined, FileOutlined, FilePdfOutlined, FolderOpenOutlined, FolderOutlined,
  SyncOutlined, VideoCameraOutlined,
} from '@ant-design/icons';
import { WorkspaceDetailHead, WorkspaceIcon } from '../../components/RecordWorkspace.jsx';
import DownloadButton from '../../components/DownloadButton.jsx';
import { fmtDuration, fmtTime } from '../../lib/util.js';
import { MEDIA_TOOL_LABELS } from './toolLabels.js';

export const MEDIA_TASKS_ENDPOINT = '/api/media-tasks';
const KINDS = {
  audio: { label: '音频', tone: 'purple', icon: <AudioOutlined /> },
  video: { label: '视频', tone: 'blue', icon: <VideoCameraOutlined /> },
  pdf: { label: 'PDF', tone: 'red', icon: <FilePdfOutlined /> },
};
const FALLBACK_KIND = { label: '媒体', tone: 'blue', icon: <FileOutlined /> };
const STATUS = {
  queued: { label: '排队中', icon: <ClockCircleOutlined /> },
  running: { label: '进行中', icon: <SyncOutlined /> },
  done: { label: '已完成', icon: <CheckCircleOutlined /> },
  error: { label: '失败', icon: <ExclamationCircleOutlined /> },
  cancelled: { label: '已取消', icon: <CloseCircleOutlined /> },
  interrupted: { label: '已中断', icon: <ExclamationCircleOutlined /> },
};
const FALLBACK_STATUS = { label: '状态未知', icon: <ClockCircleOutlined /> };
export const isActiveTask = (task) => task?.status === 'queued' || task?.status === 'running';
const isRetryable = (task) => ['error', 'cancelled', 'interrupted'].includes(task.status);
export const taskKind = (task) => KINDS[task.kind] ?? FALLBACK_KIND;
export const taskTitle = (task) => MEDIA_TOOL_LABELS[task.kind]?.[task.tool] ?? `${taskKind(task).label}处理`;

export function TaskStatus({ status }) {
  const state = STATUS[status] ?? FALLBACK_STATUS;
  return <span className="mt-status" data-status={status}>{state.icon}{state.label}</span>;
}

function TaskFileRow({ task, file, onOpen }) {
  const desktop = window.pywebview?.api;
  const canOpen = Boolean(file.directory ? desktop?.open_path : desktop?.open_file);
  const href = `${MEDIA_TASKS_ENDPOINT}/${task.id}/files/${file.index}`;
  return <div className="mt-file">
    <WorkspaceIcon icon={file.directory ? <FolderOutlined /> : <FileOutlined />} />
    <div className="mt-file-name">
      <strong>{file.name}</strong>
      {!file.available && <small>已过期或移动</small>}
    </div>
    {file.available && <Space wrap size={6}>
      {canOpen && <Button size="small" onClick={() => onOpen(file)}>{file.directory ? '打开文件夹' : '打开文件'}</Button>}
      {!file.directory && <DownloadButton href={href} saveUrl={`${href}/save`} name={file.name} />}
    </Space>}
  </div>;
}

function TaskResults({ detail, onOpen, onSave }) {
  const { files, task, text, failed } = detail;
  const canSave = files.length > 0 && files.every((file) => file.available && !file.directory)
    && Boolean(window.pywebview?.api?.pick_folder) && ['audio', 'pdf'].includes(task.kind);
  return <>
    {failed.length > 0 && <Alert type="warning" showIcon message={`${failed.length} 个文件处理失败`}
      description={failed.slice(0, 5).map((entry) => `${entry.name}：${entry.error}`).join('；')} />}
    {files.length > 0 && <section className="mt-results">
      <div className="mt-section-head">
        <h3>输出文件 <span>{files.length}</span></h3>
        {canSave && <Button size="small" icon={<FolderOpenOutlined />} onClick={onSave}>另存全部文件</Button>}
      </div>
      <div className="mt-files">
        {files.map((file) => <TaskFileRow key={file.index} task={task} file={file} onOpen={onOpen} />)}
      </div>
    </section>}
    {typeof text === 'string' && <section className="mt-results">
      <h3>提取的文字</h3>
      {text.trim()
        ? <Input.TextArea aria-label="提取的文字" readOnly value={text} autoSize={{ minRows: 5, maxRows: 16 }} />
        : <p className="mt-note">没有可提取的文字</p>}
    </section>}
    {!files.length && typeof text !== 'string' && !failed.length && <p className="mt-note">这次处理未生成输出文件</p>}
  </>;
}

function TaskTimes({ task }) {
  const dates = [['提交时间', task.created_at], ['开始时间', task.started_at], ['结束时间', task.finished_at]];
  const elapsed = task.finished_at && task.started_at ? task.finished_at - task.started_at : null;
  return <dl className="mt-times">
    {dates.filter(([, timestamp]) => timestamp).map(([label, timestamp]) =>
      <div key={label}><dt>{label}</dt><dd title={new Date(timestamp).toLocaleString()}>{fmtTime(timestamp)}</dd></div>)}
    {elapsed != null && <div><dt>处理耗时</dt><dd>{elapsed < 1000 ? '不到 1 秒' : fmtDuration(elapsed)}</dd></div>}
  </dl>;
}

export default function TaskDetail({ detail, busy, onAction, onOpen, onSave }) {
  const { task } = detail;
  const kind = taskKind(task);
  const canDelete = task.status === 'done' || isRetryable(task);
  const canAct = canDelete || task.status === 'queued';
  return <>
    <WorkspaceDetailHead icon={kind.icon} tone={kind.tone} title={taskTitle(task)} subtitle={`${kind.label}处理`}
      status={<TaskStatus status={task.status} />} />
    <div className="rw-detail-body">
      {isActiveTask(task) && <div className="mt-progress">
        <span>{task.status === 'queued' ? '等待工作线程' : '处理进度'}</span>
        <Progress percent={task.percent} status={task.status === 'running' ? 'active' : 'normal'} />
      </div>}
      <TaskTimes task={task} />
      {task.error && <Alert type="warning" message={task.error} showIcon />}
      {task.status === 'done' && <TaskResults detail={detail} onOpen={onOpen} onSave={onSave} />}
    </div>
    {canAct && <footer className="rw-action-bar">
      {task.status === 'queued' && <Button disabled={busy} onClick={() => onAction('cancel', task)}>取消排队</Button>}
      {task.retry_id ? <Button onClick={() => onAction('retry-link', task)}>查看重试任务</Button>
        : isRetryable(task) && <Button type="primary" disabled={busy} onClick={() => onAction('retry', task)}>重试</Button>}
      {canDelete && <Button className="mt-delete" type="text" danger icon={<DeleteOutlined />}
        disabled={busy} onClick={() => onAction('delete', task)}>删除记录</Button>}
    </footer>}
  </>;
}

export function RetryPasswordDialog({ retry, busy, onChange, onClose, onConfirm }) {
  return <Modal title="重新输入 PDF 密码" open={!!retry} onCancel={() => !busy && onClose()}
    confirmLoading={busy} okText="重新排队" onOk={onConfirm}
    okButtonProps={{ disabled: !retry?.values[retry.task.password_fields[0]] }}>
    <div className="mt-passwords">
      {retry?.task.password_fields.map((key) => (
        <label key={key}>
          {key === 'owner_pwd' ? '权限密码（可选）' : '打开密码'}
          <Input.Password value={retry.values[key] || ''} onChange={(event) => onChange(key, event.target.value)} />
        </label>
      ))}
    </div>
  </Modal>;
}
