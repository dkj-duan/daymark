import { useEffect, useRef, useState } from "react";

/* ══ Particles ════════════════════════════════════════════
   Adapted from the "Particles" component on Bencho (bencho.dev),
   MIT licensed — bencho.dev/licence. Converted to JSX for this
   project and given two local adaptations, both marked ↓ 本地适配.

   A shape made of dots. Move over it and the dots are pushed
   away from the pointer and spring home behind it; press and a
   shockwave throws them out, and they gather again into the
   NEXT shape — circle, square, flower, round again.

   ── ONE SET OF DOTS, MANY SHAPES ────────────────────────
   The dots never change, only where home is. Every shape is
   sampled to the same number of points, and a change of shape
   pairs each dot with a new home by angle round the middle, so
   the swarm sweeps round into the new outline rather than
   crossing itself.

   ── STRETCHED BY SPEED ──────────────────────────────────
   A dot at rest is round; a moving one is drawn a little long
   along the way it is going, which is what makes a burst read
   as a splash rather than a scatter of points. */

/* ── inlined from lab/spring ──────────────────────── */
/* ── one spring, for everything that settles ───────────────
   The maths was already on this bench twice, copied by hand:
   Humidity's wheel and Brightness's column both accumulate
   velocity toward a target, damp it, and snap when both the
   delta and the velocity fall under 0.02. Two copies is a
   coincidence; five would be a policy, so it comes out here
   before the elastic blocks are written against it.

   The two shipped copies are deliberately NOT refactored onto
   this. They work, they are tuned, and rewriting the innards
   of two live components to prove a point about duplication
   is how a good afternoon becomes a bad one. This is the one
   new code uses.

   Frames, not milliseconds. `dt` is expressed in sixtieths of
   a second and the damping is RAISED to it rather than
   multiplied by it, so a dropped frame decays the same amount
   of energy as the two frames it replaced. Multiplying is the
   version that makes a spring behave differently on a busy
   page, which is the hardest kind of bug to see.

   The loop parks itself the moment the value has settled.
   CLAUDE.md is not complimentary about the one permanent
   requestAnimationFrame already on this bench and there is no
   case for five more. */

/* Read once, the way the wheel and the pill nav do. A
   preference, not a live input. */
const stillness = () =>
  typeof window !== "undefined" &&
  !!window.matchMedia?.("(prefers-reduced-motion: reduce)").matches;

const W = 480;
const H = 400;
const CX = W / 2;
const CY = H / 2;
/* how many dots every shape is sampled to */
const N = 720;

export const SHAPES = ["Circle", "Square", "Flower", "Photo", "Play"];

const clamp = (v, a, b) => Math.min(b, Math.max(a, v));

/* 圆角矩形描边：dir=1 顺时针（实体），dir=-1 逆时针（nonzero 规则下
   作镂空）。手写曲线而非 roundRect——逆时针版本 roundRect 画不出来。 */
function rr(p, x, y, w, h, r, dir = 1) {
  if (dir === 1) {
    p.moveTo(x + r, y);
    p.lineTo(x + w - r, y);
    p.quadraticCurveTo(x + w, y, x + w, y + r);
    p.lineTo(x + w, y + h - r);
    p.quadraticCurveTo(x + w, y + h, x + w - r, y + h);
    p.lineTo(x + r, y + h);
    p.quadraticCurveTo(x, y + h, x, y + h - r);
    p.lineTo(x, y + r);
    p.quadraticCurveTo(x, y, x + r, y);
  } else {
    p.moveTo(x + r, y);
    p.lineTo(x, y + r);
    p.lineTo(x, y + h - r);
    p.quadraticCurveTo(x, y + h, x + r, y + h);
    p.lineTo(x + w - r, y + h);
    p.quadraticCurveTo(x + w, y + h, x + w, y + h - r);
    p.lineTo(x + w, y + r);
    p.quadraticCurveTo(x + w, y, x + w - r, y);
    p.lineTo(x + r, y);
    p.quadraticCurveTo(x, y, x, y + r);
  }
}

function outline(s) {
  const p = new Path2D();
  if (s === "Circle") p.arc(CX, CY, 150, 0, Math.PI * 2);
  else if (s === "Square") {
    /* ↓ 本地适配：roundRect 在旧 WebView 里缺失时退回直角矩形，
       开屏不能因为一个圆角白屏 */
    if (typeof p.roundRect === "function") {
      p.roundRect(CX - 140, CY - 140, 280, 280, 36);
    } else {
      p.rect(CX - 140, CY - 140, 280, 280);
    }
  } else if (s === "Photo") {
    /* ↓ 本地适配（图片处理）：相框 + 山与太阳——「图片」图标的点阵版。
       外框顺时针为实体，内框逆时针按 nonzero 规则镂空成相框边；
       山与太阳画回顺时针，透过镂空长出来。 */
    rr(p, CX - 150, CY - 115, 300, 230, 30);
    rr(p, CX - 118, CY - 83, 236, 166, 20, -1);
    p.moveTo(CX - 98, CY + 77);
    p.lineTo(CX - 28, CY - 12);
    p.lineTo(CX + 40, CY + 77);
    p.closePath();
    p.moveTo(CX + 8, CY + 77);
    p.lineTo(CX + 56, CY + 22);
    p.lineTo(CX + 104, CY + 77);
    p.closePath();
    p.moveTo(CX + 82, CY - 38);
    p.arc(CX + 58, CY - 38, 24, 0, Math.PI * 2);
  } else if (s === "Play") {
    /* ↓ 本地适配（视频处理）：圆环 + 右向三角——播放按钮的点阵版。 */
    p.moveTo(CX + 132, CY);
    p.arc(CX, CY, 132, 0, Math.PI * 2);
    p.moveTo(CX + 102, CY);
    p.arc(CX, CY, 102, 0, Math.PI * 2, true);
    p.moveTo(CX - 28, CY - 62);
    p.lineTo(CX - 28, CY + 62);
    p.lineTo(CX + 86, CY);
    p.closePath();
  } else {
    /* five round petals round a smaller middle — circles drawn
       the same way round, so the fill is their union. Petals
       just touching their neighbours, so the notches between
       them read at the dots' own grain */
    for (let i = 0; i < 5; i++) {
      const a = -Math.PI / 2 + (i * Math.PI * 2) / 5;
      const x = CX + Math.cos(a) * 104;
      const y = CY + 8 + Math.sin(a) * 104;
      p.moveTo(x + 60, y);
      p.arc(x, y, 60, 0, Math.PI * 2);
    }
    p.moveTo(CX + 58, CY + 8);
    p.arc(CX, CY + 8, 58, 0, Math.PI * 2);
  }
  return p;
}

/* ── N points, spread evenly over the inside of a shape ──
   A hex grid spaced so the shape holds about N of them — its
   area over N, which is the spacing that fills it evenly — then
   trimmed or topped up to exactly N. It was a fixed fine grid
   thinned by a stride, and the stride beat against the grid:
   the circle came out in zigzag bands. */
function homes(s) {
  /* 文字形状走像素取样（Path2D 装不下字形） */
  if (s === "Text") return textHomes();
  const c = document.createElement("canvas");
  c.width = W;
  c.height = H;
  const g = c.getContext("2d");
  const path = outline(s);
  let area = 0;
  for (let y = 1; y < H; y += 2) for (let x = 1; x < W; x += 2) if (g.isPointInPath(path, x, y)) area += 4;
  const sp = Math.sqrt((area / N) * (2 / Math.sqrt(3)));
  const rowH = (sp * Math.sqrt(3)) / 2;
  const pts = [];
  for (let y = rowH / 2, row = 0; y < H; y += rowH, row++) {
    for (let x = sp / 2 + (row % 2) * (sp / 2); x < W; x += sp) {
      if (g.isPointInPath(path, x, y)) pts.push([x, y]);
    }
  }
  /* within a few of N either way; drop evenly or repeat evenly */
  const out = [];
  for (let i = 0; i < N; i++) out.push(pts[Math.floor((i * pts.length) / N)]);
  return out;
}

const angle = (x, y) => Math.atan2(y - CY, x - CX);

/* 形状 prop 的合法值：轮换用的三个 + 本地领域形状（文字/照片/播放） */
const KNOWN_SHAPES = [...SHAPES, "Text", "Photo", "Play"];

/* ── ↓ 本地适配：文字形状「日迹」 ──
   楷体字形画在离屏画布上，按 alpha 取样成点阵 home。
   两遍扫描：先数字形像素总数定六边形网格步长（点数≈N），
   再按奇偶错行的六边网格取样——与形状路径同一种排布语言。
   楷体是 Windows 中文环境的「KaiTi / 楷体」（STKaiti / Kaiti SC 兜底
   macOS），缺字体时回落到衬线，开屏照常出字。 */
function textHomes() {
  const c = document.createElement("canvas");
  c.width = W;
  c.height = H;
  const g = c.getContext("2d");
  g.fillStyle = "#000";
  g.textAlign = "center";     /* fillText 的 x 是字形中心（默认左缘会把整行推出画布） */
  g.textBaseline = "middle";
  g.font = '400 215px "KaiTi", "楷体", "STKaiti", "Kaiti SC", serif';
  /* 两字分开落笔，字距与字标的 .26em 印刷感一致 */
  g.fillText("日", CX - 118, CY - 14);
  g.fillText("迹", CX + 118, CY - 14);
  const img = g.getImageData(0, 0, W, H).data;
  let filled = 0;
  for (let i = 3; i < img.length; i += 4) if (img[i] > 128) filled++;
  if (!filled) return [];
  /* 点数 ≈ filled / (sp²·√3/2) = N → sp 由字形面积反推 */
  const sp = Math.sqrt((filled * 2) / (N * Math.sqrt(3)));
  const rowH = (sp * Math.sqrt(3)) / 2;
  const pts = [];
  for (let y = rowH / 2, row = 0; y < H; y += rowH, row++) {
    for (let x = sp / 2 + (row % 2) * (sp / 2); x < W; x += sp) {
      const i = ((y | 0) * W + (x | 0)) * 4 + 3;
      if (img[i] > 128) pts.push([x, y]);
    }
  }
  const out = [];
  for (let i = 0; i < N; i++) out.push(pts[Math.floor((i * pts.length) / N)]);
  return out;
}

export function Particles({
  /* the shape it opens as */
  shape = "Circle",
  /* how far the pointer's push reaches, px */
  reach = 80,
  /* how hard it pushes, 0..100 */
  force = 60,
  /* the size of a dot */
  grain = "Fine",
  /* ↓ 本地适配（处理等待）：自动轮换形状——圆→方→花循环，
     每 1250ms 一次；减少动效偏好下不轮换。等待类浮层用它
     替代转圈 spinner，形状本身在"活着"。 */
  cycle = false,
  /* ↓ 本地适配（开屏组合淡入）：每颗粒子有自己的出场时刻——
     随机延迟 0~maxStagger 后在原地淡出显现，并从一处 ~26px 的
     微小偏移滑向归位；整幅字是"一颗颗组出来"的，不是整体淡入。
     maxStagger 拉得越长，组合的过程感越强。 */
  staggerIn = false,
  maxStagger = 1500,
  /* ↓ 本地适配（等待浮层）：自主动画——每颗粒子绕自己的归位做
     独立相位的微轨道运动，整个形状持续轻微流动，不需要鼠标；
     指针推开依然生效（推力叠加在流动目标之上）。
     reduced-motion 偏好下静止。 */
  idle = false,
} = {}) {
  const still = stillness();
  const cv = useRef(null);
  const dots = useRef([]);
  const at = useRef("Circle");
  const hand = useRef(null);
  const raf = useRef(0);
  const knobs = useRef({ reach, force, grain });
  knobs.current = { reach, force, grain };

  /* ── give every dot a home in a shape ────────────────── */
  const become = (s) => {
    at.current = s;
    const next = homes(s);
    const ds = dots.current;
    if (!ds.length) {
      if (staggerIn && !still) {
        /* 组合淡入：先隐身在自己 home 附近的一个小偏移处，
           出场时刻到了才淡出显现并滑向归位；整幅字逐点组出来 */
        dots.current = next.map(([x, y]) => {
          const a1 = Math.random() * Math.PI * 2;
          const m = 14 + Math.random() * 26;
          return {
            hx: x, hy: y,
            x: x + Math.cos(a1) * m,
            y: y + Math.sin(a1) * m,
            vx: 0, vy: 0,
            a: 0,                                   // 透明度 0..1
            t0: Math.random() * maxStagger,          // 出场时刻
            dur: 520 + Math.random() * 480,          // 淡入+滑入时长
            ox: Math.cos(a1) * m, oy: Math.sin(a1) * m,
          };
        });
      } else {
        dots.current = next.map(([x, y]) => ({ hx: x, hy: y, x, y, vx: 0, vy: 0, a: 1 }));
      }
    } else {
      /* pair by angle round the middle, so the swarm sweeps */
      const a = ds.map((d, i) => [angle(d.x, d.y), i]).sort((p, q) => p[0] - q[0]);
      const b = next.map((h, i) => [angle(h[0], h[1]), i]).sort((p, q) => p[0] - q[0]);
      a.forEach(([, di], k) => {
        const h = next[b[k][1]];
        ds[di].hx = h[0];
        ds[di].hy = h[1];
        if (still) { ds[di].x = h[0]; ds[di].y = h[1]; }
      });
    }
    /* idle 微轨道元数据补齐（注意用 dots.current：种子路径会整体
       重建数组，捕获的 ds 可能是旧的空数组） */
    for (const d of dots.current) {
      if (d.fw === undefined) {
        d.ph = Math.random() * Math.PI * 2;
        d.fw = 0.5 + Math.random() * 0.5;
        d.amp = 3.5 + Math.random() * 4.5;
      }
      if (d.a === undefined) d.a = 1;
    }
  };

  const draw = () => {
    const c = cv.current;
    if (!c) return;
    const x = c.getContext("2d");
    const k = c.width / W;
    x.setTransform(k, 0, 0, k, 0, 0);
    x.clearRect(0, 0, W, H);
    x.fillStyle = getComputedStyle(c).color;
    const r = knobs.current.grain === "Coarse" ? 2.7 : 1.9;
    for (const d of dots.current) {
      if (d.a <= 0.01) continue;              // 还没到出场时刻
      const sp = Math.hypot(d.vx, d.vy);
      x.globalAlpha = d.a;
      x.beginPath();
      if (sp < 0.3) {
        x.moveTo(d.x + r, d.y);
        x.arc(d.x, d.y, r, 0, Math.PI * 2);
      } else {
        /* long along its path, a little thin across it */
        const s = Math.min(2.6, 1 + sp * 0.12);
        const rot = Math.atan2(d.vy, d.vx);
        x.moveTo(d.x + Math.cos(rot) * r * s, d.y + Math.sin(rot) * r * s);
        x.ellipse(d.x, d.y, r * s, r / Math.sqrt(s), rot, 0, Math.PI * 2);
      }
      x.fill();
    }
    x.globalAlpha = 1;
  };

  const run = () => {
    if (raf.current) return;
    let prev = 0;
    let start = 0;    // 组合淡入的时钟零点（本轮循环起点）
    const tick = (t) => {
      const dt = prev ? clamp((t - prev) / 16.67, 0, 2.5) : 1;
      prev = t;
      if (!start) start = t;
      const elapsed = t - start;
      const h = hand.current;
      const R = clamp(knobs.current.reach, 30, 160);
      const S = (clamp(knobs.current.force, 0, 100) / 100) * 11;
      /* idle 微轨道：弹簧的目标不是固定 home，而是绕 home 缓慢游移的
         一个点——整个形状持续轻微"呼吸"，不需要任何输入 */
      const live = idle && !still;
      const tw = t * 0.001;
      let busy = !!h || live;
      for (const d of dots.current) {
        let tx = d.hx;
        let ty = d.hy;
        if (live) {
          tx += Math.cos(tw * d.fw * Math.PI * 2 + d.ph) * d.amp;
          ty += Math.sin(tw * d.fw * Math.PI * 2 + d.ph * 1.7) * d.amp;
        }
        /* 组合淡入：未出场的点隐身等时刻；出场中从偏移滑向归位并
           渐显（easeOutCubic），到位后交还弹簧（指针可推开） */
        if (d.a < 1) {
          const e = clamp((elapsed - d.t0) / d.dur, 0, 1);
          const ease = 1 - Math.pow(1 - e, 3);
          d.a = ease;
          d.x = tx + d.ox * (1 - ease);
          d.y = ty + d.oy * (1 - ease);
          busy = true;
          continue;
        }
        if (h) {
          const dx = d.x - h.x;
          const dy = d.y - h.y;
          const dd = Math.hypot(dx, dy);
          if (dd < R && dd > 0.01) {
            const f = Math.pow(1 - dd / R, 2) * S;
            d.vx += (dx / dd) * f * dt;
            d.vy += (dy / dd) * f * dt;
          }
        }
        d.vx = (d.vx + (tx - d.x) * 0.05 * dt) * Math.pow(0.84, dt);
        d.vy = (d.vy + (ty - d.y) * 0.05 * dt) * Math.pow(0.84, dt);
        d.x += d.vx * dt;
        d.y += d.vy * dt;
        if (!live && Math.abs(tx - d.x) < 0.05 && Math.abs(ty - d.y) < 0.05 && Math.abs(d.vx) < 0.02 && Math.abs(d.vy) < 0.02) {
          d.x = tx; d.y = ty; d.vx = 0; d.vy = 0;
        } else busy = true;
      }
      draw();
      raf.current = busy ? requestAnimationFrame(tick) : 0;
      if (!raf.current) start = 0;   // 停摆即清零，下次 run 重计时
    };
    raf.current = requestAnimationFrame(tick);
  };

  /* set up once, then follow the Shape knob */
  useEffect(() => {
    const c = cv.current;
    if (!c) return;
    const dpr = Math.min(2, window.devicePixelRatio || 1);
    c.width = Math.round(W * dpr);
    c.height = Math.round(H * dpr);
  }, []);
  /* cycle 模式：周期性换到下一个形状（跟随 pointerDown 的手动变形，
     两者都只是改"home"，互不冲突）；静止偏好下形状保持不变 */
  const [autoShape, setAutoShape] = useState(null);
  useEffect(() => {
    if (!cycle || still) return undefined;
    const t = window.setInterval(() => {
      setAutoShape((s) => SHAPES[(SHAPES.indexOf(s ?? at.current) + 1) % SHAPES.length]);
    }, 1250);
    return () => window.clearInterval(t);
  }, [cycle, still]);
  useEffect(() => {
    const s = autoShape ?? (KNOWN_SHAPES.includes(shape) ? shape : "Circle");
    become(s);
    draw();
    run();
  }, [autoShape, shape]);
  useEffect(() => { draw(); }, [grain]);
  useEffect(() => () => { cancelAnimationFrame(raf.current); raf.current = 0; }, []);
  useEffect(() => {
    const mo = new MutationObserver(() => draw());
    mo.observe(document.documentElement, { attributes: true, attributeFilter: ["data-theme"] });
    return () => mo.disconnect();
  }, []);

  const where = (e) => {
    const r = e.currentTarget.getBoundingClientRect();
    const k = r.width / W;
    return { x: (e.clientX - r.left) / k, y: (e.clientY - r.top) / k };
  };

  return (
    <div className="ptc">
      <canvas
        ref={cv}
        className="ptc-canvas"
        style={{ width: W, height: H }}
        role="img"
        aria-label="A shape made of dots. Move over it; press to change the shape."
        onPointerMove={(e) => {
          if (still) return;
          hand.current = where(e);
          run();
        }}
        onPointerLeave={() => { hand.current = null; run(); }}
        onPointerDown={(e) => {
          /* the shockwave, then the next shape */
          const p = where(e);
          if (!still) {
            const S = 0.4 + (clamp(knobs.current.force, 0, 100) / 100) * 1.2;
            for (const d of dots.current) {
              const dx = d.x - p.x;
              const dy = d.y - p.y;
              const dd = Math.hypot(dx, dy);
              if (dd > 200 || dd < 0.01) continue;
              const f = (1 - dd / 200) * 30 * S;
              d.vx += (dx / dd) * f;
              d.vy += (dy / dd) * f;
            }
          }
          become(SHAPES[(SHAPES.indexOf(at.current) + 1) % SHAPES.length]);
          draw();
          run();
        }}
      />
    </div>
  );
}

export default Particles;
