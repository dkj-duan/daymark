/** 决策器 · 随机、几何与「物理姿态」的唯一口径（纯函数、无 DOM）。
 *
 *  职责分三层：
 *  ① 随机——出什么结果（flipCoin / rollDice / wheelSpin）；
 *  ② 几何——结果对应哪个角度（DICE_REST 与 CSS 面摆放互逆、扇区↔指针）；
 *  ③ 姿态——pose(u) 把归一化时间 u∈[0,1] 映成「这一刻物体在哪、转了多少、歪几度」。
 *
 *  为什么姿态用纯函数而不是 CSS keyframes：真实手感要求**抛物线高度、转速、影子收缩、
 *  落地衰减晃动必须同源**——分成 CSS 动画 + transition + JS 定时器三套时钟，
 *  影子永远和硬币对不上，落地那一下永远不同步。一个 u 算出全部，天然同步。
 *  依赖方向：features/decision/* ← pages/DecisionPage.jsx，反向不许。
 */

const randInt = (n) => Math.floor(Math.random() * n);

/** 一次动作的时长（毫秒）。动画由 JS 逐帧驱动，这里就是唯一真源。 */
export const DUR = { coin: 1360, dice: 1160, wheel: 3220 };

/* ---------- 通用小函数 ---------- */

const clamp01 = (v) => (v < 0 ? 0 : v > 1 ? 1 : v);
/** 抛物线（重力形状）：v=0 起、v=1 落、v=.5 到顶，返回 0..1 的高度 */
const arc = (v) => 4 * clamp01(v) * (1 - clamp01(v));
/** 段内归一化：u 落在 [a,b) 时返回 0..1，否则 0 或 1 */
const span = (u, a, b) => clamp01((u - a) / (b - a));

/* ---------- 硬币 ---------- */

export const COIN_FRONT = 0;
export const COIN_BACK = 1;

export function flipCoin() {
  return randInt(2) === 0 ? COIN_FRONT : COIN_BACK;
}

/** 下一次累计角：先抹掉当前余数回到整圈，再补 N 圈 + 目标面所需的 180°。
 *  只增不减——往回倒不像「抛出」，像倒带。 */
export function coinNextRotation(from, face, { turns = 5 } = {}) {
  const base = Math.ceil((from + 1) / 360) * 360;
  return base + turns * 360 + (face === COIN_BACK ? 180 : 0);
}

// 每次触地同时驱动反弹、投影与声音。最后一跳只有主跳的 2%。
export const COIN_HITS = [.66, .835, .925];
export function coinPose(u, from, to) {
  const [land, bounce, end] = COIN_HITS;
  const rise = span(u, .06, land);
  const v = span(u, land, 1);
  const press = Math.sin(Math.PI * span(u, 0, .06));
  const h = arc(rise) + .095 * arc(span(u, land, bounce)) + .02 * arc(span(u, bounce, end));
  const rock = 18 * Math.sin(17 * v) * Math.exp(-3.9 * v) * (1-v);
  return {
    h, press, rock,
    spin: from + (to - from) * rise + rock,
    bank: 17 * Math.sin(2 * Math.PI * rise) + rock * .8,
    drift: 15 * Math.sin(2 * Math.PI * rise) * h,
  };
}

/* ---------- 骰子 ---------- */

/** 面 → 立方体该转到的 (rotateX, rotateY)，让**该面朝上**。
 *  推导：面 v 由 R_v 摆位（1 前 / 6 后 / 2 右 / 5 左 / 3 上 / 4 下，见 DiceStage 的 FACE_ROT），
 *  要让它最终指向上方，立方体转角 = rotateX(90) · R_v⁻¹，写成 CSS 的 rotateX(a) rotateY(b)。
 *  为什么是「朝上」而不是「朝镜头」：人读骰子读的是顶面——抓帧发现过「顶面 1 点、
 *  结果卡报 4」的口径错位，就是因为旧表把答案转到了朝镜头的那面。 */
export const DICE_REST = {
  1: [90, 0], 2: [90, -90], 3: [0, 0], 4: [180, 0], 5: [90, 90], 6: [90, -180],
};

/** 相机略微偏向右侧，同时保留两个侧面和可读的顶面。 */
export const DICE_VIEW = { x: -49, y: -29 };

export function rollOneDie({ turns = 1, tilt = 7 } = {}) {
  const value = randInt(6) + 1;
  const [rx, ry] = DICE_REST[value];
  return {
    value,
    rx: rx - 360 * (turns + randInt(2)),
    ry: ry - 360 * (turns + randInt(2)),
    rz: randInt(tilt * 2 + 1) - tilt,
    // 每颗的抛物线高度与起跳时刻都不同：三颗一起动却完全同步 = 一眼假
    lift: 0.82 + Math.random() * 0.36,
    delay: Math.random() * .12,
    drift: Math.random() * 2 - 1,
  };
}

export function rollDice(count) {
  const n = Math.max(1, Math.min(6, count));
  const dice = [];
  for (let i = 0; i < n; i += 1) dice.push(rollOneDie());
  return dice;
}

export const DICE_HITS = [.57, .78, .9];

// 保留上轮终态。先在空中翻滚，触地时对齐顶面，二次弹起伴随轻微偏转。
export function dicePose(u, die, from) {
  const v = span(u, die.delay, 1);
  const [land, hop, end] = DICE_HITS;
  const air = span(v, 0, land);
  const b = span(v, land, hop);
  const settle = span(v, hop, 1);
  const h = arc(air) * die.lift + .15 * arc(b) + .033 * arc(span(v, hop, end));
  const roll = air * (1.18 - .18 * air);
  const rock = 9 * Math.sin(13*settle) * Math.exp(-4*settle) * (1-settle);
  const turn = (a, z) => a + (z - a) * roll;
  return {
    h, v, rock, drift: die.drift * (arc(air) + .23 * arc(b)),
    spinX: turn(from.rx, die.rx) + 19 * arc(b),
    spinY: turn(from.ry, die.ry) + 15 * die.drift * arc(b),
    spinZ: turn(from.rz, die.rz) + 25 * die.drift * arc(air) + rock,
  };
}

/* ---------- 转盘 ---------- */

/** 落点：指针钉在 12 点，盘顺时针转 R 度后，指针压住的局部角是 (360 - R) mod 360。
 *  要压住第 index 格的正中 → R mod 360 = (360 - 格心) mod 360。 */
export function wheelSpin(count, from = 0, { turns = 5 } = {}) {
  if (!count) return { index: -1, from, rotation: from };
  const seg = 360 / count;
  const index = randInt(count);
  const residue = (((360 - (index * seg + seg / 2)) % 360) + 360) % 360;
  const base = Math.ceil((from + 1) / 360) * 360;
  return { index, from, rotation: base + turns * 360 + residue };
}

/** 加速后平滑减速。对速度积分，两段在最高速处连续。 */
export function wheelAngle(u, from, to) {
  const t = clamp01(u);
  const peak = .12;
  const travel = t < peak ? t*t/(2*peak)
    : peak/2 + (1-peak) * (1 - ((1-t)/(1-peak))**3) / 3;
  return from + (to-from) * travel / (peak/2 + (1-peak)/3);
}

/** 当前角度下指针压住第几格（咔哒音与「谁在指针下」的高亮都读它） */
export function wheelIndexOf(rotation, count) {
  if (!count) return -1;
  const seg = 360 / count;
  const local = ((360 - (rotation % 360)) % 360 + 360) % 360;
  return Math.min(count - 1, Math.floor(local / seg));
}

export function shuffled(list) {
  const out = list.slice();
  for (let i = out.length - 1; i > 0; i -= 1) {
    const j = randInt(i + 1);
    const tmp = out[i]; out[i] = out[j]; out[j] = tmp;
  }
  return out;
}

/* ---------- 通用 ---------- */

/** 尊重系统的「减少动态效果」：玩具也不许跟人的无障碍设置较劲 */
export function prefersReducedMotion() {
  return typeof window !== 'undefined'
    && typeof window.matchMedia === 'function'
    && window.matchMedia('(prefers-reduced-motion: reduce)').matches;
}
