import { App, Button, Modal, Progress, Space } from 'antd';
import { useState } from 'react';
import MediaOutcomeRows from '../../../features/media/MediaOutcomeRows.jsx';
import { revealSavedPath } from '../../../lib/downloads.js';
import { describeImageResult } from '../utils/processUtils.js';

export default function ImageExportStatus({ task, outcome, cancel, retry }) {
  const [open, setOpen] = useState(false);
  const { message } = App.useApp();
  if (!task && !outcome) return null;
  const status = outcome && describeImageResult(outcome);
  return (
    <>
      <div className="img-export-status" role="group" aria-label="后台导出">
        {task ? (
          <>
            <span role="status">{task.cancelState === 'requested' ? '正在停止导出'
              : task.status === 'queued' ? '导出排队中' : `后台导出 ${task.percent}%`}</span>
            <Progress percent={task.percent} size="small" showInfo={false} />
            <Button size="small" disabled={!task.id || task.cancelState === 'requested'}
              loading={task.cancelState === 'requesting'} onClick={cancel}>取消任务</Button>
          </>
        ) : (
          <>
            <span role="status" title={status.detail}>{status.text}</span>
            <Button size="small" type="link" onClick={() => setOpen(true)}>导出详情</Button>
          </>
        )}
      </div>
      <Modal open={open && !task} title="图片导出详情" width={720} onCancel={() => setOpen(false)}
        footer={<Space>
          {outcome?.path && outcome.count > 0 && window.pywebview?.api?.open_path && (
            <Button onClick={() => revealSavedPath(outcome.path, message)}>打开输出目录</Button>
          )}
          {outcome?.jobId && <Button href={`#/media-tasks/${outcome.jobId}`}>后台任务中心</Button>}
          {outcome?.jobId && outcome.failed?.some((entry) => entry.inputRef) && (
            <Button type="primary" onClick={() => { setOpen(false); void retry(); }}>仅重试失败项</Button>
          )}
        </Space>}>
        {status && <p>{status.text}{status.detail ? ` · ${status.detail}` : ''}</p>}
        {outcome?.path && <p title={outcome.path}>{outcome.path}</p>}
        {outcome && <MediaOutcomeRows items={outcome.items} failed={outcome.failed} />}
      </Modal>
    </>
  );
}
