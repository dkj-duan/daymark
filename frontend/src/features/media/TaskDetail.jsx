import React from 'react';
import { Alert, App as AntApp, Button, Dropdown, Input, Modal, Progress, Space } from 'antd';
import {
  AudioOutlined, CheckCircleOutlined, ClockCircleOutlined, CloseCircleOutlined,
  CloudUploadOutlined, DeleteOutlined, DiffOutlined, DownOutlined, ExclamationCircleOutlined,
  FileOutlined, FilePdfOutlined, FolderOpenOutlined, FolderOutlined, InboxOutlined,
  PictureOutlined, QrcodeOutlined, ShareAltOutlined, SyncOutlined, VideoCameraOutlined,
} from '@ant-design/icons';
import { WorkspaceDetailHead, WorkspaceIcon } from '../../components/RecordWorkspace.jsx';
import DownloadButton from '../../components/DownloadButton.jsx';
import { api } from '../../lib/api.js';
import { fmtDuration, fmtTime } from '../../lib/util.js';
import { MEDIA_TOOL_LABELS } from './toolLabels.js';
import MediaOutcomeRows from './MediaOutcomeRows.jsx';

const IMG_EXT = /\.(png|jpe?g|webp|gif|bmp|svg)$/i;
const AUD_EXT = /\.(mp3|wav|flac|m4a|ogg|aac|opus)$/i;
const VID_EXT = /\.(mp4|mov|mkv|avi|webm|flv)$/i;
const PDF_EXT = /\.pdf$/i;

function nextStepsForFile(file) {
  const name = String(file?.name || '');
  const p = String(file?.path || '');
  if (!p || file.directory) return [];
  const enc = encodeURIComponent(p);
  const items = [];
  if (IMG_EXT.test(name)) {
    items.push({ key: 'images', label: '发去图片处理', icon: <PictureOutlined />, href: `#/images?in=${enc}` });
    items.push({ key: 'qr', label: '识别二维码', icon: <QrcodeOutlined />, href: `#/qr?in=${enc}` });
    items.push({ key: 'compare', label: '送入内容对比', icon: <DiffOutlined />, href: `#/compare?in=${enc}` });
  } else if (AUD_EXT.test(name)) {
    items.push({ key: 'audio', label: '发去音频处理', icon: <AudioOutlined />, href: `#/audio?in=${enc}` });
  } else if (VID_EXT.test(name)) {
    items.push({ key: 'videos', label: '发去视频处理', icon: <VideoCameraOutlined />, href: `#/videos?in=${enc}` });
  } else if (PDF_EXT.test(name)) {
    items.push({ key: 'pdftools', label: '发去 PDF 工具集', icon: <FilePdfOutlined />, href: `#/pdftools?in=${enc}` });
    items.push({ key: 'compare', label: '送入内容对比', icon: <DiffOutlined />, href: `#/compare?in=${enc}` });
  }
  items.push({ key: 'inbox', label: '记录到统一收件箱', icon: <InboxOutlined />, direct: 'inbox' });
  items.push({ key: 'upload', label: '打开文件库上传 (OSS)', icon: <CloudUploadOutlined />, href: '#/upload' });
  items.push({ key: 'lan', label: '打开局域网直传', icon: <ShareAltOutlined />, href: '#/lan' });
  return items;
}

export const MEDIA_TASKS_ENDPOINT = '/api/media-tasks';
const KINDS = {
  image: { label: '图片', tone: 'green', icon: <PictureOutlined /> },
  audio: { label: '音频', tone: 'purple', icon: <AudioOutlined /> },
  video: { label: '视频', tone: 'blue', icon: <VideoCameraOutlined /> },
  pdf: { label: 'PDF', tone: 'red', icon: <FilePdfOutlined /> },
};
const FALLBACK_KIND = { label: '媒体', tone: 'blue', icon: <FileOutlined /> };
const STATUS = {
  queued: { label: '排队中', icon: <ClockCircleOutlined /> },
  running: { label: '进行中', icon: <SyncOutlined /> },
  done: { label: '已完成', icon: <CheckCircleOutlined /> },
  partial: { label: '部分成功', icon: <ExclamationCircleOutlined /> },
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

function TaskFileRow({ task, file, onOpen, go }) {
  const { message } = AntApp.useApp();
  const desktop = window.pywebview?.api;
  const openable = file.openable !== false;
  const canOpen = openable && Boolean(file.directory ? desktop?.open_path : desktop?.open_file);
  const href = `${MEDIA_TASKS_ENDPOINT}/${task.id}/files/${file.index}`;
  const nextSteps = openable ? nextStepsForFile(file) : [];
  const onNext = async ({ key }) => {
    const hit = nextSteps.find((s) => s.key === key);
    if (!hit) return;
    if (hit.direct === 'inbox') {
      try {
        await api('POST', '/api/inbox', {
          source: 'quick',
          text: `后台任务产物：${file.name}\n\n${file.path}`,
        });
        window.dispatchEvent(new Event('vigil-badges-refresh'));
        message.success('已记录到统一收件箱');
      } catch (e) {
        message.error(e.message || '写入收件箱失败');
      }
      return;
    }
    if (hit.href) go?.(hit.href);
  };
  return <div className="mt-file">
    <WorkspaceIcon icon={file.directory ? <FolderOutlined /> : <FileOutlined />} />
    <div className="mt-file-name">
      <strong>{file.name}</strong>
      {!file.available && <small>已过期或移动</small>}
    </div>
    {file.available && <Space wrap size={6}>
      {canOpen && <Button size="small" onClick={() => onOpen(file)}>{file.directory ? '打开文件夹' : '打开文件'}</Button>}
      {!file.directory && <DownloadButton href={href} saveUrl={`${href}/save`} name={file.name} />}
      {nextSteps.length > 0 && go && (
        <Dropdown
          trigger={['click']}
          menu={{
            items: nextSteps.map((s) => ({ key: s.key, label: s.label, icon: s.icon })),
            onClick: onNext,
          }}
        >
          <Button size="small">下一步 <DownOutlined style={{ fontSize: 10 }} /></Button>
        </Dropdown>
      )}
    </Space>}
  </div>;
}

function TaskResults({ detail, onOpen, onOpenDir, onSave, go }) {
  const { files, task, text, failed, items, output_dir: outputDir, can_save_all: canSaveAll } = detail;
  const canOpenDir = Boolean(outputDir && window.pywebview?.api?.open_path && onOpenDir);
  const canSave = files.length > 0 && files.every((file) => file.available && !file.directory)
    && Boolean(window.pywebview?.api?.pick_folder)
    && (canSaveAll !== undefined ? canSaveAll : ['audio', 'pdf'].includes(task.kind));
  return <>
    {!items?.length && task.kind === 'pdf' && failed.length > 0 && <Alert type="warning" showIcon message={`${failed.length} 个文件处理失败`}
      description={failed.slice(0, 5).map((entry) => `${entry.name}：${entry.error}`).join('；')} />}
    {task.kind !== 'pdf' && <MediaOutcomeRows items={items} failed={failed} />}
    {files.length > 0 && <section className="mt-results">
      <div className="mt-section-head">
        <h3>输出文件 <span>{files.length}</span></h3>
        <Space wrap size={6}>
          {canOpenDir && <Button size="small" icon={<FolderOpenOutlined />} onClick={() => onOpenDir(outputDir)}>打开输出目录</Button>}
          {canSave && <Button size="small" icon={<FolderOpenOutlined />} onClick={onSave}>另存全部文件</Button>}
        </Space>
      </div>
      <div className="mt-files">
        {files.map((file) => <TaskFileRow key={file.index} task={task} file={file} onOpen={onOpen} go={go} />)}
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

export default function TaskDetail({ detail, busy, onAction, onOpen, onOpenDir, onSave, go }) {
  const { task } = detail;
  const kind = taskKind(task);
  const canDelete = task.status === 'done' || isRetryable(task);
  const canAct = canDelete || task.cancellable;
  const resultStatus = task.status === 'done' && detail.failed.length ? 'partial' : task.status;
  return <>
    <WorkspaceDetailHead icon={kind.icon} tone={kind.tone} title={taskTitle(task)} subtitle={`${kind.label}处理`}
      status={<TaskStatus status={resultStatus} />} />
    <div className="rw-detail-body">
      {isActiveTask(task) && <div className="mt-progress">
        <span>{task.status === 'queued' ? '等待工作线程' : '处理进度'}</span>
        <Progress percent={task.percent} status={task.status === 'running' ? 'active' : 'normal'} />
      </div>}
      <TaskTimes task={task} />
      {task.error && <Alert type="warning" message={task.error} showIcon />}
      {!isActiveTask(task) && <TaskResults detail={detail} onOpen={onOpen} onOpenDir={onOpenDir} onSave={onSave} go={go} />}
    </div>
    {canAct && <footer className="rw-action-bar">
      {task.cancellable && (
        <Button disabled={busy} onClick={() => onAction('cancel', task)}>取消任务</Button>
      )}
      {task.retry_id ? <Button onClick={() => onAction('retry-link', task)}>查看重试任务</Button>
        : detail.can_retry_failed
          ? <Button type="primary" disabled={busy} onClick={() => onAction('retry-failed', task)}>仅重试失败项</Button>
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
