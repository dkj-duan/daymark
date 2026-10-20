/* 手写 SVG 图表：sparkline / lineChart / beatStrip。
 * 直接操作传入的 DOM 容器绘制（React 里配合 ref 使用），零图表库依赖。
 * 主题相关颜色走 CSS class / var，黑夜模式无需重绘。 */
const NS = 'http://www.w3.org/2000/svg';
/* 颜色用 CSS 令牌（深浅色自动切换）；SVG 表现属性不认 var()，
   el() 会把 var(...) 值改走 style（参与 CSS 级联） */
const COLOR = { up: 'var(--green)', degraded: 'var(--orange)', down: 'var(--red)', pending: 'var(--primary)' };
const LINE = 'var(--primary)';
const HB_CLASS = { 0: 'down', 1: 'up', 2: 'degraded' };
let uid = 0;

function el(tag, attrs) {
  const n = document.createElementNS(NS, tag);
  for (const k in attrs) {
    const v = attrs[k];
    if (typeof v === 'string' && v.startsWith('var(')) n.style.setProperty(k, v);
    else n.setAttribute(k, attrs[k]);
  }
  return n;
}

function fmtLat(l) {
  if (l == null) return '—';
  return l >= 10000 ? (l / 1000).toFixed(1) + 's' : Math.round(l) + 'ms';
}

function fmtFull(t) {
  const d = new Date(t);
  const p = (n) => String(n).padStart(2, '0');
  return `${d.getMonth() + 1}-${p(d.getDate())} ${p(d.getHours())}:${p(d.getMinutes())}:${p(d.getSeconds())}`;
}

function fmtClock(t) {
  const d = new Date(t);
  const p = (n) => String(n).padStart(2, '0');
  return `${p(d.getHours())}:${p(d.getMinutes())}`;
}

function niceCeil(v) {
  if (!(v > 0)) return 10;
  const p = Math.pow(10, Math.floor(Math.log10(v)));
  for (const m of [1, 2, 2.5, 5, 10]) if (v <= m * p) return m * p;
  return 10 * p;
}

function esc(s) {
  return String(s == null ? '' : s).replace(/[&<>"']/g,
    (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
}

/* Catmull-Rom 转贝塞尔平滑曲线，控制点钳制在绘图区内防过冲 */
function smoothPath(pts, yMin, yMax) {
  if (pts.length < 3) {
    return pts.map((p, i) => (i ? 'L' : 'M') + p[0].toFixed(1) + ' ' + p[1].toFixed(1)).join(' ');
  }
  const clamp = (v) => Math.min(Math.max(v, yMin), yMax);
  let d = `M${pts[0][0].toFixed(1)} ${pts[0][1].toFixed(1)}`;
  for (let i = 0; i < pts.length - 1; i++) {
    const p0 = pts[Math.max(i - 1, 0)], p1 = pts[i], p2 = pts[i + 1], p3 = pts[Math.min(i + 2, pts.length - 1)];
    const c1x = p1[0] + (p2[0] - p0[0]) / 6, c1y = clamp(p1[1] + (p2[1] - p0[1]) / 6);
    const c2x = p2[0] - (p3[0] - p1[0]) / 6, c2y = clamp(p2[1] - (p3[1] - p1[1]) / 6);
    d += `C${c1x.toFixed(1)} ${c1y.toFixed(1)} ${c2x.toFixed(1)} ${c2y.toFixed(1)} ${p2[0].toFixed(1)} ${p2[1].toFixed(1)}`;
  }
  return d;
}

function gradientDefs(svg, id, color) {
  const defs = el('defs', {});
  const grad = el('linearGradient', { id, x1: 0, y1: 0, x2: 0, y2: 1 });
  grad.appendChild(el('stop', { offset: '0%', 'stop-color': color, 'stop-opacity': .3 }));
  grad.appendChild(el('stop', { offset: '100%', 'stop-color': color, 'stop-opacity': 0 }));
  defs.appendChild(grad);
  svg.appendChild(defs);
}

export function sparkline(container, points, opts = {}) {
  container.innerHTML = '';
  if (!points || !points.length) return;
  const w = Math.max(container.clientWidth || 110, 60);
  const h = opts.height || 30;
  const id = `vg-spark-${++uid}`;
  const svg = el('svg', { viewBox: `0 0 ${w} ${h}`, width: '100%', height: h, preserveAspectRatio: 'none' });
  const max = Math.max(...points.map((p) => p.l || 0), 1);
  const step = w / Math.max(points.length - 1, 1);
  const xy = points.map((p, i) => [i * step, h - 2 - (p.l || 0) / max * (h - 7)]);
  const last = points[points.length - 1];
  const stroke = last.s === 0 ? COLOR.down : last.s === 2 ? COLOR.degraded : LINE;

  gradientDefs(svg, id, stroke);
  const lineD = smoothPath(xy, 1, h - 1);
  svg.appendChild(el('path', { d: `${lineD} L ${w} ${h} L 0 ${h} Z`, fill: `url(#${id})` }));
  svg.appendChild(el('path', {
    d: lineD, fill: 'none', stroke, 'stroke-width': 1.5,
    'stroke-linecap': 'round', 'vector-effect': 'non-scaling-stroke',
  }));
  container.appendChild(svg);
}

export function lineChart(container, points, opts = {}) {
  container.innerHTML = '';
  const w = Math.max(container.clientWidth || 640, 240);
  /* 高度优先取容器实际高度（详情页一屏布局让图表随窗口伸缩），
     没量到（初次挂载/隐藏）再落回 260，并夹在合理区间防极端窗口 */
  const h = opts.height || Math.max(170, Math.min(340, container.clientHeight || 260));
  const padL = 52, padR = 14, padT = 16, padB = 28;
  const svg = el('svg', { viewBox: `0 0 ${w} ${h}`, width: '100%', height: h });
  container.style.position = 'relative';
  container.appendChild(svg);

  if (!points || !points.length) {
    const t = el('text', { x: w / 2, y: h / 2, 'text-anchor': 'middle', class: 'axis' });
    t.textContent = '暂无数据';
    svg.appendChild(t);
    return;
  }
  const t0 = points[0].t, t1 = points[points.length - 1].t || t0 + 1;
  const okLats = points.filter((p) => p.s !== 0).map((p) => Math.max(p.l, 0));
  const yMax = niceCeil(Math.max(...okLats, 10) * 1.15);
  const X = (t) => padL + (t - t0) / (t1 - t0 || 1) * (w - padL - padR);
  const Y = (l) => padT + (1 - Math.max(l, 0) / yMax) * (h - padT - padB);

  for (let i = 0; i <= 4; i++) {
    const v = yMax * i / 4, y = Y(v);
    svg.appendChild(el('line', {
      x1: padL, x2: w - padR, y1: y, y2: y, class: 'chart-grid',
      'stroke-width': 1, 'stroke-dasharray': i === 0 ? 'none' : '3 5',
    }));
    const lbl = el('text', { x: padL - 9, y: y + 3, 'text-anchor': 'end', class: 'axis' });
    lbl.textContent = i === 4
      ? (v >= 1000 ? (v / 1000).toFixed(1).replace(/\.0$/, '') + 's' : Math.round(v) + 'ms')
      : (v >= 1000 ? (v / 1000).toFixed(1).replace(/\.0$/, '') + 's' : Math.round(v) + '');
    svg.appendChild(lbl);
  }
  for (let i = 0; i <= 4; i++) {
    const t = t0 + (t1 - t0) * i / 4;
    const lbl = el('text', {
      x: X(t), y: h - 9, 'text-anchor': i === 0 ? 'start' : i === 4 ? 'end' : 'middle', class: 'axis',
    });
    lbl.textContent = opts.spanMs && opts.spanMs <= 3600e3 * 2 ? fmtClock(t) : fmtFull(t).slice(0, 11);
    svg.appendChild(lbl);
  }

  let i = 0; // 故障区间底纹
  while (i < points.length) {
    if (points[i].s === 0) {
      let j = i;
      while (j < points.length && points[j].s === 0) j++;
      const x1 = X(points[Math.max(i - 1, 0)].t);
      const x2 = X(points[Math.min(j, points.length - 1)].t);
      svg.appendChild(el('rect', {
        x: x1, y: padT, width: Math.max(x2 - x1, 2), height: h - padT - padB,
        class: 'chart-fail-band',
      }));
      i = j;
    } else i++;
  }

  const xy = points.map((p) => [X(p.t), Y(p.l)]);
  const id = `vg-line-${++uid}`;
  gradientDefs(svg, id, LINE);
  const lineD = smoothPath(xy, padT, h - padB);
  svg.appendChild(el('path', { d: `${lineD} L ${xy[xy.length - 1][0].toFixed(1)} ${h - padB} L ${xy[0][0].toFixed(1)} ${h - padB} Z`, fill: `url(#${id})` }));
  svg.appendChild(el('path', { d: lineD, fill: 'none', stroke: LINE, 'stroke-width': 2, 'stroke-linecap': 'round' }));

  const guide = el('line', { y1: padT, y2: h - padB, class: 'chart-guide', 'stroke-dasharray': '3 4', visibility: 'hidden' });
  const dot = el('circle', { r: 4.5, fill: LINE, class: 'chart-dot-ring', 'stroke-width': 2, visibility: 'hidden' });
  svg.appendChild(guide);
  svg.appendChild(dot);
  const tip = document.createElement('div');
  tip.className = 'chart-tip';
  tip.style.display = 'none';
  container.appendChild(tip);

  svg.addEventListener('mousemove', (ev) => {
    const rect = svg.getBoundingClientRect();
    const px = (ev.clientX - rect.left) / rect.width * w;
    let best = 0, bd = Infinity;
    points.forEach((p, idx) => {
      const dx = Math.abs(X(p.t) - px);
      if (dx < bd) { bd = dx; best = idx; }
    });
    const p = points[best];
    guide.setAttribute('x1', X(p.t)); guide.setAttribute('x2', X(p.t));
    guide.setAttribute('visibility', 'visible');
    dot.setAttribute('cx', X(p.t)); dot.setAttribute('cy', Y(p.l));
    dot.style.fill = p.s === 0 ? COLOR.down : p.s === 2 ? COLOR.degraded : LINE;
    dot.setAttribute('visibility', 'visible');
    tip.style.display = 'block';
    tip.innerHTML = `${fmtFull(p.t)}<br>${p.s === 0
      ? '<b class="tip-fail">失败</b>'
      : '<b>' + fmtLat(p.l) + '</b>'}${p.msg ? '<br>' + esc(p.msg).slice(0, 70) : ''}`;
    const tx = Math.min(Math.max(X(p.t) / w * rect.width + 14, 0), Math.max(rect.width - 180, 0));
    tip.style.left = tx + 'px';
    tip.style.top = Math.max(Y(p.l) / h * rect.height - 18, 0) + 'px';
  });
  svg.addEventListener('mouseleave', () => {
    guide.setAttribute('visibility', 'hidden');
    dot.setAttribute('visibility', 'hidden');
    tip.style.display = 'none';
  });
}

export function beatStrip(container, beats, opts = {}) {
  container.innerHTML = '';
  const limit = opts.limit || 100;
  const list = (beats || []).slice(-limit);
  const wrap = document.createElement('div');
  wrap.className = 'beat-strip';
  for (const raw of list) {
    // 兼容 API 心跳字段（time/status/latency）与图表点字段（t/s/l）
    const b = { t: raw.t ?? raw.time, s: raw.s ?? raw.status, l: raw.l ?? raw.latency, msg: raw.msg };
    const d = document.createElement('div');
    d.className = 'beat ' + (HB_CLASS[b.s] || 'pending');
    d.title = `${fmtFull(b.t)} · ${b.s === 0 ? '失败' : fmtLat(b.l)}${b.msg ? ' · ' + b.msg : ''}`;
    wrap.appendChild(d);
  }
  container.appendChild(wrap);
}
