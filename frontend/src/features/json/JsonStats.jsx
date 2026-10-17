/* 统计面板：填满右栏的结构仪表盘。
 * 指标卡 → 类型分布环 + 顶层结构列表 → 质量检查。
 * 顶层结构直接可点，跳到树视图对应节点；不让大块空白留在下面。
 */
import React, { useMemo } from 'react';
import { AimOutlined, CheckCircleOutlined, WarningOutlined } from '@ant-design/icons';
import { formatBytes, previewValue, typeOf } from './core/parse.js';
import { joinPath } from './core/path.js';

const TYPES = [
  { key: 'objects', label: '对象', tone: 'blue' },
  { key: 'arrays', label: '数组', tone: 'cyan' },
  { key: 'strings', label: '字符串', tone: 'green' },
  { key: 'numbers', label: '数字', tone: 'orange' },
  { key: 'booleans', label: '布尔', tone: 'purple' },
  { key: 'nulls', label: 'null', tone: 'gray' },
];

const TONE_VAR = {
  blue: 'var(--primary)',
  cyan: 'var(--cyan)',
  green: 'var(--green)',
  orange: 'var(--orange)',
  purple: 'var(--purple)',
  gray: 'var(--text3)',
};

function makeEntry(path, name, value) {
  const type = typeOf(value);
  let detail;
  if (Array.isArray(value)) detail = `${value.length.toLocaleString()} 项`;
  else if (value && typeof value === 'object') detail = `${Object.keys(value).length.toLocaleString()} 个键`;
  else detail = previewValue(value, 44);
  return { path, name, type, detail };
}

export default function JsonStats({ result, elapsed, sourceSize, data, onReveal }) {
  const stats = result?.stats;
  const distribution = useMemo(() => TYPES.map((t) => ({
    ...t,
    count: stats?.[t.key] || 0,
  })), [stats]);
  const total = distribution.reduce((n, x) => n + x.count, 0);
  const warns = (result?.duplicates?.length || 0) + (result?.bigInts?.length || 0);

  const top = useMemo(() => {
    if (data === undefined) return { entries: [], total: 0, truncated: false };
    if (Array.isArray(data)) {
      return {
        entries: data.slice(0, 60).map((v, i) => makeEntry(joinPath('$', i), `[${i}]`, v)),
        total: data.length,
        truncated: data.length > 60,
      };
    }
    if (data && typeof data === 'object') {
      const keys = Object.keys(data);
      return {
        entries: keys.slice(0, 60).map((k) => makeEntry(joinPath('$', k), k, data[k])),
        total: keys.length,
        truncated: keys.length > 60,
      };
    }
    return { entries: [makeEntry('$', '$', data)], total: 1, truncated: false };
  }, [data]);

  const segments = useMemo(() => {
    let offset = 0;
    return distribution.filter((x) => x.count > 0).map((x) => {
      const pct = total ? (x.count / total) * 100 : 0;
      const seg = { ...x, pct, offset };
      offset += pct;
      return seg;
    });
  }, [distribution, total]);

  if (!stats) return <div className="jst-empty">解析成功后会显示结构统计。</div>;

  return (
    <div className="jst">
      <div className="jst-grid">
        <div><span>总节点</span><b>{stats.nodes.toLocaleString()}</b></div>
        <div><span>最大深度</span><b>{stats.maxDepth}</b></div>
        <div><span>键总数</span><b>{stats.keys.toLocaleString()}</b></div>
        <div><span>最大数组</span><b>{stats.maxArray.toLocaleString()}</b></div>
        <div><span>最大对象</span><b>{stats.maxObject.toLocaleString()}</b></div>
        <div><span>解析耗时</span><b>{elapsed < 1 ? '<1' : Math.round(elapsed)} ms</b></div>
        <div><span>行数</span><b>{(result.lines || 0).toLocaleString()}</b></div>
        <div><span>大小</span><b>{sourceSize ? formatBytes(sourceSize) : `${(result.length || 0).toLocaleString()} 字符`}</b></div>
        <div><span>格式</span><b>{result.mode === 'jsonl' ? 'JSONL' : 'JSON'}</b></div>
      </div>

      <div className="jst-main">
        <section className="jst-card jst-types">
          <div className="jst-card-head"><b>类型分布</b><span>{total.toLocaleString()} 个节点</span></div>
          <div className="jst-donut-wrap">
            <svg viewBox="0 0 42 42" className="jst-donut" aria-hidden="true">
              <circle className="jst-donut-track" cx="21" cy="21" r="15.9155" pathLength="100" />
              {segments.map((seg) => (
                <circle
                  key={seg.key}
                  cx="21" cy="21" r="15.9155"
                  pathLength="100"
                  fill="none"
                  stroke={TONE_VAR[seg.tone]}
                  strokeWidth="5.5"
                  strokeDasharray={`${seg.pct} ${100 - seg.pct}`}
                  strokeDashoffset={-seg.offset}
                  transform="rotate(-90 21 21)"
                />
              ))}
            </svg>
            <div className="jst-donut-center">
              <b>{stats.nodes.toLocaleString()}</b>
              <span>节点</span>
            </div>
          </div>
          <div className="jst-legend">
            {distribution.map((x) => (
              <span key={x.key}>
                <i className={x.tone} />
                {x.label}
                <b>{x.count.toLocaleString()}</b>
                <em>{total ? `${((x.count / total) * 100).toFixed(1)}%` : '0%'}</em>
              </span>
            ))}
          </div>
          <div className="jst-card-foot">占比按节点数计算</div>
        </section>

        <section className="jst-card jst-structure">
          <div className="jst-card-head">
            <b>顶层结构</b>
            <span>{top.total.toLocaleString()} 项{top.truncated ? ' · 前 60' : ''}</span>
          </div>
          <div className="jst-list">
            {!top.entries.length ? <div className="jst-empty">没有可展示的顶层节点</div> : null}
            {top.entries.map((entry) => (
              <button
                type="button"
                className="jst-entry"
                key={entry.path}
                title={`在树中定位 ${entry.path}`}
                onClick={() => onReveal?.(entry.path)}
              >
                <span className={`jst-entry-type t-${entry.type}`}>{entry.type}</span>
                <span className="jst-entry-name">{entry.name}</span>
                <span className="jst-entry-detail">{entry.detail}</span>
                <AimOutlined className="jst-entry-go" />
              </button>
            ))}
          </div>
          <div className="jst-card-foot">点任意一项在树中定位</div>
        </section>
      </div>

      <section className={`jst-card jst-health${warns ? ' has-warn' : ''}`}>
        <div className="jst-card-head">
          <b>质量检查</b>
          {warns ? <span>{warns} 个提醒</span> : <span className="jst-health-ok"><CheckCircleOutlined /> 未发现问题</span>}
        </div>
        {!warns ? (
          <div className="jst-health-copy">
            没发现重复键，也没有超过 2^53 的整数；这份文档可以安全地交给 JavaScript 处理。
          </div>
        ) : null}
        {result.duplicates?.length ? (
          <div className="jst-warn">
            <h4><WarningOutlined /> 重复键 {result.duplicates.length}{result.duplicates.length >= 100 ? '+' : ''}</h4>
            <p>JSON.parse 和多数解析器会静默保留最后一个值，这些键在文档里出现了不止一次。</p>
            {result.duplicates.slice(0, 20).map((d, i) => (
              <button type="button" className="jst-path" key={`${d.path}-${i}`} onClick={() => onReveal?.(d.path)}>
                <AimOutlined /> {d.line ? `第 ${d.line} 行 · ` : ''}{d.path}
              </button>
            ))}
          </div>
        ) : null}
        {result.bigInts?.length ? (
          <div className="jst-warn">
            <h4><WarningOutlined /> 大整数精度 {result.bigInts.length}{result.bigInts.length >= 100 ? '+' : ''}</h4>
            <p>超过 2^53 的整数在 JavaScript 里无法精确表示，页面里的值可能已经四舍五入；需要原样保留请当作字符串处理。</p>
            {result.bigInts.slice(0, 20).map((b, i) => (
              <button type="button" className="jst-raw" key={`${b.path}-${i}`} onClick={() => onReveal?.(b.path)}>
                <span><AimOutlined /> {b.line ? `第 ${b.line} 行 · ` : ''}{b.path}</span>
                <code>{b.raw}</code>
              </button>
            ))}
          </div>
        ) : null}
      </section>
    </div>
  );
}
