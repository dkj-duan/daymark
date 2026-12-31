/* 一次执行记录的详情视图（结果弹窗、历史弹窗共用这一份）：
   顶部摘要 + 步骤筛选/展开控制 → 智能格式化步骤时间轴（KV 表格 / JSON 美化 / Markdown / 耗时条）
   → 最终结果（可一键跳转与复制）。 */
import React, { useMemo, useRef, useState } from 'react';
import { Button, Input, Tag, Tooltip } from 'antd';
import {
  CheckCircleFilled, CloseCircleFilled, CopyOutlined, DownOutlined,
  MinusCircleFilled, SearchOutlined, SyncOutlined, VerticalAlignBottomOutlined,
} from '@ant-design/icons';
import AutoResult from './AutoResult.jsx';
import { Markdown } from '../lib/markdown.jsx';
import { fmtAgo, fmtDuration } from '../lib/util.js';

const RUN_TAG = { ok: 'success', failed: 'error', running: 'processing', skipped: 'default', cancelled: 'warning' };
const RUN_TEXT = { ok: '成功', failed: '失败', running: '执行中', skipped: '已跳过', cancelled: '已停止' };
const TRIGGER_TEXT = { manual: '手动', schedule: '定时', resume: '续跑', launcher: '启动器', webhook: 'Webhook', chain: '链式' };

export function triggerText(trigger) {
  return TRIGGER_TEXT[trigger] || trigger || '手动';
}

const LOOKS_MD = /(?:^|\n)\s*(?:#{1,6}\s|```|~~~|[-*+]\s|\d+\.\s|>\s)|\*\*[^*\n]+\*\*/;

function fmtMs(ms) {
  const n = Number(ms || 0);
  if (!n) return '';
  if (n < 1000) return `${Math.round(n)} ms`;
  if (n < 60_000) return `${(n / 1000).toFixed(1)} s`;
  return fmtDuration(n);
}

/* 解析纯 KEY=VALUE 多行文本（至少 2 行且全部匹配才认定为 KV） */
function parseKvLines(text) {
  const lines = String(text || '').split(/\r?\n/).map((l) => l.trim()).filter(Boolean);
  if (lines.length < 2) return null;
  const pairs = [];
  for (const line of lines) {
    const m = line.match(/^([A-Za-z_][A-Za-z0-9_.-]{0,40})\s*=\s*(.*)$/);
    if (!m) return null;
    pairs.push([m[1], m[2]]);
  }
  return pairs;
}

/* 尝试美化 JSON 字符串 */
function tryPrettyJson(text) {
  const t = String(text || '').trim();
  if (!t || (t[0] !== '{' && t[0] !== '[')) return null;
  try {
    const obj = JSON.parse(t);
    return JSON.stringify(obj, null, 2);
  } catch {
    return null;
  }
}

/* 单行紧凑摘要，用于折叠态预览 */
function summarizeStep(step) {
  if (step.error) return { text: String(step.error).replace(/\s+/g, ' ').slice(0, 80), tone: 'err' };
  const raw = String(step.result || step.detail || '').trim();
  if (!raw || raw === '(查询无结果)') return { text: raw === '(查询无结果)' ? '无结果' : '—', tone: 'muted' };
  const kv = parseKvLines(raw);
  if (kv) {
    return {
      text: kv.slice(0, 3).map(([k, v]) => `${k}=${v}`).join(' · ') + (kv.length > 3 ? ` · +${kv.length - 3}` : ''),
      tone: 'kv',
    };
  }
  return { text: raw.replace(/\s+/g, ' ').slice(0, 96), tone: 'normal' };
}

function StepValue({ text, tone = 'normal', onCopy }) {
  const [full, setFull] = useState(false);
  const raw = String(text || '').trim();
  if (!raw) return null;

  if (raw === '(查询无结果)') {
    return <span className="auto-sv-empty">查询无结果</span>;
  }

  const kv = tone === 'err' ? null : parseKvLines(raw);
  if (kv) {
    return (
      <div className="auto-sv-wrap">
        <div className="auto-sv-kv">
          {kv.map(([k, v], i) => {
            const vl = v.toLowerCase();
            const boolCls = (vl === 'yes' || vl === 'true' || vl === 'ok') ? ' is-yes'
              : (vl === 'no' || vl === 'false' || vl === 'error') ? ' is-no' : '';
            return (
              <div className="auto-sv-kv-row" key={`${k}-${i}`}>
                <span className="auto-sv-k">{k}</span>
                <span className={`auto-sv-v${boolCls}`}>{v || '—'}</span>
              </div>
            );
          })}
        </div>
        {onCopy && (
          <Tooltip title="复制原始内容">
            <button type="button" className="auto-sv-copy" onClick={() => onCopy(raw)} aria-label="复制">
              <CopyOutlined />
            </button>
          </Tooltip>
        )}
      </div>
    );
  }

  const pretty = tone === 'err' ? null : tryPrettyJson(raw);
  const display = pretty || raw;
  const isLong = display.length > 360 || display.split(/\r?\n/).length > 8;
  const shown = isLong && !full ? `${display.slice(0, 360)}…` : display;

  return (
    <div className="auto-sv-wrap">
      {pretty ? (
        <pre className="auto-sv-code">{shown}</pre>
      ) : (tone !== 'err' && LOOKS_MD.test(raw)) ? (
        <div className="auto-sv-md"><Markdown text={shown} /></div>
      ) : (
        <div className={`auto-sv-text${tone === 'err' ? ' is-err' : ''}`}>{shown}</div>
      )}
      {isLong && (
        <button type="button" className="auto-sv-more" onClick={() => setFull((v) => !v)}>
          {full ? '收起' : `展开全部（${display.length} 字）`}
        </button>
      )}
      {onCopy && (
        <Tooltip title="复制">
          <button type="button" className="auto-sv-copy" onClick={() => onCopy(raw)} aria-label="复制">
            <CopyOutlined />
          </button>
        </Tooltip>
      )}
    </div>
  );
}

function StatusIcon({ status }) {
  if (status === 'ok') return <CheckCircleFilled className="auto-st-ico is-ok" />;
  if (status === 'failed') return <CloseCircleFilled className="auto-st-ico is-err" />;
  if (status === 'running') return <SyncOutlined spin className="auto-st-ico is-run" />;
  return <MinusCircleFilled className="auto-st-ico is-skip" />;
}

function fmtTokens(n) {
  const v = Number(n || 0);
  if (!v) return '';
  if (v < 1000) return `${v} tok`;
  return `${(v / 1000).toFixed(1)}k tok`;
}

export default function AutoRunView({ run, onCopy, extraActions = null }) {
  const steps = run?.steps || [];
  const [filter, setFilter] = useState('all'); // all | failed | skipped | output
  const [query, setQuery] = useState('');
  const [openMap, setOpenMap] = useState(() => ({}));
  const [lastRunId, setLastRunId] = useState(null);
  const outRef = useRef(null);

  // 切换记录时重置默认展开状态：步骤少全展，步骤多（如 45 步）只展失败项，避免刷屏
  if (run && run.id !== lastRunId) {
    setLastRunId(run.id);
    setFilter('all');
    setQuery('');
    const init = {};
    const autoExpandAll = steps.length <= 6;
    steps.forEach((s, idx) => {
      if (autoExpandAll || s.status === 'failed' || s.error) init[idx] = true;
    });
    setOpenMap(init);
  }

  const stats = useMemo(() => {
    let ok = 0; let failed = 0; let skipped = 0; let maxMs = 1; let tokens = 0;
    steps.forEach((s) => {
      if (s.status === 'ok') ok += 1;
      else if (s.status === 'failed') failed += 1;
      else if (s.status === 'skipped') skipped += 1;
      if (Number(s.ms || 0) > maxMs) maxMs = Number(s.ms || 0);
      if (Number(s.tokens || 0) > 0) tokens += Number(s.tokens || 0);
    });
    return { ok, failed, skipped, maxMs, tokens };
  }, [steps]);

  const filteredSteps = useMemo(() => {
    const q = query.trim().toLowerCase();
    return steps.map((step, index) => ({ step, index })).filter(({ step }) => {
      if (filter === 'failed' && step.status !== 'failed' && !step.error) return false;
      if (filter === 'skipped' && step.status !== 'skipped') return false;
      if (filter === 'output' && (!step.result || step.result === '(查询无结果)')) return false;
      if (q) {
        const hay = `${step.title || ''} ${step.type || ''} ${step.detail || ''} ${step.result || ''} ${step.error || ''}`.toLowerCase();
        if (!hay.includes(q)) return false;
      }
      return true;
    });
  }, [steps, filter, query]);

  if (!run) return null;

  const allExpanded = filteredSteps.length > 0 && filteredSteps.every(({ index }) => openMap[index]);
  const toggleAll = () => {
    if (allExpanded) {
      setOpenMap({});
    } else {
      const next = { ...openMap };
      filteredSteps.forEach(({ index }) => { next[index] = true; });
      setOpenMap(next);
    }
  };

  const toggleOne = (idx) => {
    setOpenMap((prev) => ({ ...prev, [idx]: !prev[idx] }));
  };

  return (
    <div className="auto-rv">
      {/* 顶部运行摘要 */}
      <div className="auto-run-head">
        <div className="auto-run-head-main">
          <Tag color={RUN_TAG[run.status] || 'default'} style={{ margin: 0 }}>
            {RUN_TEXT[run.status] || run.status}
          </Tag>
          <span className="auto-run-sub">
            {triggerText(run.trigger)}执行 · {fmtAgo(run.started_at)}
            {run.finished_at ? ` · 耗时 ${fmtDuration(run.finished_at - run.started_at)}` : ''}
            {stats.tokens > 0 ? ` · ${fmtTokens(stats.tokens)}` : ''}
          </span>
        </div>
        <div className="auto-run-head-acts">
          {extraActions}
          {run.output_md && (
            <Button
              size="small"
              icon={<VerticalAlignBottomOutlined />}
              onClick={() => outRef.current?.scrollIntoView({ behavior: 'smooth', block: 'start' })}
            >
              跳到结果
            </Button>
          )}
        </div>
      </div>

      {run.error ? <div className="auto-run-error">{run.error}</div> : null}

      {/* 步骤筛选与控制工具条 */}
      {steps.length > 0 && (
        <div className="auto-rv-bar">
          <div className="auto-rv-pills">
            <button type="button" className={`auto-rv-pill${filter === 'all' ? ' on' : ''}`} onClick={() => setFilter('all')}>
              全部 <em>{steps.length}</em>
            </button>
            {stats.failed > 0 && (
              <button type="button" className={`auto-rv-pill is-err${filter === 'failed' ? ' on' : ''}`} onClick={() => setFilter('failed')}>
                失败 <em>{stats.failed}</em>
              </button>
            )}
            {stats.skipped > 0 && (
              <button type="button" className={`auto-rv-pill${filter === 'skipped' ? ' on' : ''}`} onClick={() => setFilter('skipped')}>
                跳过 <em>{stats.skipped}</em>
              </button>
            )}
            <button type="button" className={`auto-rv-pill${filter === 'output' ? ' on' : ''}`} onClick={() => setFilter('output')}>
              有产出
            </button>
          </div>
          <div className="auto-rv-tools">
            <Input
              size="small"
              allowClear
              prefix={<SearchOutlined style={{ color: 'var(--text3)' }} />}
              placeholder="搜步骤…"
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              style={{ width: 132 }}
            />
            <Button size="small" type="text" onClick={toggleAll}>
              {allExpanded ? '折叠全部' : '展开全部'}
            </Button>
          </div>
        </div>
      )}

      {/* 步骤时间轴 */}
      {steps.length > 0 && (
        <div className="auto-steps">
          {filteredSteps.map(({ step, index }) => {
            const isOpen = Boolean(openMap[index]);
            const hasBody = Boolean(step.detail || step.result || step.error);
            const summary = summarizeStep(step);
            const pct = step.ms ? Math.max(4, Math.min(100, (Number(step.ms) / stats.maxMs) * 100)) : 0;
            return (
              <div
                className={`auto-step${isOpen ? ' is-open' : ''}${step.status === 'failed' ? ' is-failed' : ''}${step.status === 'skipped' ? ' is-skipped' : ''}`}
                key={`${step.node_id || 'x'}-${index}`}
              >
                <button
                  type="button"
                  className="auto-step-head"
                  onClick={() => hasBody && toggleOne(index)}
                  disabled={!hasBody}
                >
                  <span className="auto-step-idx">{index + 1}</span>
                  <StatusIcon status={step.status} />
                  <span className="auto-step-title">{step.title || step.type || '步骤'}</span>
                  {!isOpen && summary.text && (
                    <span className={`auto-step-snip is-${summary.tone}`}>{summary.text}</span>
                  )}
                  <span className="auto-step-meta">
                    {step.tokens > 0 ? (
                      <span className="auto-step-tok">
                        {fmtTokens(step.tokens)}
                      </span>
                    ) : null}
                    {step.ms ? (
                      <>
                        <span className="auto-step-bar" aria-hidden="true">
                          <i style={{ width: `${pct}%` }} />
                        </span>
                        <span className="auto-step-ms">{fmtMs(step.ms)}</span>
                      </>
                    ) : null}
                    {hasBody && <DownOutlined className="auto-step-arrow" />}
                  </span>
                </button>
                {hasBody && isOpen && (
                  <div className="auto-step-body">
                    {step.detail ? (
                      <div className="auto-step-row">
                        <span className="auto-step-key">输入</span>
                        <StepValue text={step.detail} onCopy={onCopy} />
                      </div>
                    ) : null}
                    {step.result ? (
                      <div className="auto-step-row">
                        <span className="auto-step-key">产出</span>
                        <StepValue text={step.result} onCopy={onCopy} />
                      </div>
                    ) : null}
                    {step.error ? (
                      <div className="auto-step-row">
                        <span className="auto-step-key auto-step-key-err">错误</span>
                        <StepValue text={step.error} tone="err" onCopy={onCopy} />
                      </div>
                    ) : null}
                  </div>
                )}
              </div>
            );
          })}
          {!filteredSteps.length && (
            <div className="auto-rv-empty">当前筛选条件下没有匹配的节点</div>
          )}
        </div>
      )}

      {/* 最终结果 */}
      {run.output_md ? (
        <div className="auto-out-section" ref={outRef}>
          <div className="auto-out-head">
            <span>最终结果</span>
            <Button size="small" type="text" icon={<CopyOutlined />}
              onClick={() => onCopy?.(run.output_md)}>复制</Button>
          </div>
          <AutoResult text={run.output_md} />
        </div>
      ) : null}
    </div>
  );
}
