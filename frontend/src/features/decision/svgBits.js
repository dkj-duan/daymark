/** 决策器 · SVG 几何助手（纯函数，无 DOM）。
 *
 *  为什么用 SVG 重画三件物件：CSS 渐变能糊出「一个亮的圆」，糊不出**齿边、珠点圈、
 *  沿圆周弯排的文字、钻进去的骰子点**——而这些正是「一眼像不像那个东西」的全部细节。
 *  角度口径统一：0° = 正上方（12 点），顺时针为正，与 CSS 的 rotate() 同向，
 *  这样转盘的角度数学（roll.js）与画出来的扇区不会两套罗盘。
 */

/** 极坐标 → 直角坐标（0° 在正上方，顺时针） */
export function polar(cx, cy, r, deg) {
  const a = (deg - 90) * Math.PI / 180;
  return [cx + r * Math.cos(a), cy + r * Math.sin(a)];
}

const n = (v) => Number(v.toFixed(2));

/** 圆弧路径（给 textPath 当轨道用）。sweep=0 是逆时针——下半圈的标签要把轨道
 *  反着画，字才不会倒过来。 */
export function arcPath(cx, cy, r, from, to, sweep = 1) {
  const [x0, y0] = polar(cx, cy, r, from);
  const [x1, y1] = polar(cx, cy, r, to);
  const large = Math.abs(to - from) > 180 ? 1 : 0;
  return `M ${n(x0)} ${n(y0)} A ${n(r)} ${n(r)} 0 ${large} ${sweep} ${n(x1)} ${n(y1)}`;
}

/** 环带扇形（圆环上的一片）：转盘扇区用这个——中间要留给轴心，
 *  而且每片能单独受光、单独描边（conic-gradient 做不到） */
export function ringWedgePath(cx, cy, r0, r1, from, to) {
  const [ax, ay] = polar(cx, cy, r1, from);
  const [bx, by] = polar(cx, cy, r1, to);
  const [cx1, cy1] = polar(cx, cy, r0, to);
  const [dx, dy] = polar(cx, cy, r0, from);
  const large = to - from > 180 ? 1 : 0;
  return `M ${n(ax)} ${n(ay)} A ${n(r1)} ${n(r1)} 0 ${large} 1 ${n(bx)} ${n(by)}`
    + ` L ${n(cx1)} ${n(cy1)} A ${n(r0)} ${n(r0)} 0 ${large} 0 ${n(dx)} ${n(dy)} Z`;
}

/** 把一圈均匀切成 count 份，逐份回调 (角度, 序号) */
export function ring(count, cb) {
  const out = [];
  for (let i = 0; i < count; i += 1) out.push(cb((i * 360) / count, i));
  return out;
}
