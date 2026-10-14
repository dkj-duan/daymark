/* 任务执行历史弹窗：左列历史（时间/状态/耗时/触发），右侧详情（复用 AutoRunView）。
   入口在列表任务卡与详情页头——之前删抽屉后，定时跑完的结果没处看，这里补回来。 */
import React, { useCallback, useEffect, useState } from 'react';
import { App as AntApp, Empty, Modal, Tag } from 'antd';
import { api } from '../lib/api.js';
import { fmtAgo, fmtDuration } from '../lib/util.js';
import AutoRunView, { triggerText } from './AutoRunView.jsx';

const RUN_TAG = { ok: 'success', failed: 'error', running: 'processing' };
const RUN_TEXT = { ok: '成功', failed: '失败', running: '执行中' };

export default function AutoHistoryModal({ task, open, onClose }) {
  const { message } = AntApp.useApp();
  const [runs, setRuns] = useState([]);
  const [activeId, setActiveId] = useState(null);
  const [detail, setDetail] = useState(null);
  const [loading, setLoading] = useState(false);

  useEffect(() => {
    if (!open || !task?.id) return undefined;
    let stopped = false;
    setLoading(true);
    setActiveId(null);
    setDetail(null);
    api('GET', `/api/auto/runs?task_id=${task.id}&limit=50`)
      .then((r) => { if (!stopped) setRuns(r.runs || []); })
      .catch((err) => { if (!stopped) message.error(err.message || '读取执行历史失败'); })
      .finally(() => { if (!stopped) setLoading(false); });
    return () => { stopped = true; };
  }, [open, task?.id, message]);

  const openRun = useCallback(async (runId) => {
    setActiveId(runId);
    try {
      const res = await api('GET', `/api/auto/runs/${runId}`);
      setDetail(res.run);
    } catch (err) {
      message.error(err.message || '读取执行详情失败');
    }
  }, [message]);

  const copyOutput = useCallback((text) => {
    navigator.clipboard?.writeText(text)
      .then(() => message.success('已复制'))
      .catch(() => message.warning('复制失败，请手动选中'));
  }, [message]);

  return (
    <Modal
      open={open}
      width={860}
      centered
      onCancel={onClose}
      footer={null}
      title={(
        <div className="auto-result-head">
          <span>执行历史</span>
          <span className="auto-result-sub">{task?.name || ''}</span>
        </div>
      )}
    >
      <div className="auto-hist">
        <div className="auto-hist-list">
          {loading && !runs.length ? (
            <div className="auto-hist-loading">加载中…</div>
          ) : null}
          {!loading && !runs.length ? (
            <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="还没有执行过" />
          ) : null}
          {runs.map((run) => (
            <button
              key={run.id}
              type="button"
              className={`auto-hist-item${run.id === activeId ? ' on' : ''}`}
              onClick={() => openRun(run.id)}
            >
              <span className="auto-hist-item-top">
                <Tag color={RUN_TAG[run.status] || 'default'}>
                  {RUN_TEXT[run.status] || run.status}
                </Tag>
                <span className="auto-hist-trigger">{triggerText(run.trigger)}</span>
                <span className="auto-hist-id">#{run.id}</span>
              </span>
              <span className="auto-hist-time">
                {fmtAgo(run.started_at)}
                {run.finished_at
                  ? ` · ${fmtDuration(run.finished_at - run.started_at)}`
                  : ''}
                {run.step_count ? ` · ${run.step_count} 步` : ''}
              </span>
            </button>
          ))}
        </div>
        <div className="auto-hist-detail">
          {detail ? (
            <AutoRunView run={detail} onCopy={copyOutput} />
          ) : (
            <div className="auto-hist-hint">选一条执行记录看当时跑到哪、产出了什么</div>
          )}
        </div>
      </div>
    </Modal>
  );
}
