/* 任务执行历史弹窗：固定尺寸（左列运行记录 + 右侧详情，复用 AutoRunView）。
 *
 * 2026-10 重构：弹窗体定高（不随内容伸缩）、打开自动选中最新一条（右侧立刻
 * 有内容）、列表头带刷新；输出格式（Markdown/等宽）由 AutoRunView 的
 * AutoResult 统一兼容。入口在列表任务卡与详情页头。 */
import React, { useCallback, useEffect, useState } from 'react';
import { App as AntApp, Button, Empty, Modal, Tag } from 'antd';
import { ReloadOutlined } from '@ant-design/icons';
import { api } from '../lib/api.js';
import { fmtAgo, fmtDuration } from '../lib/util.js';
import AutoRunView, { triggerText } from './AutoRunView.jsx';

const RUN_TAG = { ok: 'success', failed: 'error', running: 'processing', skipped: 'default' };
const RUN_TEXT = { ok: '成功', failed: '失败', running: '执行中', skipped: '已跳过' };

export default function AutoHistoryModal({ task, open, onClose }) {
  const { message } = AntApp.useApp();
  const [runs, setRuns] = useState([]);
  const [activeId, setActiveId] = useState(null);
  const [detail, setDetail] = useState(null);
  const [loading, setLoading] = useState(false);

  const load = useCallback(async () => {
    if (!task?.id) return;
    setLoading(true);
    try {
      const r = await api('GET', `/api/auto/runs?task_id=${task.id}&limit=50`);
      const list = r.runs || [];
      setRuns(list);
      setActiveId((prev) => {
        if (prev && list.some((x) => x.id === prev)) return prev;
        return list.length ? list[0].id : null;   // 打开即选中最新一条
      });
    } catch (err) {
      message.error(err.message || '读取执行历史失败');
    } finally {
      setLoading(false);
    }
  }, [task?.id, message]);

  useEffect(() => {
    if (!open || !task?.id) return undefined;
    setRuns([]);
    setActiveId(null);
    setDetail(null);
    load();
    return undefined;
  }, [open, task?.id, load]);

  const openRun = useCallback(async (runId) => {
    setActiveId(runId);
    try {
      const res = await api('GET', `/api/auto/runs/${runId}`);
      setDetail(res.run);
    } catch (err) {
      message.error(err.message || '读取执行详情失败');
    }
  }, [message]);

  // 列表选中变化（含自动选中最新）→ 拉详情
  useEffect(() => {
    if (activeId) openRun(activeId);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [activeId]);

  const copyOutput = useCallback((text) => {
    navigator.clipboard?.writeText(text)
      .then(() => message.success('已复制'))
      .catch(() => message.warning('复制失败，请手动选中'));
  }, [message]);

  return (
    <Modal
      open={open}
      width={Math.min(1060, typeof window !== 'undefined' ? window.innerWidth - 48 : 1060)}
      centered
      onCancel={onClose}
      footer={null}
      styles={{ body: { height: 'min(640px, 78vh)', padding: '12px 16px 16px', overflow: 'hidden' } }}
      title={(
        <div className="auto-result-head">
          <span>执行历史</span>
          <span className="auto-result-sub">{task?.name || ''}</span>
        </div>
      )}
    >
      <div className="auto-hist">
        <div className="auto-hist-list">
          <div className="auto-hist-list-head">
            <span>运行记录{runs.length ? ` · ${runs.length}` : ''}</span>
            <Button size="small" type="text" icon={<ReloadOutlined />}
              title="刷新" onClick={load} />
          </div>
          <div className="auto-hist-items">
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
        </div>
        <div className="auto-hist-detail">
          {detail ? (
            <AutoRunView run={detail} onCopy={copyOutput} />
          ) : (
            <div className="auto-hist-hint">选一条执行记录，看当时跑到哪、产出了什么</div>
          )}
        </div>
      </div>
    </Modal>
  );
}
