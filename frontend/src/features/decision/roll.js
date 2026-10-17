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
export const DUR = { coin: 1000, dice: 820, wheel: 2500 };

/* ---------- 通用小函数 ---------- */

const clamp01 = (v) => (v < 0 ? 0 : v > 1 ? 1 : v);
/** 抛物线（重力形状）：v=0 起、v=1 落、v=.5 到顶，返回 0..1 的高度 */
const arc = (v) => 4 * clamp01(v) * (1 - clamp01(v));
/** 段内归一化：u 落在 [a,b) 时返回 0..1，否则 0 或 1 */
const span = (u, a, b) => clamp01((u - a) / (b - a));
/** 衰减振荡：落地后的「晃两下才定」 */
const damped = (v, freq, decay) => Math.exp(-decay * v) * Math.cos(freq * v);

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

/** 硬币姿态：蓄力下压 → 抛起（抛物线）+ 匀速翻 → 落地小弹一次 → 面内衰减晃两下定住。
 *  空中匀速自转、落地即停 = 真硬币；转速的分配写成 rise 的线性函数，
 *  所以 u=0.74（落地时刻）恰好等于总转角 to，绝不会「还在转就出结果」。
 *  返回 { y 位移(正=往下), h 归一化高度(影子用), spin 累计角, rock 面内倾角, squash 挤压 } */
export function coinPose(u, from, to) {
  const total = to - from;
  const rise = span(u, 0.07, 0.74);          // 空中段
  const hop = span(u, 0.74, 0.86);           // 落地后弹起的小二次跳
  const settle = span(u, 0.74, 1);           // 衰减晃动段
  const press = Math.sin(Math.PI * span(u, 0, 0.07));
  const h = arc(rise) + arc(hop) * 0.17;     // 二次跳只有主跳的 17% 高
  return {
    y: -190 * h + 12 * press,
    h,
    spin: from + total * rise,
    rock: settle > 0 && settle < 1 ? 15 * damped(settle * 3.4, 9.2, 3.1) * (1 - settle) : 0,
    squash: 1 - 0.05 * press + 0.022 * Math.sin(Math.PI * span(u, 0.74, 0.8)),
  };
}

/* ---------- 骰子 ---------- */

/** 面 → 立方体该转到的 (rotateX, rotateY)，让**该面朝上**。
 *  推导：面 v 由 R_v 摆位（1 前 / 6 后 / 2 右 / 5 左 / 3 上 / 4 下，见 DiceStage 的 FACE_TF），
 *  要让它最终指向上方，立方体转角 = rotateX(90) · R_v⁻¹，写成 CSS 的 rotateX(a) rotateY(b)。
 *  为什么是「朝上」而不是「朝镜头」：人读骰子读的是顶面——抓帧发现过「顶面 1 点、
 *  结果卡报 4」的口径错位，就是因为旧表把答案转到了朝镜头的那面。 */
export const DICE_REST = {
  1: [90, 0], 2: [90, -90], 3: [0, 0], 4: [180, 0], 5: [90, 90], 6: [90, -180],
};

/** 常驻 3/4 视角：骰子不摆成正对镜头（那样只能看见一个面 = 白色方块），
 *  也不摆成正俯视（顶面会压扁）——俯 58°、偏 28°，顶面读得清、两个侧面露得住。 */
export const DICE_VIEW = { x: -58, y: -28 };

export function rollOneDie({ turns = 2, tilt = 7 } = {}) {
  const value = randInt(6) + 1;
  const [rx, ry] = DICE_REST[value];
  return {
    value,
    rx: rx - 360 * (turns + randInt(2)),
    ry: ry - 360 * (turns + randInt(2)),
    rz: randInt(tilt * 2 + 1) - tilt,
    // 每颗的抛物线高度与起跳时刻都不同：三颗一起动却完全同步 = 一眼假
    lift: 0.82 + Math.random() * 0.36,
    delay: Math.random() * 0.08,
  };
}

export function rollDice(count) {
  const n = Math.max(1, Math.min(6, count));
  const dice = [];
  for (let i = 0; i < n; i += 1) dice.push(rollOneDie());
  return dice;
}

/** 骰子姿态：抛出（抛物线，逐颗不同高不同延迟）→ 空中翻滚 → 砸桌小弹 → 收住 */
export function dicePose(u, die) {
  const v = span(u, die.delay, 0.8);
  const back = span(u, 0.8, 1);
  const h = arc(v) * die.lift - 0.06 * Math.sin(Math.PI * back);
  return {
    y: -150 * h,
    h,
    spinX: die.rx * v,
    spinY: die.ry * v,
    spinZ: die.rz * v,
    rock: back > 0 && back < 1 ? 5 * damped(back * 2.6, 8.5, 3.4) * (1 - back) : 0,
  };
}

/* ---------- 转盘 ---------- */

/** 扇区配色：转盘是「物件」不是「界面」，颜色固定、不跟随主题令牌。
 *  一律取中低明度——白字压在扇区上，太亮的粉彩会把字吃掉（上一版就是被截图打回的）。 */
export const WHEEL_COLORS = [
  '#e0554f', '#d98a2b', '#2f9e6b', '#3f74c9', '#8b5cf6', '#c9518f',
  '#17948f', '#6b7280', '#c2452f', '#3f7d3a', '#a2622f', '#4a4e69',
];

export function wheelColor(i) {
  return WHEEL_COLORS[i % WHEEL_COLORS.length];
}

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

/** 盘面角度：摩擦力衰减 = 三次缓出（起步接近匀速、尾巴越来越慢），
 *  末尾叠一次「顶到指针被弹回一点」的衰减振荡。 */
export function wheelAngle(u, from, to) {
  const main = to - from;
  const e = 1 - Math.pow(1 - clamp01(u), 3.1);
  const back = span(u, 0.93, 1);
  const recoil = back > 0 && back < 1 ? -2.6 * Math.sin(Math.PI * back) * (1 - back) : 0;
  return from + main * e + recoil;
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
