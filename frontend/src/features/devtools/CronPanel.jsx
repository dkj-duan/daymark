import React, { useMemo, useState } from 'react';
import { App as AntApp, Button, Tooltip } from 'antd';
import {
  ClockCircleOutlined, CodeOutlined, CopyOutlined, ThunderboltOutlined,
} from '@ant-design/icons';
import { CRON_PRESETS, parseCronExpression } from './devUtils.js';

const FIELD_META = [
  { label: '分钟', range: '0-59' },
  { label: '小时', range: '0-23' },
  { label: '日期', range: '1-31' },
  { label: '月份', range: '1-12' },
  { label: '星期', range: '0-6 (0=日)' },
];

const SYNTAX_TIPS = [
  { sym: '*', desc: '任意' },
  { sym: ',', desc: '列举 9,18' },
  { sym: '-', desc: '区间 1-5' },
  { sym: '*/n', desc: '步进 */15' },
  { sym: '0/7', desc: '周日' },
];

export default function CronPanel({ go }) {
  const { message } = AntApp.useApp();
  const [expr, setExpr] = useState('0 9 * * 1-5');

  const parsed = useMemo(() => parseCronExpression(expr, 10), [expr]);
  const rawParts = useMemo(() => {
    const p = expr.trim().split(/\s+/);
    return Array.from({ length: 5 }, (_, i) => p[i] ?? '*');
  }, [expr]);

  const updateField = (idx, val) => {
    const next = [...rawParts];
    next[idx] = val.replace(/\s+/g, '') || '*';
    setExpr(next.join(' '));
  };

  const copyExpr = (tipText = '已复制 Cron 表达式') => {
    navigator.clipboard.writeText(expr.trim()).then(
      () => message.success(tipText),
      () => message.error('复制失败'),
    );
  };

  return (
    <div className="dt-panel dt-cron-panel">
      <div className="dt-cron-hero">
        <div className="dt-cron-input-row">
          <input
            type="text"
            className="dt-cron-main-input dt-mono"
            value={expr}
            onChange={(e) => setExpr(e.target.value)}
            placeholder="例如：0 9 * * 1-5"
            spellCheck={false}
          />
          <Button size="small" icon={<CopyOutlined />} onClick={() => copyExpr()}>复制表达式</Button>
          <Tooltip title="复制表达式并跳转到自动化任务页">
            <Button
              size="small"
              type="primary"
              ghost
              icon={<ThunderboltOutlined />}
              onClick={() => {
                copyExpr('已复制表达式，正在前往自动化任务');
                go?.('#/auto');
              }}
            >
              用于自动化
            </Button>
          </Tooltip>
          <Tooltip title="复制表达式并跳转到 SSH 运维页配置定时巡检">
            <Button
              size="small"
              icon={<CodeOutlined />}
              onClick={() => {
                copyExpr('已复制表达式，正在前往 SSH 终端');
                go?.('#/ssh');
              }}
            >
              用于 SSH 巡检
            </Button>
          </Tooltip>
        </div>

        <div className="dt-cron-fields">
          {FIELD_META.map((meta, idx) => (
            <label key={meta.label} className="dt-cron-field">
              <div className="dt-cron-field-top">
                <span className="dt-cron-field-label">{meta.label}</span>
                <span className="dt-cron-field-hint">{meta.range}</span>
              </div>
              <input
                type="text"
                className="dt-cron-field-input dt-mono"
                value={rawParts[idx]}
                onChange={(e) => updateField(idx, e.target.value)}
                spellCheck={false}
              />
            </label>
          ))}
        </div>

        {parsed.ok ? (
          <div className="dt-cron-summary">
            <ClockCircleOutlined />
            <span>{parsed.summary}</span>
          </div>
        ) : (
          <div className="dt-alert is-err">{parsed.error}</div>
        )}
      </div>

      <div className="dt-split-cron">
        <section className="dt-pane dt-cron-presets-pane">
          <div className="dt-pane-head">
            <div className="dt-pane-title"><span>常用表达式预设</span></div>
            <span className="dt-meta">点击立即填入</span>
          </div>

          <div className="dt-cron-preset-grid is-compact">
            {CRON_PRESETS.map((item) => (
              <button
                key={item.expr}
                type="button"
                className={`dt-cron-preset-btn${expr.trim() === item.expr ? ' is-active' : ''}`}
                onClick={() => setExpr(item.expr)}
              >
                <div className="dt-cp-top">
                  <span className="dt-cp-label">{item.label}</span>
                  <span className="dt-cp-group">{item.group}</span>
                </div>
                <code className="dt-cp-expr">{item.expr}</code>
              </button>
            ))}
          </div>

          <div className="dt-cron-syntax-bar">
            <span className="dt-syntax-bar-title">语法速查</span>
            {SYNTAX_TIPS.map((t) => (
              <span key={t.sym} className="dt-syntax-pill">
                <code>{t.sym}</code>
                <span>{t.desc}</span>
              </span>
            ))}
          </div>
        </section>

        <section className="dt-pane dt-cron-runs">
          <div className="dt-pane-head">
            <div className="dt-pane-title"><span>未来 10 次触发时间</span></div>
            <span className="dt-meta">基于当前本机时区</span>
          </div>
          {parsed.ok && parsed.runs.length > 0 ? (
            <ol className="dt-run-list">
              {parsed.runs.map((run, idx) => (
                <li key={run.ts} className="dt-run-item">
                  <span className="dt-run-no">{String(idx + 1).padStart(2, '0')}</span>
                  <span className="dt-run-time dt-mono">{run.text}</span>
                  <span className="dt-run-week">{run.weekday}</span>
                  <span className="dt-run-rel">{run.relative}</span>
                </li>
              ))}
            </ol>
          ) : (
            <div className="dt-empty">
              {parsed.ok ? '未来 4 年内未匹配到触发时刻' : '请先修正 Cron 表达式'}
            </div>
          )}
        </section>
      </div>
    </div>
  );
}
