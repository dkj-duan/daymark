import React from 'react';
import { fmtStars, SERIES_COLORS } from './langColors.js';

/** 卡片内迷你星标趋势折线（至少 2 个点才绘制，零额外依赖）。 */
export function Sparkline({ points = [], width = 72, height = 22, color = 'var(--primary)' }) {
  const vals = (points || []).map((v) => Number(v || 0)).filter((v) => v > 0);
  if (vals.length < 2) return null;
  const min = Math.min(...vals);
  const max = Math.max(...vals);
  const range = Math.max(1, max - min);
  const padX = 2;
  const padY = 3;
  const innerW = width - padX * 2;
  const innerH = height - padY * 2;
  const coords = vals.map((v, i) => {
    const x = padX + (i / (vals.length - 1)) * innerW;
    const y = padY + innerH - ((v - min) / range) * innerH;
    return [x, y];
  });
  const lineD = coords.map(([x, y], i) => `${i === 0 ? 'M' : 'L'}${x.toFixed(1)},${y.toFixed(1)}`).join(' ');
  const areaD = `${lineD} L${coords[coords.length - 1][0].toFixed(1)},${height} L${coords[0][0].toFixed(1)},${height} Z`;
  const last = coords[coords.length - 1];
  const rising = vals[vals.length - 1] >= vals[0];
  const stroke = color || (rising ? '#16a34a' : '#e5484d');

  return (
    <svg
      className="trend-spark"
      width={width}
      height={height}
      viewBox={`0 0 ${width} ${height}`}
      aria-hidden="true"
    >
      <path d={areaD} fill={stroke} opacity="0.12" />
      <path d={lineD} fill="none" stroke={stroke} strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round" />
      <circle cx={last[0]} cy={last[1]} r="2.2" fill={stroke} />
    </svg>
  );
}

/** 详情抽屉 / 对比弹窗使用的完整 SVG 折线图。 */
export function HistoryChart({ dates = [], series = [], height = 220 }) {
  const validDates = dates || [];
  const allVals = [];
  for (const s of series || []) {
    for (const v of s.values || []) {
      if (typeof v === 'number' && v > 0) allVals.push(v);
    }
  }
  if (!validDates.length || !allVals.length) {
    return (
      <div className="trend-chart-empty">
        暂无足够的历史快照数据（调度器每天自动抓取后，这里会自动绘出星标增长曲线）。
      </div>
    );
  }
  const width = 620;
  const padL = 54;
  const padR = 18;
  const padT = 16;
  const padB = 30;
  const innerW = width - padL - padR;
  const innerH = height - padT - padB;
  const minVal = Math.min(...allVals);
  const maxVal = Math.max(...allVals);
  const padRange = Math.max(10, (maxVal - minVal) * 0.12);
  const yMin = Math.max(0, minVal - padRange);
  const yMax = maxVal + padRange;
  const ySpan = Math.max(1, yMax - yMin);

  const xAt = (i) => (validDates.length <= 1
    ? padL + innerW / 2
    : padL + (i / (validDates.length - 1)) * innerW);
  const yAt = (v) => padT + innerH - ((v - yMin) / ySpan) * innerH;

  const yTicks = [0, 0.25, 0.5, 0.75, 1].map((t) => Math.round(yMin + ySpan * t));
  const xStep = Math.max(1, Math.ceil(validDates.length / 6));

  return (
    <div className="trend-chart-wrap">
      <svg viewBox={`0 0 ${width} ${height}`} className="trend-chart-svg">
        {yTicks.map((tv) => {
          const y = yAt(tv);
          return (
            <g key={tv}>
              <line x1={padL} y1={y} x2={width - padR} y2={y} stroke="var(--soft-border)" strokeDasharray="3 3" />
              <text x={padL - 8} y={y + 4} textAnchor="end" fontSize="11" fill="var(--text3)">
                {fmtStars(tv)}
              </text>
            </g>
          );
        })}

        {validDates.map((d, i) => {
          if (i % xStep !== 0 && i !== validDates.length - 1) return null;
          return (
            <text key={d} x={xAt(i)} y={height - 8} textAnchor="middle" fontSize="10.5" fill="var(--text3)">
              {d.slice(5)}
            </text>
          );
        })}

        {(series || []).map((s, si) => {
          const color = SERIES_COLORS[si % SERIES_COLORS.length];
          const pts = [];
          (s.values || []).forEach((v, i) => {
            if (typeof v === 'number' && v > 0) pts.push({ x: xAt(i), y: yAt(v), v, d: validDates[i] });
          });
          if (!pts.length) return null;
          const dStr = pts.map((p, i) => `${i === 0 ? 'M' : 'L'}${p.x.toFixed(1)},${p.y.toFixed(1)}`).join(' ');
          return (
            <g key={s.repo}>
              {pts.length >= 2 && (
                <path d={dStr} fill="none" stroke={color} strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round" />
              )}
              {pts.map((p) => (
                <circle key={`${s.repo}-${p.d}`} cx={p.x} cy={p.y} r="3.4" fill={color} stroke="var(--surface)" strokeWidth="1.5">
                  <title>{`${s.repo} · ${p.d}: ${p.v.toLocaleString()} ★`}</title>
                </circle>
              ))}
            </g>
          );
        })}
      </svg>

      <div className="trend-chart-legend">
        {(series || []).map((s, si) => (
          <span key={s.repo} className="trend-chart-leg-item">
            <i style={{ background: SERIES_COLORS[si % SERIES_COLORS.length] }} />
            <span>{s.repo}</span>
            {s.latest_stars > 0 && <b>{fmtStars(s.latest_stars)}</b>}
          </span>
        ))}
      </div>
    </div>
  );
}
