/* 手写 SVG 图表：sparkline / lineChart / beatStrip。
 * 直接操作传入的 DOM 容器绘制（React 里配合 ref 使用），零图表库依赖。
 * 主题相关颜色走 CSS class / var，黑夜模式无需重绘。
 * 曲线采用 Fritsch-Carlson 单调三次插值，保证非均匀时间间隔绝不回绕或过冲。 */
const NS = 'http://www.w3.org/2000/svg';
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

/* Fritsch-Carlson 单调三次样条：控制点严格落在相邻两点 X 区间内，
   非均匀时间间隔下绝不会出现 X 轴倒绕打结，也不会在峰谷处过冲。 */
function smoothPath(rawPts, yMin, yMax) {
  if (!rawPts.length) return '';
  // 合并 X 坐标几乎重合的点，避免除零
  const pts = [rawPts[0]];
  for (let i = 1; i < rawPts.length; i++) {
    const prev = pts[pts.length - 1];
    if (rawPts[i][0] - prev[0] > 0.25) {
      pts.push(rawPts[i]);
    } else {
      pts[pts.length - 1] = rawPts[i];
    }
  }
  const n = pts.length;
  if (n < 2) return `M${pts[0][0].toFixed(1)} ${pts[0][1].toFixed(1)}`;
  if (n === 2) {
    return `M${pts[0][0].toFixed(1)} ${pts[0][1].toFixed(1)} L${pts[1][0].toFixed(1)} ${pts[1][1].toFixed(1)}`;
  }

  const dx = new Array(n - 1);
  const slope = new Array(n - 1);
  for (let i = 0; i < n - 1; i++) {
    dx[i] = pts[i + 1][0] - pts[i][0];
    slope[i] = (pts[i + 1][1] - pts[i][1]) / dx[i];
  }

  const m = new Array(n);
  m[0] = slope[0];
  m[n - 1] = slope[n - 2];
  for (let i = 1; i < n - 1; i++) {
    if (slope[i - 1] * slope[i] <= 0) {
      m[i] = 0;
    } else {
      const w1 = 2 * dx[i] + dx[i - 1];
      const w2 = dx[i] + 2 * dx[i - 1];
      m[i] = (w1 + w2) / (w1 / slope[i - 1] + w2 / slope[i]);
    }
  }

  const clampY = (v) => Math.min(Math.max(v, yMin), yMax);
  let d = `M${pts[0][0].toFixed(1)} ${pts[0][1].toFixed(1)}`;
  for (let i = 0; i < n - 1; i++) {
    const p1 = pts[i];
    const p2 = pts[i + 1];
    const h = dx[i] / 3;
    const c1x = p1[0] + h;
    const c1y = clampY(p1[1] + m[i] * h);
    const c2x = p2[0] - h;
    const c2y = clampY(p2[1] - m[i + 1] * h);
    d += ` C${c1x.toFixed(1)} ${c1y.toFixed(1)} ${c2x.toFixed(1)} ${c2y.toFixed(1)} ${p2[0].toFixed(1)} ${p2[1].toFixed(1)}`;
  }
  return d;
}

function gradientDefs(svg, id, color) {
  const defs = el('defs', {});
  const grad = el('linearGradient', { id, x1: 0, y1: 0, x2: 0, y2: 1 });
  grad.appendChild(el('stop', { offset: '0%', 'stop-color': color, 'stop-opacity': .26 }));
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
  const h = opts.height || Math.max(190, Math.min(360, container.clientHeight || 260));
  const padL = 52, padR = 16, padT = 16, padB = 28;
  const svg = el('svg', { viewBox: `0 0 ${w} ${h}`, width: '100%', height: h });
  container.style.position = 'relative';
  container.appendChild(svg);

  if (!points || !points.length) {
    const t = el('text', { x: w / 2, y: h / 2, 'text-anchor': 'middle', class: 'axis' });
    t.textContent = '暂无数据';
    svg.appendChild(t);
    return;
  }

  // 保证按时间戳升序绘制
  const sorted = [...points].sort((a, b) => (a.t || 0) - (b.t || 0));
  const t0 = sorted[0].t, t1 = sorted[sorted.length - 1].t || t0 + 1;
  const okLats = sorted.filter((p) => p.s !== 0).map((p) => Math.max(p.l, 0));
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
  while (i < sorted.length) {
    if (sorted[i].s === 0) {
      let j = i;
      while (j < sorted.length && sorted[j].s === 0) j++;
      const x1 = X(sorted[Math.max(i - 1, 0)].t);
      const x2 = X(sorted[Math.min(j, sorted.length - 1)].t);
      svg.appendChild(el('rect', {
        x: x1, y: padT, width: Math.max(x2 - x1, 2), height: h - padT - padB,
        class: 'chart-fail-band',
      }));
      i = j;
    } else i++;
  }

  const xy = sorted.map((p) => [X(p.t), Y(p.l)]);
  const id = `vg-line-${++uid}`;
  gradientDefs(svg, id, LINE);
  const lineD = smoothPath(xy, padT, h - padB);

  const areaEl = el('path', {
    d: `${lineD} L ${xy[xy.length - 1][0].toFixed(1)} ${h - padB} L ${xy[0][0].toFixed(1)} ${h - padB} Z`,
    fill: `url(#${id})`,
    class: 'chart-area-anim',
  });
  svg.appendChild(areaEl);

  const lineEl = el('path', {
    d: lineD, fill: 'none', stroke: LINE, 'stroke-width': 2, 'stroke-linecap': 'round',
    class: 'chart-line-anim',
  });
  svg.appendChild(lineEl);

  // 动态描边入场动画：计算真实路径长度，首次或切换时间范围时平滑画线
  if (opts.animate !== false && typeof lineEl.getTotalLength === 'function') {
    try {
      const len = lineEl.getTotalLength();
      if (len > 0 && Number.isFinite(len)) {
        lineEl.style.setProperty('--chart-len', `${Math.ceil(len)}`);
        lineEl.classList.add('is-drawing');
      }
    } catch { /* ignore */ }
  }

  // 最新样本点呼吸灯信标
  const lastPt = sorted[sorted.length - 1];
  const lastX = X(lastPt.t);
  const lastY = Y(lastPt.l);
  const lastColor = lastPt.s === 0 ? COLOR.down : lastPt.s === 2 ? COLOR.degraded : LINE;
  svg.appendChild(el('circle', {
    cx: lastX, cy: lastY, r: 4, fill: lastColor, class: 'chart-live-ring',
  }));
  svg.appendChild(el('circle', {
    cx: lastX, cy: lastY, r: 3.5, fill: lastColor, class: 'chart-dot-ring', 'stroke-width': 1.8,
  }));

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
    sorted.forEach((p, idx) => {
      const dx = Math.abs(X(p.t) - px);
      if (dx < bd) { bd = dx; best = idx; }
    });
    const p = sorted[best];
    guide.setAttribute('x1', X(p.t)); guide.setAttribute('x2', X(p.t));
    guide.setAttribute('visibility', 'visible');
    dot.setAttribute('cx', X(p.t)); dot.setAttribute('cy', Y(p.l));
    dot.style.fill = p.s === 0 ? COLOR.down : p.s === 2 ? COLOR.degraded : LINE;
    dot.setAttribute('visibility', 'visible');
    tip.style.display = 'block';
    tip.innerHTML = `${fmtFull(p.t)}<br>${p.s === 0
      ? '<b class="tip-fail">失败</b>'
      : '<b>' + fmtLat(p.l) + '</b>'}${p.msg ? '<br>' + esc(p.msg).slice(0, 70) : ''}`;
    const tipW = tip.offsetWidth || 200;
    const tipH = tip.offsetHeight || 54;
    const anchorX = (X(p.t) / w) * rect.width;
    const anchorY = (Y(p.l) / h) * rect.height;
    const tx = anchorX + 14 + tipW > rect.width
      ? Math.max(anchorX - tipW - 14, 0)
      : Math.max(anchorX + 14, 0);
    const ty = Math.min(Math.max(anchorY - 18, 0), Math.max(rect.height - tipH - 4, 0));
    tip.style.left = tx + 'px';
    tip.style.top = ty + 'px';
  });
  svg.addEventListener('mouseleave', () => {
    guide.setAttribute('visibility', 'hidden');
    dot.setAttribute('visibility', 'hidden');
    tip.style.display = 'none';
  });
}

export function beatStrip(container, beats, opts = {}) {
  container.innerHTML = '';
  container.style.position = 'relative';
  const limit = opts.limit || 100;
  const list = (beats || []).slice(-limit);
  const wrap = document.createElement('div');
  wrap.className = 'beat-strip';

  const tip = document.createElement('div');
  tip.className = 'chart-tip beat-tip';
  tip.style.display = 'none';

  const total = list.length;
  list.forEach((raw, idx) => {
    const b = { t: raw.t ?? raw.time, s: raw.s ?? raw.status, l: raw.l ?? raw.latency, msg: raw.msg };
    const d = document.createElement('div');
    const isLatest = idx === total - 1;
    d.className = `beat ${HB_CLASS[b.s] || 'pending'}${isLatest ? ' is-latest' : ''}`;
    d.style.setProperty('--beat-delay', `${Math.min(idx * 5, 360)}ms`);
    d.addEventListener('mouseenter', () => {
      const box = container.getBoundingClientRect();
      const br = d.getBoundingClientRect();
      const statusTxt = b.s === 0 ? '<b class="tip-fail">失败</b>' : b.s === 2 ? '<b>降级 · ' + fmtLat(b.l) + '</b>' : '<b>正常 · ' + fmtLat(b.l) + '</b>';
      tip.innerHTML = `${fmtFull(b.t)}<br>${statusTxt}${b.msg ? '<br>' + esc(b.msg).slice(0, 60) : ''}`;
      tip.style.display = 'block';
      const left = Math.min(Math.max(br.left - box.left - 24, 0), Math.max(box.width - 190, 0));
      tip.style.left = `${left}px`;
      tip.style.top = '-52px';
    });
    d.addEventListener('mouseleave', () => {
      tip.style.display = 'none';
    });
    wrap.appendChild(d);
  });

  container.appendChild(wrap);
  container.appendChild(tip);
}
