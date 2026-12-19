import React, { useId, useImperativeHandle, useLayoutEffect, useRef } from 'react';
import { DICE_HITS, DICE_VIEW, DUR, dicePose, rollDice } from './roll.js';
import useMotion from './useMotion.js';

const HALF_BY_COUNT = { 1: 76, 2: 59, 3: 46, 4: 41, 5: 40, 6: 40 };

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
const REST = { rx: 0, ry: 0, rz: 0 };
const camera = `rotateX(${DICE_VIEW.x}deg) rotateY(${DICE_VIEW.y}deg)`;

// 视角固定，主光来自左上方。按每个面的法线逐帧计算明暗。
function orient(cube, x, y, z) {
  const spin = `rotateZ(${z}deg) rotateX(${x}deg) rotateY(${y}deg)`;
  cube.style.transform = spin;
  if (!window.DOMMatrix) return;
  const matrix = new DOMMatrix(camera + ' ' + spin);
  NORMALS.forEach(([a,b,c], i) => {
    const n = matrix.transformPoint(new DOMPoint(a,b,c,0));
    const diffuse = Math.min(1, Math.max(0, .38 - .42*n.x - .48*n.y + .31*n.z));
    cube.children[i].style.setProperty('--shade', .43 * (1-diffuse));
  });
}

function DieFace({ value }) {
  const id = useId().replace(/[^a-z0-9]/gi, '');
  return (
    <svg viewBox="0 0 100 100" className="dc-face-art" aria-hidden>
      <defs>
        <radialGradient id={id+'pip'} cx=".55" cy=".8" r=".82">
          <stop stopColor="#609bff" />
          <stop offset=".57" stopColor="#2458c5" />
          <stop offset="1" stopColor="#092761" />
        </radialGradient>
        <linearGradient id={id+'edge'} x2=".4" y2="1">
          <stop stopColor="#9db4d4" /><stop offset="1" stopColor="#fff" />
        </linearGradient>
      </defs>
      {PIPS[value].map((g) => {
        const [x, y] = GRID[g];
        const r = value === 1 ? 12.5 : 8.2;
        return <g key={g}>
          <circle cx={x} cy={y} r={r+1.7} fill={`url(#${id}edge)`} />
          <circle cx={x} cy={y} r={r} fill={`url(#${id}pip)`} />
        </g>;
      })}
    </svg>
  );
}

export default function DiceStage({ count, trigger, onStart, onResult, play }) {
  const motion = useMotion(onStart);
  const row = useRef(null);
  const last = useRef([]);
  const half = HALF_BY_COUNT[count];
  const tf = faceTf(half);
  useLayoutEffect(() => {
    last.current = Array.from({length: count}, (_, i) => ({ ...REST, ry: i%2 ? -80 : 0 }));
    last.current.forEach((d, i) => {
      orient(row.current.children[i].querySelector('.dc-die'), d.rx, d.ry, d.rz);
    });
  }, [count]);

  useImperativeHandle(trigger, () => () => {
    if (motion.active.current) return;
    const dice = rollDice(count);
    const nodes = [...row.current.children].map((col) => ({
      cube: col.querySelector('.dc-die'), jump: col.querySelector('.dc-jump'),
      shadow: col.querySelector('.dc-shadow'), hit: 0,
    }));
    motion.start({
      duration: DUR.dice,
      launch: instant => play(instant ? 'ivory' : 'roll', .85),
      frame(u, instant) {
        dice.forEach((die, i) => {
          const node = nodes[i];
          const p = dicePose(u, die, last.current[i]);
          node.jump.style.transform = `translate(${p.drift*9}%, ${-p.h*(count>3 ? 39 : 61)}%)`;
          orient(node.cube, p.spinX, p.spinY, p.spinZ);
          node.shadow.style.opacity = 1-.68*p.h;
          node.shadow.style.transform = `scale(${1-.36*p.h})`;
          while (!instant && p.v >= DICE_HITS[node.hit]) {
            const force = [.96, .52, .26][node.hit++];
            play('ivory', force / Math.sqrt(count), .9+i*.054+node.hit*.05, (i-(count-1)/2)*.23);
          }
        });
      },
      done() {
        last.current = dice.map(d => ({ ...d, rx: d.rx%360, ry: d.ry%360 }));
        const values = dice.map(d => d.value);
        onResult({ kind: 'dice', values, label: String(values.reduce((a,b) => a+b, 0)) });
      },
    });
  });

  return (
    <div ref={row} className="dc-dice-row"
      style={{ '--dice-half': `${half}px`, '--cols': count === 4 ? 2 : Math.min(count,3), '--clearance': count === 1 ? '475px' : count === 2 ? '370px' : count === 3 ? '310px' : '396px' }}>
      {Array.from({ length: count }, (_, i) => (
        <div key={i} className="dc-dice-slot">
          <i className="dc-shadow" />
          <div className="dc-jump">
            <div className="dc-view" style={{ transform: camera }}>
              <div className="dc-die">
                {[1,2,3,4,5,6].map(v => (
                  <div className="dc-side" key={v} style={{ transform: tf[v] }}>
                    <DieFace value={v} />
                  </div>
                ))}
                {/* 内衬封住圆角接缝，斜向翻滚时不会透出对面的点数。 */}
                {Object.entries(FACE_ROT).map(([v, rotation]) =>
                  <i key={v} className="dc-inner" style={{transform: rotation + `translateZ(${half*.92}px)`}} />)}
              </div>
            </div>
          </div>
        </div>
      ))}
    </div>
  );
}
