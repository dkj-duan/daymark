import React, { useRef, useState } from 'react';
import { App, Button, Space } from 'antd';
import {
  AudioOutlined, DeleteOutlined, FilePdfOutlined, InboxOutlined,
  PictureOutlined, ProfileOutlined, ReloadOutlined, VideoCameraOutlined,
} from '@ant-design/icons';
import PageHead from '../components/PageHead.jsx';
import RecordWorkspace, {
  useWorkspaceTransition, WorkspaceDetailPane, WorkspaceError, WorkspaceFilters, WorkspaceList,
  WorkspaceRow, WorkspaceState,
} from '../components/RecordWorkspace.jsx';
import TaskDetail, {
  isActiveTask, MEDIA_TASKS_ENDPOINT, RetryPasswordDialog, taskKind, TaskStatus, taskTitle,
} from '../features/media/TaskDetail.jsx';
import TaskHistoryDialog from '../features/media/TaskHistoryDialog.jsx';
import useWorkspaceQuery from '../hooks/useWorkspaceQuery.js';
import { controlMediaTask } from '../hooks/useMediaTaskPoll.js';
import { api } from '../lib/api.js';
import { revealSavedPath } from '../lib/downloads.js';
import { fmtTime } from '../lib/util.js';
import '../styles/media-tasks.css';

const BASE_ROUTE = '#/media-tasks';
const FILTERS = [
  { label: '全部', value: 'all' }, { label: '进行中', value: 'active' },
  { label: '已完成', value: 'done' }, { label: '失败', value: 'error' },
];
const KIND_FILTERS = [
  { label: '全部', value: 'all' },
  { label: '图片', value: 'image' },
  { label: '音频', value: 'audio' },
  { label: '视频', value: 'video' },
  { label: 'PDF', value: 'pdf' },
];
const listBusy = (result) => result.items.some(isActiveTask);
const detailBusy = (result) => isActiveTask(result.task);

function TaskRows({ snapshot, selected, onSelect, onReload }) {
  if (!snapshot) return <WorkspaceState loading />;
  const { result, error } = snapshot;
  return <>
    {error && <WorkspaceError message={error} onRetry={onReload} />}
    {!!result?.items.length && <div className="rw-rows">
      {result.items.map((row) => {
        const kind = taskKind(row);
        return <WorkspaceRow key={row.id} className="media-task-row" tone={kind.tone} icon={kind.icon}
          current={row.id === selected} onClick={() => onSelect(row.id)} aside={<TaskStatus status={row.status} />}>
          <strong className="rw-row-title">{taskTitle(row)}</strong>
          <span className="rw-row-meta">
            <span>{kind.label}</span><span>{fmtTime(row.created_at)}</span>
            {row.status === 'running' && <span>{row.percent}%</span>}
          </span>
        </WorkspaceRow>;
      })}
    </div>}
    {!error && !result?.items.length && (
      <WorkspaceState
        icon={<InboxOutlined />}
        title="暂无处理任务"
        desc="在图片、音频、视频或 PDF 工具提交处理后会自动出现在这里"
      />
    )}
  </>;
}

function useTaskActions({ go, onRefresh, onRetried, onHistoryChanged }) {
  const { message, modal } = App.useApp();
  const [busy, setBusy] = useState(false);
  const [retry, setRetry] = useState(null);
  const actionRef = useRef(false);
  const [historyOpen, setHistoryOpen] = useState(false);
  const run = async (work) => {
    if (actionRef.current) return;
    actionRef.current = true;
    setBusy(true);
    try { await work(); }
    catch (error) { message.error(error.message); }
    finally { actionRef.current = false; setBusy(false); }
  };
  const act = (action, id, payload = {}) => run(async () => {
    const result = await controlMediaTask(id, action, payload);
    if (action === 'retry') {
      setRetry(null);
      onRetried(result.job_id);
      if (!result.existing) message.success('已重新排队');
    } else if (action === 'cancel') message.info('已请求取消任务');
    else {
      message.success('已保存结果');
      await revealSavedPath(result.path, message);
    }
    onRefresh();
  });
  const deleteRecord = (task) => modal.confirm({
    title: '删除这条任务记录？',
    content: '历史记录将永久删除，输出文件会保留。',
    okText: '删除记录',
    okButtonProps: { danger: true },
    onOk: () => run(async () => {
      await api('DELETE', `${MEDIA_TASKS_ENDPOINT}/${task.id}`);
      onHistoryChanged(task.id);
      message.success('已删除任务记录');
    }),
  });
  const clearHistory = (scope) => run(async () => {
    const result = await api('POST', `${MEDIA_TASKS_ENDPOINT}/history/clear`, scope);
    setHistoryOpen(false);
    if (result.deleted) {
      onHistoryChanged();
      message.success(`已清理 ${result.deleted} 条任务记录`);
    } else message.info('这个范围内没有可清理的记录');
  });
  const taskAction = (action, task) => {
    if (action === 'retry-link') go(`${BASE_ROUTE}/${task.retry_id}`);
    else if (action === 'delete') deleteRecord(task);
    else if (action === 'retry-failed') act('retry', task.id, { failed_only: true });
    else if (action === 'retry' && task.password_fields.length) setRetry({ task, values: {} });
    else act(action, task.id);
  };
  const openFile = async (file) => {
    try {
      const bridge = window.pywebview.api;
      const reply = file.directory ? await bridge.open_path(file.path) : await bridge.open_file(file.path);
      if (!reply?.ok) throw new Error(reply?.error || '打开失败');
    } catch (error) { message.error(error.message); }
  };
  const openDir = (dir) => revealSavedPath(dir, message);
  const saveFiles = async (taskId) => {
    try {
      if (actionRef.current) return;
      const target = await window.pywebview.api.pick_folder();
      if (target) await act('save', taskId, { target_dir: target });
    } catch (error) { message.error(error.message); }
  };
  return { busy, retry, setRetry, taskAction, openFile, openDir, saveFiles, historyOpen, setHistoryOpen, clearHistory,
    confirmRetry: () => retry && act('retry', retry.task.id, retry.values) };
}

export default function MediaTasksPage({ taskId, go }) {
  const [filter, setFilter] = useState('all');
  const [kindFilter, setKindFilter] = useState('all');
  const [page, setPage] = useState(1);
  const [revision, setRevision] = useState(0);
  const [spinning, setSpinning] = useState(false);
  const query = `status=${filter}&kind=${kindFilter}&page=${page}`;
  const list = useWorkspaceQuery(`${MEDIA_TASKS_ENDPOINT}?${query}`, revision, listBusy);
  const shownList = useWorkspaceTransition(list, !list);
  const selected = taskId || list?.result?.items[0]?.id;
  const detail = useWorkspaceQuery(selected ? `${MEDIA_TASKS_ENDPOINT}/${selected}` : null, revision, detailBusy);
  const reload = () => {
    setRevision((count) => count + 1);
    setSpinning(true);
    window.setTimeout(() => setSpinning(false), 420);
  };
  const select = (id) => go(`${BASE_ROUTE}/${id}`);
  const actions = useTaskActions({
    go, onRefresh: reload,
    onRetried: (id) => { setFilter('all'); setKindFilter('all'); setPage(1); select(id); },
    onHistoryChanged: (id) => {
      if (!id) setPage(1);
      else if (list?.result?.items.length === 1 && list.result.items[0].id === id) {
        setPage((current) => Math.max(1, current - 1));
      }
      go(BASE_ROUTE);
      reload();
    },
  });
  const changeFilter = (value) => { setFilter(value); setPage(1); go(BASE_ROUTE); };
  const changeKind = (value) => { setKindFilter(value); setPage(1); go(BASE_ROUTE); };

  return <div className="page record-workspace media-tasks-page">
    <PageHead icon={<ProfileOutlined />} title="后台任务中心" sub="图片、音频、视频和 PDF 处理"
      acts={<Space wrap>
        <Button icon={<ReloadOutlined spin={spinning} />} onClick={reload}>刷新</Button>
        <Button icon={<DeleteOutlined />} disabled={actions.busy} onClick={() => actions.setHistoryOpen(true)}>清理历史</Button>
      </Space>} />
    <RecordWorkspace listLabel="任务列表" detailLabel="任务详情" hasRouteSelection={!!taskId}
      onBack={() => go(BASE_ROUTE)}
      list={<WorkspaceList header={(
        <div className="mt-list-filters">
          <WorkspaceFilters label="任务状态" value={filter} options={FILTERS} onChange={changeFilter} />
          <div className="mt-kind-filters" role="group" aria-label="任务类型">
            {KIND_FILTERS.map((item) => (
              <button
                key={item.value}
                type="button"
                className={`mt-kind-chip${kindFilter === item.value ? ' active' : ''}`}
                aria-pressed={kindFilter === item.value}
                onClick={() => changeKind(item.value)}
              >
                {item.label}
              </button>
            ))}
          </div>
        </div>
      )}
        total={shownList?.result?.total} page={page} onPage={(next) => { setPage(next); go(BASE_ROUTE); }}
        noun="项任务" pending={!list}>
        <TaskRows key={shownList?.url} snapshot={shownList} selected={selected} onSelect={select} onReload={reload} />
      </WorkspaceList>}
      detail={<WorkspaceDetailPane selected={selected} snapshot={detail} pending={selected ? !detail : !list} onRetry={reload}
        empty={(
          <div className="mt-empty-stage">
            <span className="mt-empty-ico"><ProfileOutlined /></span>
            <h3>任务详情会显示在这里</h3>
            <p>选择左侧任务即可查看处理进度、日志与输出文件</p>
            <div className="mt-empty-links">
              <button type="button" className="mt-empty-link" onClick={() => go('#/images')}>
                <span className="mt-empty-link-ico is-green"><PictureOutlined /></span>
                <span>图片处理</span>
              </button>
              <button type="button" className="mt-empty-link" onClick={() => go('#/audio')}>
                <span className="mt-empty-link-ico is-purple"><AudioOutlined /></span>
                <span>音频处理</span>
              </button>
              <button type="button" className="mt-empty-link" onClick={() => go('#/videos')}>
                <span className="mt-empty-link-ico is-blue"><VideoCameraOutlined /></span>
                <span>视频处理</span>
              </button>
              <button type="button" className="mt-empty-link" onClick={() => go('#/pdftools')}>
                <span className="mt-empty-link-ico is-red"><FilePdfOutlined /></span>
                <span>PDF 工具集</span>
              </button>
            </div>
          </div>
        )}>
        {(shown) => <TaskDetail detail={shown} busy={actions.busy}
          onAction={actions.taskAction} onOpen={actions.openFile}
          onOpenDir={actions.openDir}
          onSave={() => actions.saveFiles(shown.task.id)} go={go} />}
      </WorkspaceDetailPane>} />
    <RetryPasswordDialog retry={actions.retry} busy={actions.busy} onClose={() => actions.setRetry(null)}
      onConfirm={actions.confirmRetry} onChange={(key, value) => actions.setRetry((current) => (
        { ...current, values: { ...current.values, [key]: value } }
      ))} />
    {actions.historyOpen && <TaskHistoryDialog open busy={actions.busy}
      onClose={() => actions.setHistoryOpen(false)} onClear={actions.clearHistory} />}
  </div>;
}
