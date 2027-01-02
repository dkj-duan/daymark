/* 开发日志「批量补写空缺」弹窗：扫描日期区间内未写日志的天数，展示当日素材计数，
   支持多选、后台逐日生成（可选 AI 润色）、实时进度、取消与完成后一键跳转查看。 */
import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  App as AntApp, Button, Checkbox, DatePicker, Empty, Modal, Progress, Space, Spin, Tag, Tooltip,
} from 'antd';
import {
  BranchesOutlined, CheckCircleOutlined, CheckSquareOutlined, CloseCircleOutlined,
  ExclamationCircleOutlined, FileTextOutlined, HistoryOutlined, LoadingOutlined,
  RobotOutlined, StopOutlined, ThunderboltOutlined,
} from '@ant-design/icons';
import dayjs from 'dayjs';
import { api } from '../../lib/api.js';

const { RangePicker } = DatePicker;

const RANGE_PRESETS = [
  { key: 7, label: '近 7 天' },
  { key: 14, label: '近 14 天' },
  { key: 30, label: '近 30 天' },
  { key: 90, label: '近 90 天' },
];

function presetRange(days) {
  const end = dayjs();
  return [end.subtract(days - 1, 'day'), end];
}

export default function DevlogBackfillModal({
  open,
  llmCfg = false,
  defaultUseLlm = false,
  onClose,
  onFinished,
  onJumpDay,
}) {
  const { message } = AntApp.useApp();
  const [range, setRange] = useState(() => presetRange(30));
  const [presetKey, setPresetKey] = useState(30);
  const [includeEmpty, setIncludeEmpty] = useState(false);
  const [useLlm, setUseLlm] = useState(false);
  const [scanning, setScanning] = useState(false);
  const [scanData, setScanData] = useState(null);
  const [selected, setSelected] = useState(() => new Set());

  const [running, setRunning] = useState(false);
  const [jobId, setJobId] = useState('');
  const [jobState, setJobState] = useState(null);

  const pollRef = useRef(null);
  const jobIdRef = useRef('');
  const runSeqRef = useRef(0);

  const stopPolling = useCallback(() => {
    if (pollRef.current) {
      clearInterval(pollRef.current);
      pollRef.current = null;
    }
  }, []);

  const cancelRunningSilent = useCallback(() => {
    const jid = jobIdRef.current;
    if (!jid) return;
    jobIdRef.current = '';
    setJobId('');
    api('POST', '/api/devlog/backfill/cancel', { job_id: jid }).catch(() => {});
  }, []);

  useEffect(() => () => {
    runSeqRef.current += 1;
    stopPolling();
    cancelRunningSilent();
  }, [stopPolling, cancelRunningSilent]);

  const scan = useCallback(async (r, incEmpty) => {
    if (!r || !r[0] || !r[1]) return;
    setScanning(true);
    try {
      const start = r[0].format('YYYY-MM-DD');
      const end = r[1].format('YYYY-MM-DD');
      const d = await api(
        'GET',
        `/api/devlog/missing?start_day=${start}&end_day=${end}&include_empty=${incEmpty ? '1' : '0'}`,
      );
      setScanData(d);
      setSelected(new Set((d.days || []).map((x) => x.day)));
    } catch (e) {
      message.error(e.message || '扫描空缺日期失败');
    } finally {
      setScanning(false);
    }
  }, [message]);

  useEffect(() => {
    if (!open) return;
    runSeqRef.current += 1;
    stopPolling();
    cancelRunningSilent();
    const initRange = presetRange(30);
    setRange(initRange);
    setPresetKey(30);
    setIncludeEmpty(false);
    setUseLlm(!!(llmCfg && defaultUseLlm));
    setRunning(false);
    setJobId('');
    setJobState(null);
    scan(initRange, false);
  }, [open, llmCfg, defaultUseLlm, scan, stopPolling, cancelRunningSilent]);

  const handleClose = useCallback(() => {
    runSeqRef.current += 1;
    stopPolling();
    cancelRunningSilent();
    setRunning(false);
    onClose?.();
  }, [stopPolling, cancelRunningSilent, onClose]);

  const pickPreset = (days) => {
    if (running) return;
    const next = presetRange(days);
    setPresetKey(days);
    setRange(next);
    setJobState(null);
    scan(next, includeEmpty);
  };

  const onRangeChange = (vals) => {
    if (running || !vals || !vals[0] || !vals[1]) return;
    setPresetKey(0);
    setRange(vals);
    setJobState(null);
    scan(vals, includeEmpty);
  };

  const onToggleIncludeEmpty = (checked) => {
    if (running) return;
    setIncludeEmpty(checked);
    setJobState(null);
    scan(range, checked);
  };

  const missingDays = useMemo(() => scanData?.days || [], [scanData]);

  const itemMap = useMemo(() => {
    const m = new Map();
    for (const it of jobState?.items || []) m.set(it.day, it);
    return m;
  }, [jobState]);

  const toggleDay = (d) => {
    if (running) return;
    setSelected((prev) => {
      const next = new Set(prev);
      if (next.has(d)) next.delete(d);
      else next.add(d);
      return next;
    });
  };

  const toggleAll = (checked) => {
    if (running) return;
    setSelected(checked ? new Set(missingDays.map((x) => x.day)) : new Set());
  };

  const startBackfill = async () => {
    const days = missingDays.filter((x) => selected.has(x.day)).map((x) => x.day);
    if (!days.length) {
      message.warning('请先勾选需要补写的日期');
      return;
    }
    runSeqRef.current += 1;
    const seq = runSeqRef.current;
    stopPolling();
    cancelRunningSilent();
    setRunning(true);
    setJobState({
      status: 'running',
      percent: 4,
      done: 0,
      total: days.length,
      current_day: days[days.length - 1],
      created: 0,
      skipped: 0,
      failed: 0,
      llm_fallback: 0,
      items: [],
    });
    try {
      const startRes = await api('POST', '/api/devlog/backfill/start', {
        days,
        use_llm: !!(useLlm && llmCfg),
      });
      if (runSeqRef.current !== seq) {
        api('POST', '/api/devlog/backfill/cancel', { job_id: startRes.job_id }).catch(() => {});
        return;
      }
      const jid = startRes.job_id;
      jobIdRef.current = jid;
      setJobId(jid);

      let finished = false;
      let inflight = false;

      const tick = async () => {
        if (finished || inflight || runSeqRef.current !== seq) return;
        inflight = true;
        try {
          const st = await api('GET', `/api/devlog/backfill/status?job=${encodeURIComponent(jid)}`);
          if (runSeqRef.current !== seq) return;
          setJobState(st);
          if (st.status !== 'running') {
            finished = true;
            stopPolling();
            jobIdRef.current = '';
            setJobId('');
            setRunning(false);
            const createdDays = (st.items || []).filter((x) => x.status === 'ok').map((x) => x.day);
            if (createdDays.length) {
              onFinished?.(createdDays);
              window.dispatchEvent(new Event('vigil-badges-refresh'));
            }
            if (st.status === 'error') {
              message.error(st.error || '批量补写失败');
            } else if (st.status === 'cancelled') {
              message.info(`已停止补写，已生成 ${st.created || 0} 篇`);
            } else {
              const parts = [`已补写 ${st.created || 0} 篇`];
              if (st.skipped) parts.push(`跳过 ${st.skipped} 篇`);
              if (st.failed) parts.push(`失败 ${st.failed} 篇`);
              if (st.llm_fallback) parts.push(`其中 ${st.llm_fallback} 篇回落模板`);
              message.success(parts.join('，'));
            }
          }
        } catch (err) {
          if (runSeqRef.current !== seq) return;
          finished = true;
          stopPolling();
          jobIdRef.current = '';
          setJobId('');
          setRunning(false);
          message.error(err.message || '读取补写进度失败');
        } finally {
          inflight = false;
        }
      };

      await tick();
      if (!finished && runSeqRef.current === seq && pollRef.current === null) {
        pollRef.current = setInterval(tick, 450);
      }
    } catch (e) {
      if (runSeqRef.current !== seq) return;
      setRunning(false);
      setJobState(null);
      message.error(e.message || '启动批量补写失败');
    }
  };

  const stopBackfill = async () => {
    const jid = jobIdRef.current || jobId;
    if (!jid) return;
    try {
      await api('POST', '/api/devlog/backfill/cancel', { job_id: jid });
      message.info('正在停止剩余日期…');
    } catch { /* ignore */ }
  };

  const allChecked = missingDays.length > 0 && selected.size === missingDays.length;
  const someChecked = selected.size > 0 && selected.size < missingDays.length;
  const doneMode = !!jobState && jobState.status !== 'running';

  return (
    <Modal
      open={open}
      onCancel={handleClose}
      width={720}
      style={{ maxWidth: '94vw', top: 44 }}
      className="dl-bf-modal"
      title={(
        <div className="dl-bf-title">
          <HistoryOutlined />
          <span>批量补写空缺开发日志</span>
          {scanData ? (
            <span className="dl-bf-sub">
              {scanData.start_day} ~ {scanData.end_day}
            </span>
          ) : null}
        </div>
      )}
      footer={(
        <div className="dl-bf-footer">
          <span className="dl-bf-foot-note">
            只补写空白日期，绝不覆盖已有日志
          </span>
          <Space>
            {running ? (
              <Button danger icon={<StopOutlined />} onClick={stopBackfill}>停止补写</Button>
            ) : (
              <>
                <Button onClick={handleClose}>{doneMode ? '完成' : '取消'}</Button>
                {doneMode ? (
                  <Button onClick={() => { setJobState(null); scan(range, includeEmpty); }}>
                    重新扫描
                  </Button>
                ) : null}
                <Button
                  type="primary"
                  icon={<ThunderboltOutlined />}
                  disabled={scanning || selected.size === 0 || doneMode}
                  onClick={startBackfill}
                >
                  开始补写（{selected.size} 天）
                </Button>
              </>
            )}
          </Space>
        </div>
      )}
    >
      <div className="dl-bf-body">
        <div className="dl-bf-controls">
          <div className="dl-bf-presets">
            {RANGE_PRESETS.map((p) => (
              <button
                key={p.key}
                type="button"
                disabled={running}
                className={`dl-bf-chip${presetKey === p.key ? ' on' : ''}`}
                onClick={() => pickPreset(p.key)}
              >
                {p.label}
              </button>
            ))}
          </div>
          <RangePicker
            size="small"
            allowClear={false}
            disabled={running}
            value={range}
            disabledDate={(d) => !!d && d.isAfter(dayjs().endOf('day'))}
            onChange={onRangeChange}
          />
        </div>

        <div className="dl-bf-opts">
          <Checkbox
            checked={includeEmpty}
            disabled={running}
            onChange={(e) => onToggleIncludeEmpty(e.target.checked)}
          >
            包含无记录日
          </Checkbox>
          <Tooltip title={llmCfg ? '逐日用当前开发日志 AI 模型润色成文（失败自动回落模板）' : '未配置 AI 模型或密钥，请先在设置中配置'}>
            <Checkbox
              checked={!!(useLlm && llmCfg)}
              disabled={!llmCfg || running}
              onChange={(e) => setUseLlm(e.target.checked)}
            >
              <RobotOutlined /> AI 润色成文
            </Checkbox>
          </Tooltip>
          {scanData && (
            <span className="dl-bf-stats">
              空缺 <b>{missingDays.length}</b> 天 · 已有 {scanData.existing_days} 天
              {!includeEmpty && scanData.empty_skipped > 0 ? ` · 跳过无记录 ${scanData.empty_skipped} 天` : ''}
            </span>
          )}
        </div>

        {jobState && (
          <div className="dl-bf-progress">
            <div className="dl-bf-prog-head">
              <span>
                {running
                  ? `正在补写 ${jobState.current_day || '…'}（${jobState.done}/${jobState.total}）`
                  : jobState.status === 'cancelled'
                    ? `已停止（完成 ${jobState.done}/${jobState.total}，新增 ${jobState.created} 篇）`
                    : `已完成：新增 ${jobState.created} 篇${jobState.skipped ? ` · 跳过 ${jobState.skipped}` : ''}${jobState.failed ? ` · 失败 ${jobState.failed}` : ''}`}
              </span>
              <span>{jobState.percent ?? 0}%</span>
            </div>
            <Progress
              percent={jobState.percent ?? 0}
              size="small"
              showInfo={false}
              status={jobState.status === 'error' ? 'exception' : running ? 'active' : 'success'}
            />
          </div>
        )}

        {missingDays.length > 0 && (
          <div className="dl-bf-list-head">
            <Checkbox
              checked={allChecked}
              indeterminate={someChecked}
              disabled={running}
              onChange={(e) => toggleAll(e.target.checked)}
            >
              全选（已选 {selected.size}/{missingDays.length} 天）
            </Checkbox>
            <span className="dl-bf-list-hint">按日期倒序展示，补写时按时间先后顺序生成</span>
          </div>
        )}

        <div className="dl-bf-list">
          {scanning ? (
            <div className="dl-bf-center"><Spin tip="正在扫描空缺日期…" /></div>
          ) : !missingDays.length ? (
            <Empty
              image={Empty.PRESENTED_IMAGE_SIMPLE}
              description={
                scanData?.empty_skipped
                  ? `所选区间内有工作记录的日期都已写好日志（另有 ${scanData.empty_skipped} 天无活动记录）`
                  : '所选日期区间内没有空缺的开发日志'
              }
            />
          ) : (
            missingDays.map((row) => {
              const res = itemMap.get(row.day);
              const isCur = running && jobState?.current_day === row.day;
              const isChecked = selected.has(row.day);
              return (
                <div
                  key={row.day}
                  className={`dl-bf-row${res?.status === 'ok' ? ' done' : ''}${isCur ? ' active' : ''}`}
                >
                  <Checkbox
                    checked={isChecked}
                    disabled={running || doneMode}
                    onChange={() => toggleDay(row.day)}
                  />
                  <div className="dl-bf-day">
                    <b>{row.day}</b>
                    <span>{row.title}</span>
                  </div>
                  <div className="dl-bf-chips">
                    {row.manual > 0 && (
                      <span className="dl-bf-mat"><FileTextOutlined /> 记录 {row.manual}</span>
                    )}
                    {row.git > 0 && (
                      <span className="dl-bf-mat"><BranchesOutlined /> Git {row.git}</span>
                    )}
                    {row.todos > 0 && (
                      <span className="dl-bf-mat"><CheckSquareOutlined /> 待办 {row.todos}</span>
                    )}
                    {row.incidents > 0 && (
                      <span className="dl-bf-mat warn"><ExclamationCircleOutlined /> 故障 {row.incidents}</span>
                    )}
                    {row.total === 0 && <span className="dl-bf-mat muted">无素材（空模板）</span>}
                  </div>
                  <div className="dl-bf-status">
                    {isCur ? (
                      <Tag icon={<LoadingOutlined spin />} color="processing">生成中</Tag>
                    ) : res?.status === 'ok' ? (
                      <>
                        <Tooltip title={res.llm_error ? `AI 未采用（已回落模板）：${res.llm_error}` : undefined}>
                          <Tag
                            icon={<CheckCircleOutlined />}
                            color={res.source === 'llm' ? 'purple' : res.llm_error ? 'gold' : 'green'}
                          >
                            {res.source === 'llm' ? 'AI 成文' : (res.llm_error ? '回落模板' : '模板')}
                            {res.word_count ? ` · ${res.word_count}字` : ''}
                          </Tag>
                        </Tooltip>
                        <Button
                          size="small"
                          type="link"
                          onClick={() => {
                            handleClose();
                            onJumpDay?.(row.day);
                          }}
                        >
                          查看
                        </Button>
                      </>
                    ) : res?.status === 'skipped' ? (
                      <Tag>已跳过</Tag>
                    ) : res?.status === 'error' ? (
                      <Tooltip title={res.error || '生成失败'}>
                        <Tag icon={<CloseCircleOutlined />} color="red">失败</Tag>
                      </Tooltip>
                    ) : null}
                  </div>
                </div>
              );
            })
          )}
        </div>
      </div>
    </Modal>
  );
}
