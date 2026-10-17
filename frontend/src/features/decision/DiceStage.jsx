/** 骰子舞台：SVG 骰面（象牙圆角面 + 钻进去的点）+ 真立方体 + 常驻 3/4 视角。
 *  正对镜头的立方体只看得见一个面 = 一块白色圆角方块；把相机俯 58°、偏 28°，
 *  顶面读得清、两个侧面露得住——**人读骰子读顶面**，所以落点角按「让该面朝上」算。
 *  每面的明暗按当前朝向逐帧算（光在屏幕坐标系里），不按「面身份」写死。
 *
 *  颗数多了要缩尺寸并限制每行颗数：3/4 视角下的立方体投影比自身宽约 35%，
 *  6 颗按 136px 排一行会互相压住、还会盖住下方的一切（真实反馈的截图就是这种）。
 *  行宽 = 列数 × 边长 + 间距，全部从同一个 half 推出来，改一处不会漏另一处。
 *  动画由 dicePose 逐帧驱动；结果交给 DecisionResult 弹窗。 */
import React, { useCallback, useEffect, useId, useRef, useState } from 'react';
import { DICE_VIEW, DUR, dicePose, prefersReducedMotion, rollDice } from './roll.js';
import { arcPath } from './svgBits.js';
import useMotion from './useMotion.js';

/** 颗数 → 半边长（越小越挤不下，见文件头） */
const HALF_BY_COUNT = { 1: 68, 2: 68, 3: 68, 4: 58, 5: 58, 6: 50 };

/* 六面摆放的旋转部分（1 前 / 6 后 / 2 右 / 5 左 / 3 上 / 4 下，对面之和恒为 7）。
   translateZ 的深度必须等于当前半边长，否则小尺寸的骰子六个面会错开——
   所以摆放是 half 的函数，不是写死的常量表。
   roll.js 的 DICE_REST 由这张表推出「让某面朝上」的转角，改这里必须同步改它。 */
const FACE_ROT = {
  1: '',
  6: 'rotateY(180deg) ',
  2: 'rotateY(90deg) ',
  5: 'rotateY(-90deg) ',
  3: 'rotateX(90deg) ',
  4: 'rotateX(-90deg) ',
};
const faceTf = (half) => Object.fromEntries(
  Object.entries(FACE_ROT).map(([v, rot]) => [v, `${rot}translateZ(${half}px)`]),
);

const PIPS = {
  1: [4], 2: [0, 8], 3: [0, 4, 8], 4: [0, 2, 6, 8], 5: [0, 2, 4, 6, 8], 6: [0, 2, 3, 5, 6, 8],
};
const GRID = [[27, 27], [50, 27], [73, 27], [27, 50], [50, 50], [73, 50], [27, 73], [50, 73], [73, 73]];
/* 六个面在立方体自身坐标系里的法线，**顺序必须与渲染的 [1,2,3,4,5,6] 对齐**
   （CSS 的 +y 是屏幕向下）。按摆放顺序写会串位——顶面拿到侧面的法线，骰子立刻变一堆灰块。 */
const NORMALS = [[0, 0, 1], [1, 0, 0], [0, -1, 0], [0, 1, 0], [-1, 0, 0], [0, 0, -1]];
const LIGHT = [-0.34, -0.76, 0.55];   // 光从左上前方来
const REST = { value: 1, rx: 0, ry: 0, rz: 0, lift: 1, delay: 0 };

/** 按当前朝向给六个面打光。用 DOMMatrix（就是 CSS transform 的语义，含 y 轴朝下的
 *  左手系），手搓旋转矩阵极易把光推到头的后面去。 */
function lightFaces(cube, rx, ry, rz) {
  if (typeof DOMMatrix !== 'function' || !cube) return;
  const m = new DOMMatrix(
    `rotateX(${DICE_VIEW.x}deg) rotateY(${DICE_VIEW.y}deg)`
    + ` rotateZ(${rz}deg) rotateX(${rx}deg) rotateY(${ry}deg)`,
  );
  const faces = cube.children;
  for (let i = 0; i < 6 && i < faces.length; i += 1) {
    const n = NORMALS[i];
    const p = m.transformPoint(new DOMPoint(n[0], n[1], n[2], 1));
    const len = Math.hypot(p.x, p.y, p.z) || 1;
    const lit = Math.max(0, (p.x * LIGHT[0] + p.y * LIGHT[1] + p.z * LIGHT[2]) / len);
    faces[i].style.filter = `brightness(${(0.84 + 0.3 * lit).toFixed(3)})`;
  }
}

function DieFace({ value }) {
  const uid = useId().replace(/[^a-zA-Z0-9]/g, '');
  const red = value === 1 || value === 4;          // 中式骰子：1 点与 4 点是红的
  const ink = red ? ['#f2708a', '#8d1220', '#5d0812'] : ['#7e8ca3', '#1b2534', '#0b1119'];
  return (
    <svg viewBox="0 0 100 100" className="dc-die-svg" aria-hidden="true">
      <defs>
        <linearGradient id={`b${uid}`} x1="14%" y1="6%" x2="86%" y2="96%">
          <stop offset="0%" stopColor="#fffdf8" />
          <stop offset="46%" stopColor="#f5f1e6" />
          <stop offset="100%" stopColor="#e2dccd" />
        </linearGradient>
        <radialGradient id={`p${uid}`} cx="34%" cy="30%" r="72%">
          <stop offset="0%" stopColor={ink[0]} />
          <stop offset="55%" stopColor={ink[1]} />
          <stop offset="100%" stopColor={ink[2]} />
        </radialGradient>
      </defs>
      <rect x="1" y="1" width="98" height="98" rx="8" fill={`url(#b${uid})`} />
      <rect x="1" y="1" width="98" height="98" rx="8" fill="none" stroke="rgba(15,23,42,.24)" strokeWidth="1.4" />
      <path d="M9 4 H91 A5 5 0 0 1 96 9 V20 H4 V9 A5 5 0 0 1 9 4 Z" fill="rgba(255,255,255,.75)" />
      {PIPS[value].map((g) => {
        const [cx, cy] = GRID[g];
        return (
          <g key={g}>
            <circle cx={cx} cy={cy} r="8.4" fill={`url(#p${uid})`} />
            {/* 孔的下缘一道亮边 = 钻进去的凹点（只画深色的话是贴上去的圆片） */}
            <path d={arcPath(cx, cy, 8.4, 30, 150)} fill="none" stroke="rgba(255,255,255,.55)" strokeWidth="1.3" />
            <path d={arcPath(cx, cy, 8.4, 210, 330)} fill="none" stroke="rgba(0,0,0,.35)" strokeWidth="1.1" />
          </g>
        );
      })}
    </svg>
  );
}

export default function DiceStage({ count, onResult, play }) {
  const [dice, setDice] = useState(() => Array.from({ length: count }, () => REST));
  const [rolling, setRolling] = useState(false);
  const jumpRefs = useRef([]);
  const cubeRefs = useRef([]);
  const shadowRefs = useRef([]);
  const reduced = prefersReducedMotion();
  const motion = useMotion();

  const half = HALF_BY_COUNT[count] || 68;
  const tf = faceTf(half);

  const paint = useCallback((u, list) => {
    for (let i = 0; i < list.length; i += 1) {
      const p = dicePose(u, list[i]);
      const jump = jumpRefs.current[i];
      const cube = cubeRefs.current[i];
      const shadow = shadowRefs.current[i];
      if (jump) jump.style.transform = `translateY(${p.y.toFixed(2)}px)`;
      if (cube) {
        const rx = p.spinX + p.rock * 0.5;
        const ry = p.spinY;
        const rz = p.spinZ + p.rock;
        cube.style.transform = `rotateZ(${rz.toFixed(2)}deg) rotateX(${rx.toFixed(2)}deg) rotateY(${ry.toFixed(2)}deg)`;
        lightFaces(cube, rx, ry, rz);
      }
      if (shadow) {
        shadow.style.transform = `scale(${(1 - 0.38 * p.h).toFixed(3)}, ${(1 - 0.3 * p.h).toFixed(3)})`;
        shadow.style.opacity = (1 - 0.6 * p.h).toFixed(3);
      }
    }
  }, []);

  useEffect(() => () => { jumpRefs.current = []; cubeRefs.current = []; shadowRefs.current = []; }, [count]);
  useEffect(() => { paint(1, dice); }, [dice, paint]);

  // 颗数变了：补进来的以「静止朝前」入场，收掉的直接走。
  // 不给它们塞随机点数却不转——那会出现「显示 1 点、内部记 3 点」的对不上状态
  useEffect(() => {
    setDice((prev) => {
      if (prev.length === count) return prev;
      if (prev.length < count) {
        return [...prev, ...Array.from({ length: count - prev.length }, () => REST)];
      }
      return prev.slice(0, count);
    });
  }, [count]);

  const throwDice = useCallback(() => {
    if (motion.running.current) return;
    const got = rollDice(count);
    setRolling(true);
    play('dice');
    motion.start({
      duration: DUR.dice,
      instant: reduced,
      frame: (u) => paint(u, got),
      done: () => {
        setDice(got);
        setRolling(false);
        play('land');
        const values = got.map((d) => d.value);
        onResult({ kind: 'dice', values, label: String(values.reduce((a, b) => a + b, 0)) });
      },
    });
  }, [motion, count, reduced, play, onResult, paint]);


  return (
    <div className="dc-dice-stage">
      <div className={`dc-dice-hit${rolling ? ' is-busy' : ''}`}
        style={{ '--dice-half': `${half}px` }}
        role="button" tabIndex={0} aria-label="掷骰子"
        onClick={throwDice}
        onKeyDown={(e) => {
          if (e.key === ' ' || e.key === 'Enter') { e.preventDefault(); throwDice(); }
        }}>
        {/* 每颗一列（视角 + 影子都在列内）：换行时影子不会与骰子错位 */}
        <div className="dc-dice-row">
          {dice.map((d, i) => (
            <div className="dc-dice-col" key={i}>
              <div className="dc-dice-view"
                style={{ transform: `rotateX(${DICE_VIEW.x}deg) rotateY(${DICE_VIEW.y}deg)` }}>
                <div className="dc-dice-jump" ref={(el) => { jumpRefs.current[i] = el; }}>
                  <div className="dc-dice" ref={(el) => { cubeRefs.current[i] = el; }}>
                    {[1, 2, 3, 4, 5, 6].map((v) => (
                      <div key={v} className={`dc-die-face d${v}`} style={{ transform: tf[v] }}>
                        <DieFace value={v} />
                      </div>
                    ))}
                  </div>
                </div>
              </div>
              <i className="dc-dice-shadow" ref={(el) => { shadowRefs.current[i] = el; }} aria-hidden />
            </div>
          ))}
        </div>
      </div>
    </div>
  );
}
