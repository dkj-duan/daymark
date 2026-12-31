/* 任务执行历史弹窗：固定尺寸（左列运行记录 + 右侧详情，复用 AutoRunView）。
 *
 * 增强能力：
 *   · 失败记录就地触发「AI 根因诊断」与「从失败处继续」；
 *   · 成功记录一键「对比上次产出」行级 Diff，一眼看出两次产出差异。 */
import React, { useCallback, useEffect, useMemo, useState } from 'react';
import { App as AntApp, Button, Empty, Modal, Tag } from 'antd';
import {
  DiffOutlined, RedoOutlined, ReloadOutlined, RobotOutlined,
} from '@ant-design/icons';
import { api } from '../lib/api.js';
import { fmtAgo, fmtDuration } from '../lib/util.js';
import AutoRunView, { triggerText } from './AutoRunView.jsx';

const RUN_TAG = { ok: 'success', failed: 'error', running: 'processing', skipped: 'default', cancelled: 'warning' };
const RUN_TEXT = { ok: '成功', failed: '失败', running: '执行中', skipped: '已跳过', cancelled: '已停止' };

/** 轻量 LCS 行级 Diff（限制 240 行内保持零卡顿）。 */
function computeLineDiff(oldText, newText) {
  const linesA = String(oldText || '').split(/\r?\n/).slice(0, 240);
  const linesB = String(newText || '').split(/\r?\n/).slice(0, 240);
  const lenA = linesA.length;
  const lenB = linesB.length;
  const dp = Array.from({ length: lenA + 1 }, () => new Uint16Array(lenB + 1));
  for (let i = lenA - 1; i >= 0; i -= 1) {
    for (let j = lenB - 1; j >= 0; j -= 1) {
      dp[i][j] = linesA[i] === linesB[j] ? dp[i + 1][j + 1] + 1 : Math.max(dp[i + 1][j], dp[i][j + 1]);
    }
  }
  const out = [];
  let i = 0;
  let j = 0;
  while (i < lenA && j < lenB) {
    if (linesA[i] === linesB[j]) {
      out.push({ kind: 'eq', text: linesA[i] });
      i += 1; j += 1;
    } else if (dp[i + 1][j] >= dp[i][j + 1]) {
      out.push({ kind: 'del', text: linesA[i] });
      i += 1;
    } else {
      out.push({ kind: 'add', text: linesB[j] });
      j += 1;
    }
  }
  while (i < lenA) { out.push({ kind: 'del', text: linesA[i] }); i += 1; }
  while (j < lenB) { out.push({ kind: 'add', text: linesB[j] }); j += 1; }
  return out;
}

export default function AutoHistoryModal({ task, open, onClose, onResumeRun }) {
  const { message } = AntApp.useApp();
  const [runs, setRuns] = useState([]);
  const [activeId, setActiveId] = useState(null);
  const [detail, setDetail] = useState(null);
  const [loading, setLoading] = useState(false);
  const [diag, setDiag] = useState({ busy: false, runId: 0, text: '' });
  const [diffMode, setDiffMode] = useState(false);
  const [prevOutput, setPrevOutput] = useState(null); // { id, text }
  const [diffLoading, setDiffLoading] = useState(false);

  const load = useCallback(async () => {
    if (!task?.id) return;
    setLoading(true);
    try {
      const r = await api('GET', `/api/auto/runs?task_id=${task.id}&limit=50`);
      const list = r.runs || [];
      setRuns(list);
      setActiveId((prev) => {
        if (prev && list.some((x) => x.id === prev)) return prev;
        return list.length ? list[0].id : null;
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
    setDiag({ busy: false, runId: 0, text: '' });
    setDiffMode(false);
    setPrevOutput(null);
    load();
    return undefined;
  }, [open, task?.id, load]);

  const openRun = useCallback(async (runId) => {
    setActiveId(runId);
    setDiffMode(false);
    setPrevOutput(null);
    try {
      const res = await api('GET', `/api/auto/runs/${runId}`);
      setDetail(res.run);
    } catch (err) {
      message.error(err.message || '读取执行详情失败');
    }
  }, [message]);

  useEffect(() => {
    if (activeId) openRun(activeId);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [activeId]);

  const prevOkRun = useMemo(() => {
    if (!detail) return null;
    const idx = runs.findIndex((r) => r.id === detail.id);
    if (idx < 0) return null;
    return runs.slice(idx + 1).find((r) => r.status === 'ok') || null;
  }, [runs, detail]);

  const toggleDiff = useCallback(async () => {
    if (!detail || !prevOkRun) return;
    if (diffMode) { setDiffMode(false); return; }
    setDiffMode(true);
    if (prevOutput?.id === prevOkRun.id) return;
    setDiffLoading(true);
    try {
      const res = await api('GET', `/api/auto/runs/${prevOkRun.id}`);
      setPrevOutput({ id: prevOkRun.id, text: res.run?.output_md || '' });
    } catch (err) {
      message.error(err.message || '读取上次产出失败');
      setDiffMode(false);
    } finally {
      setDiffLoading(false);
    }
  }, [detail, prevOkRun, diffMode, prevOutput, message]);

  const runDiagnose = useCallback(async () => {
    if (!detail?.id) return;
    setDiag({ busy: true, runId: detail.id, text: '' });
    try {
      const res = await api('POST', `/api/auto/runs/${detail.id}/diagnose`, {});
      setDiag({ busy: false, runId: detail.id, text: res?.diagnosis || '' });
    } catch (err) {
      setDiag({ busy: false, runId: 0, text: '' });
      message.error(err.message || 'AI 根因诊断失败');
    }
  }, [detail?.id, message]);

  const diffLines = useMemo(() => {
    if (!diffMode || !detail || !prevOutput) return [];
    return computeLineDiff(prevOutput.text, detail.output_md || '');
  }, [diffMode, detail, prevOutput]);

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
            <div style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
              <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
                {detail.status === 'failed' && (
                  <>
                    <Button
                      size="small"
                      icon={<RobotOutlined />}
                      loading={diag.busy && diag.runId === detail.id}
                      onClick={runDiagnose}
                    >
                      AI 根因诊断
                    </Button>
                    {onResumeRun && (
                      <Button
                        size="small"
                        type="primary"
                        ghost
                        icon={<RedoOutlined />}
                        onClick={() => { onResumeRun(task, detail.id); onClose?.(); }}
                      >
                        从失败处继续
                      </Button>
                    )}
                  </>
                )}
                {detail.status === 'ok' && prevOkRun && (
                  <Button
                    size="small"
                    type={diffMode ? 'primary' : 'default'}
                    ghost={diffMode}
                    icon={<DiffOutlined />}
                    loading={diffLoading}
                    onClick={toggleDiff}
                  >
                    {diffMode ? '关闭产出对比' : `对比上次成功 (#${prevOkRun.id})`}
                  </Button>
                )}
              </div>

              {diag.runId === detail.id && (diag.busy || diag.text) && (
                <div className="auto-hist-diag">
                  <div style={{ fontWeight: 700, marginBottom: 4 }}>AI 根因诊断</div>
                  {diag.busy ? '正在分析失败步骤与错误上下文…' : diag.text}
                </div>
              )}

              {diffMode && prevOutput && (
                <div>
                  <div style={{ fontSize: 12, color: 'var(--text3)', marginBottom: 4 }}>
                    产出变更对比：#{prevOutput.id} → #{detail.id}（绿增 / 红删）
                  </div>
                  <div className="auto-diff-box">
                    {diffLines.every((l) => l.kind === 'eq') ? (
                      <div className="auto-diff-line" style={{ color: 'var(--text3)' }}>两次产出内容完全一致</div>
                    ) : diffLines.map((ln, idx) => (
                      <div
                        key={idx}
                        className={`auto-diff-line${ln.kind === 'add' ? ' is-add' : ln.kind === 'del' ? ' is-del' : ''}`}
                      >
                        {ln.kind === 'add' ? '+ ' : ln.kind === 'del' ? '- ' : '  '}{ln.text}
                      </div>
                    ))}
                  </div>
                </div>
              )}

              <AutoRunView run={detail} onCopy={copyOutput} />
            </div>
          ) : (
            <div className="auto-hist-hint">选一条执行记录，看当时跑到哪、产出了什么</div>
          )}
        </div>
      </div>
    </Modal>
  );
}
