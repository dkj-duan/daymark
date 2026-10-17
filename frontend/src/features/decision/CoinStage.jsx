/** 硬币舞台：SVG 浮雕币面（外圈齿边 + 凸起边环 + 珠点圈 + 上弧小字 + 中央大字刻字）+ 3D 厚度。
 *  动画由 roll.js 的 coinPose 逐帧驱动：蓄力下压 → 抛物线抛起 + 空中匀速翻 →
 *  落地小弹一次 → 面内衰减晃两下定住；影子收缩与高度同一个 h 派生，天然同步。
 *  结果不在这里显示——交给 DecisionResult 弹窗（物件下方的一切都可能被硬币压住）。
 *  悬停时整枚硬币跟随鼠标视差轻倾（金属物件的「有重量」感）。 */
import React, { useCallback, useEffect, useId, useMemo, useRef, useState } from 'react';
import { COIN_BACK, DUR, coinNextRotation, coinPose, flipCoin, prefersReducedMotion } from './roll.js';
import { arcPath, polar, ring } from './svgBits.js';
import useMotion from './useMotion.js';

const R = 112;             // 半径，与 decision.css 的 --coin-r 同值
const RIM_SEGS = 28;
const LIGHT_AT = -135;     // 高光方位（左上），齿边按角度算明暗

const RIM = ring(RIM_SEGS, (a) => {
  const d = Math.cos(((a - LIGHT_AT) * Math.PI) / 180);
  return {
    a,
    w: ((2 * Math.PI * R) / RIM_SEGS + 1.4).toFixed(2),
    bright: (0.34 + 0.72 * Math.max(0, d)).toFixed(3),
  };
});

const METAL = {
  front: {
    face: ['#fff4d6', '#f3ca6e', '#dda336', '#b4781c', '#7f4f0a'],
    edge: ['#d79f34', '#5f3a04'],
    ink: '#5f3a04',
    hi: 'rgba(255,246,214,.8)',
    bead: 'rgba(120,74,6,.5)',
    reed: 'rgba(92,56,4,.5)',
  },
  back: {
    face: ['#ffffff', '#e8eef7', '#c3cfdf', '#93a3b9', '#5e6f8a'],
    edge: ['#a9b8cc', '#41506a'],
    ink: '#2f4258',
    hi: 'rgba(255,255,255,.9)',
    bead: 'rgba(70,90,116,.42)',
    reed: 'rgba(60,78,102,.45)',
  },
};

/** 一枚币面（viewBox 200×200，圆心 100,100）。
 *  刻字一律「浅色在下、深色在上」= 凹进去的浮雕（反过来就成了凸字）。 */
function CoinFace({ kind, tag, label }) {
  const uid = useId().replace(/[^a-zA-Z0-9]/g, '');
  const m = METAL[kind];
  const size = label.length <= 2 ? 42 : label.length <= 4 ? 32 : label.length <= 6 ? 25 : 20;
  const baseY = 104 + size * 0.35;
  return (
    <svg viewBox="0 0 200 200" className="dc-coin-svg" aria-hidden="true">
      <defs>
        <linearGradient id={`f${uid}`} x1="16%" y1="8%" x2="84%" y2="94%">
          <stop offset="0%" stopColor={m.face[0]} />
          <stop offset="28%" stopColor={m.face[1]} />
          <stop offset="56%" stopColor={m.face[2]} />
          <stop offset="82%" stopColor={m.face[3]} />
          <stop offset="100%" stopColor={m.face[4]} />
        </linearGradient>
        <linearGradient id={`e${uid}`} x1="10%" y1="6%" x2="90%" y2="96%">
          <stop offset="0%" stopColor={m.edge[0]} />
          <stop offset="100%" stopColor={m.edge[1]} />
        </linearGradient>
        <radialGradient id={`s${uid}`} cx="31%" cy="23%" r="54%">
          <stop offset="0%" stopColor="rgba(255,255,255,.55)" />
          <stop offset="55%" stopColor="rgba(255,255,255,.1)" />
          <stop offset="100%" stopColor="rgba(255,255,255,0)" />
        </radialGradient>
        <path id={`a${uid}`} d={arcPath(100, 100, 60, -76, 76)} />
      </defs>

      {/* 外圈：深色金属底 + 64 道齿边 */}
      <circle cx="100" cy="100" r="99" fill={`url(#e${uid})`} />
      <g stroke={m.reed} strokeWidth="1.7">
        {ring(64, (a) => {
          const [x0, y0] = polar(100, 100, 92.5, a);
          const [x1, y1] = polar(100, 100, 99, a);
          return <line key={a} x1={x0.toFixed(2)} y1={y0.toFixed(2)} x2={x1.toFixed(2)} y2={y1.toFixed(2)} />;
        })}
      </g>
      {/* 币面 + 斜切边环：一道亮线一道暗线才读得出「凸起」，只有一条就是贴纸 */}
      <circle cx="100" cy="100" r="92.5" fill={`url(#f${uid})`} />
      <circle cx="100" cy="100" r="92.5" fill="none" stroke="rgba(255,255,255,.45)" strokeWidth="1.3" />
      <circle cx="100" cy="100" r="85" fill="none" stroke={m.reed} strokeWidth="1" />
      <g fill={m.bead}>
        {ring(30, (a) => {
          const [x, y] = polar(100, 100, 78, a);
          return <circle key={a} cx={x.toFixed(2)} cy={y.toFixed(2)} r="2.2" />;
        })}
      </g>
      <circle cx="100" cy="100" r="70" fill="none" stroke={m.reed} strokeWidth="1" />

      <g fontSize="12" letterSpacing="5.5" textAnchor="middle" fontWeight="700">
        <text fill={m.hi} y="1.4"><textPath href={`#a${uid}`} startOffset="50%">{tag}</textPath></text>
        <text fill={m.ink}><textPath href={`#a${uid}`} startOffset="50%">{tag}</textPath></text>
      </g>
      <text fontWeight="800" letterSpacing="1" fill={m.hi} x="100" y={baseY + 1.6} fontSize={size} textAnchor="middle">{label}</text>
      <text fontWeight="800" letterSpacing="1" fill={m.ink} x="100" y={baseY} fontSize={size} textAnchor="middle">{label}</text>
      <g>
        <circle cx="76" cy="150" r="2" fill={m.bead} />
        <text x="100" y="154" fontSize="11" textAnchor="middle" fill={m.ink}>✦</text>
        <circle cx="124" cy="150" r="2" fill={m.bead} />
      </g>
      <circle cx="100" cy="100" r="92.5" fill={`url(#s${uid})`} />
    </svg>
  );
}

export default function CoinStage({ faces, onResult, play }) {
  const [tossing, setTossing] = useState(false);
  const rotRef = useRef(0);
  const jumpRef = useRef(null);
  const coinRef = useRef(null);
  const shadowRef = useRef(null);
  const tiltRef = useRef(null);
  const reduced = useMemo(prefersReducedMotion, []);
  const motion = useMotion();

  const paint = useCallback((u, from, to) => {
    const p = coinPose(u, from, to);
    if (jumpRef.current) jumpRef.current.style.transform = `translateY(${p.y.toFixed(2)}px) scale(${p.squash.toFixed(3)})`;
    if (coinRef.current) coinRef.current.style.transform = `rotateZ(${p.rock.toFixed(2)}deg) rotateX(${p.spin.toFixed(2)}deg)`;
    if (shadowRef.current) {
      shadowRef.current.style.transform = `scale(${(1 - 0.4 * p.h).toFixed(3)}, ${(1 - 0.3 * p.h).toFixed(3)})`;
      shadowRef.current.style.opacity = (1 - 0.62 * p.h).toFixed(3);
    }
  }, []);

  const toss = useCallback(() => {
    if (motion.running.current) return;
    const got = flipCoin();
    const from = rotRef.current;
    const to = coinNextRotation(from, got, { turns: 5 });
    rotRef.current = to;
    setTossing(true);
    play('coin');
    motion.start({
      duration: DUR.coin,
      instant: reduced,
      frame: (u) => paint(u, from, to),
      done: () => {
        setTossing(false);
        play('land');
        onResult({ kind: 'coin', face: got, label: faces[got] });
      },
    });
  }, [motion, reduced, play, onResult, faces, paint]);


  // 视差倾角直接写 CSS 变量：每帧 setState 会让整枚硬币跟着重渲染
  const onMove = (e) => {
    const el = tiltRef.current;
    if (!el || reduced || motion.running.current) return;
    const b = el.getBoundingClientRect();
    el.style.setProperty('--tilt-x', `${(-((e.clientY - b.top) / b.height - 0.5) * 14).toFixed(2)}deg`);
    el.style.setProperty('--tilt-y', `${(((e.clientX - b.left) / b.width - 0.5) * 16).toFixed(2)}deg`);
  };
  const onLeave = () => {
    const el = tiltRef.current;
    if (el) { el.style.setProperty('--tilt-x', '0deg'); el.style.setProperty('--tilt-y', '0deg'); }
  };

  useEffect(() => { paint(0, 0, 0); }, [paint]);

  return (
    <div className="dc-coin-stage">
      <div
        className={`dc-coin-hit${tossing ? ' is-busy' : ''}`}
        role="button" tabIndex={0} aria-label="抛硬币"
        onClick={toss}
        onKeyDown={(e) => {
          if (e.key === ' ' || e.key === 'Enter') { e.preventDefault(); toss(); }
        }}
        onMouseMove={onMove} onMouseLeave={onLeave}
      >
        <div className="dc-coin-rest">
          <i className="dc-coin-shadow" ref={shadowRef} aria-hidden />
          <div className="dc-coin-tilt" ref={tiltRef}>
            <div className="dc-coin-jump" ref={jumpRef}>
              <div className="dc-coin" ref={coinRef}>
                <div className="dc-coin-face dc-coin-front">
                  <CoinFace kind="front" tag="正面" label={faces[0]} />
                </div>
                <div className="dc-coin-face dc-coin-back">
                  <CoinFace kind="back" tag="反面" label={faces[1]} />
                </div>
                <div className="dc-coin-rim" aria-hidden>
                  {RIM.map((s) => (
                    <i key={s.a} style={{
                      width: `${s.w}px`,
                      transform: `translate(-50%, -50%) rotate(${s.a}deg) translateY(-${R}px) rotateX(90deg)`,
                      filter: `brightness(${s.bright})`,
                    }} />
                  ))}
                </div>
              </div>
            </div>
          </div>
        </div>
      </div>
    </div>
  );
}
