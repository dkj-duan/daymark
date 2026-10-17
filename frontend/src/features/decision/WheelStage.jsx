/** 转盘舞台：现代彩色盘面（SVG），**跟随全局深色/浅色**——
 *  盘缘、分隔线、轴心、指针全部吃主题令牌（--card / --border / --text / --primary），
 *  不再有一套写死的深色外壳，也不再是赌场那套黄铜灯泡。
 *
 *  分层的「谁在转」是真物理事件：只有扇区与字在转，指针、轴心、外环是静止机件。
 *  扇区用环带 path（不是 conic-gradient）：每片能各自受光、留白分隔、被选中时单独描边；
 *  文字沿弧线排（textPath），下半圈把轨道反着画，字才不会倒过来。
 *  角度由 wheelAngle 逐帧给（摩擦三次缓出），指针摆角 ∝ 瞬时角速度，
 *  咔哒声按指针压住的格号变化才响——盘慢它也慢。 */
import React, { useCallback, useEffect, useRef, useState } from 'react';
import { DUR, prefersReducedMotion, wheelAngle, wheelColor, wheelIndexOf, wheelSpin } from './roll.js';
import { arcPath, ringWedgePath } from './svgBits.js';
import useMotion from './useMotion.js';

const C = 200;
const R_DISC = 168;
const R_HUB = 40;
const R_TEXT = 108;

export default function WheelStage({ items, onResult, play }) {
  const [winner, setWinner] = useState(null);
  const [spinning, setSpinning] = useState(false);
  const rotRef = useRef(0);
  const discRef = useRef(null);
  const needleRef = useRef(null);
  const reduced = prefersReducedMotion();
  const motion = useMotion();

  const n = items.length;
  const seg = n ? 360 / n : 360;
  const landed = winner !== null && !spinning;

  useEffect(() => {
    if (winner !== null && winner >= n) setWinner(null);
  }, [n, winner]);

  const spin = useCallback(() => {
    if (n < 2 || motion.running.current) return;
    const from = rotRef.current;
    const got = wheelSpin(n, from, { turns: reduced ? 0 : 5 });
    rotRef.current = got.rotation;
    setWinner(null);
    setSpinning(true);
    let lastIdx = wheelIndexOf(((from % 360) + 360) % 360, n);
    let prev = from;
    let prevT = performance.now();
    let wick = 0;
    motion.start({
      duration: DUR.wheel,
      instant: reduced,
      frame: (u) => {
        const a = wheelAngle(u, from, got.rotation);
        const now = performance.now();
        const rate = (a - prev) / Math.max(1, now - prevT);
        prev = a; prevT = now;
        if (discRef.current) discRef.current.style.transform = `rotate(${a.toFixed(3)}deg)`;
        const target = Math.max(0, Math.min(15, rate * 5.2));
        wick += (target - wick) * 0.35;
        if (needleRef.current) needleRef.current.style.transform = `rotate(${wick.toFixed(2)}deg)`;
        const idx = wheelIndexOf(((a % 360) + 360) % 360, n);
        if (idx !== lastIdx) { lastIdx = idx; play('tick'); }
      },
      done: () => {
        if (discRef.current) discRef.current.style.transform = `rotate(${got.rotation}deg)`;
        if (needleRef.current) needleRef.current.style.transform = 'rotate(0deg)';
        setSpinning(false);
        setWinner(got.index);
        play('win');
        onResult({ kind: 'wheel', index: got.index, count: n, label: items[got.index] });
      },
    });
  }, [n, reduced, items, play, onResult, motion]);

  const font = seg >= 30 ? 15 : seg >= 18 ? 13 : seg >= 10 ? 11 : 9.5;

  return (
    <div className="dc-wheel-stage">
      <div className={`dc-wheel-box${spinning ? ' is-busy' : ''}`}
        role="button" tabIndex={0} aria-label="转动转盘"
        onClick={spin}
        onKeyDown={(e) => {
          if (e.key === ' ' || e.key === 'Enter') { e.preventDefault(); spin(); }
        }}>
        <svg viewBox="0 0 400 400" className="dc-wheel-svg" aria-hidden="true">
          <defs>
            {items.map((t, i) => {
              const mid = i * seg + seg / 2;
              const flip = mid > 90 && mid < 270;
              const d = flip
                ? arcPath(C, C, R_TEXT, mid + seg / 2 - 2.5, mid - seg / 2 + 2.5, 0)
                : arcPath(C, C, R_TEXT, mid - seg / 2 + 2.5, mid + seg / 2 - 2.5, 1);
              return <path key={`a${i}`} id={`dc-arc-${i}`} d={d} />;
            })}
          </defs>

          {/* 静止：盘缘（面板色 + 边框色，随主题） */}
          <circle cx={C} cy={C} r={R_DISC + 2} className="dc-wheel-rim" strokeWidth="8" />
          <circle cx={C} cy={C} r={R_DISC + 6.5} className="dc-wheel-edge" strokeWidth="1.4" />

          {/* 只有这一组在转 */}
          <g className="dc-wheel-disc" ref={discRef}>
            {items.map((t, i) => {
              const a0 = i * seg + 1.1;
              const a1 = (i + 1) * seg - 1.1;
              const on = landed && winner === i;
              const d = ringWedgePath(C, C, R_HUB + 4, R_DISC - 1, a0, a1);
              return (
                <g key={`${i}-${t}`}>
                  <path d={d} className="dc-wheel-sector" fill={wheelColor(i)} strokeWidth="2.5" />
                  {on ? <path d={d} className="dc-wheel-win" strokeWidth="3.5" /> : null}
                  <text fontSize={font} fontWeight="800" letterSpacing="1.2" className="dc-wheel-label"
                    opacity={landed && !on ? 0.55 : 1}>
                    <textPath href={`#dc-arc-${i}`} startOffset="50%" textAnchor="middle">{t}</textPath>
                  </text>
                </g>
              );
            })}
          </g>

          {/* 静止机件：指针 + 轴心 */}
          <g className="dc-wheel-needle" ref={needleRef}>
            <path d={`M${C} 62 L${C - 13} 30 L${C + 13} 30 Z`} className="dc-wheel-needle-body" strokeWidth="2.4" />
            <circle cx={C} cy="24" r="12" className="dc-wheel-needle-cap" strokeWidth="1.5" />
            <circle cx={C} cy="24" r="4.5" className="dc-wheel-needle-dot" />
          </g>
          <g className="dc-wheel-hubg">
            <circle cx={C} cy={C} r={R_HUB} className="dc-wheel-hub-bg" strokeWidth="1.5" />
            <text x={C} y={C + 8} textAnchor="middle" fontSize="20" fontWeight="800" className="dc-wheel-hub-text">
              {spinning ? '··' : '转'}
            </text>
          </g>
        </svg>
      </div>
    </div>
  );
}
