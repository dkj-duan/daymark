/**
 * 周期报告的展示口径：标签、区间、导航、进度。
 * 后端 report_period 是权威校验；这里只负责前端展示与 DatePicker 锚点，
 * 周期格式必须与后端一致：周=周一日期、月=YYYY-MM、季=YYYY-Qn、年=YYYY。
 */
import dayjs from 'dayjs';
import isoWeek from 'dayjs/plugin/isoWeek';
import quarterOfYear from 'dayjs/plugin/quarterOfYear';

dayjs.extend(isoWeek);
dayjs.extend(quarterOfYear);

export const REPORT_KINDS = ['weekly', 'monthly', 'quarterly', 'annual'];

export const KIND_LABEL = {
  daily: '日报',
  weekly: '周报',
  monthly: '月报',
  quarterly: '季报',
  annual: '年报',
};

export const KIND_META = {
  weekly: { label: '周报', glyph: '周', picker: 'week', format: 'YYYY-[W]WW', unit: 'week' },
  monthly: { label: '月报', glyph: '月', picker: 'month', format: 'YYYY-MM', unit: 'month' },
  quarterly: { label: '季报', glyph: '季', picker: 'quarter', format: 'YYYY-[Q]Q', unit: 'quarter' },
  annual: { label: '年报', glyph: '年', picker: 'year', format: 'YYYY [年]', unit: 'year' },
};

export function kindMeta(kind) {
  return KIND_META[kind] || KIND_META.weekly;
}

export function kindLabel(kind) {
  return KIND_LABEL[kind] || '报告';
}

export function periodOf(kind, value = dayjs()) {
  const d = dayjs(value);
  if (kind === 'monthly') return d.format('YYYY-MM');
  if (kind === 'quarterly') return `${d.year()}-Q${d.quarter()}`;
  if (kind === 'annual') return `${d.year()}`;
  return d.startOf('isoWeek').format('YYYY-MM-DD');
}

export function currentPeriod(kind, now = dayjs()) {
  return periodOf(kind, now);
}

export function periodAnchor(kind, period) {
  const text = String(period || '').trim();
  if (kind === 'monthly') {
    if (/^\d{4}-\d{2}$/.test(text)) return dayjs(`${text}-01`);
    return dayjs(text).startOf('month');
  }
  if (kind === 'quarterly') {
    const m = text.match(/^(\d{4})-Q([1-4])$/i);
    if (m) return dayjs(`${m[1]}-${String((Number(m[2]) - 1) * 3 + 1).padStart(2, '0')}-01`);
    return dayjs(text).startOf('quarter');
  }
  if (kind === 'annual') {
    if (/^\d{4}$/.test(text)) return dayjs(`${text}-01-01`);
    return dayjs(text).startOf('year');
  }
  const d = dayjs(text);
  return (d.isValid() ? d : dayjs()).startOf('isoWeek');
}

export function periodRange(kind, period) {
  const start = periodAnchor(kind, period).startOf('day');
  if (kind === 'weekly') return [start, start.add(6, 'day')];
  if (kind === 'monthly') return [start, start.endOf('month')];
  if (kind === 'quarterly') return [start, start.add(2, 'month').endOf('month')];
  return [start, start.endOf('year')];
}

export function shiftPeriod(kind, period, delta) {
  const d = periodAnchor(kind, period);
  if (kind === 'weekly') return periodOf(kind, d.add(delta, 'week'));
  if (kind === 'monthly') return periodOf(kind, d.add(delta, 'month'));
  if (kind === 'quarterly') return periodOf(kind, d.add(delta * 3, 'month'));
  return periodOf(kind, d.add(delta, 'year'));
}

export function previousPeriod(kind, period) {
  return shiftPeriod(kind, period, -1);
}

export function nextPeriod(kind, period) {
  return shiftPeriod(kind, period, 1);
}

export function periodTitle(kind, period, now = dayjs()) {
  const anchor = periodAnchor(kind, period);
  const isCurrent = period === currentPeriod(kind, now);
  if (kind === 'weekly') {
    if (isCurrent) return '本周周报';
    const end = anchor.add(6, 'day');
    const sameYear = anchor.year() === now.year();
    return `${sameYear ? anchor.format('MM-DD') : anchor.format('YYYY-MM-DD')} ~ ${end.format('MM-DD')} 周报`;
  }
  if (kind === 'monthly') {
    if (isCurrent) return '本月月报';
    if (anchor.year() === now.year()) return `${anchor.month() + 1} 月月报`;
    return `${anchor.format('YYYY 年 M 月')}月报`;
  }
  if (kind === 'quarterly') {
    if (isCurrent) return '本季度季报';
    return `${anchor.year()} Q${anchor.quarter()} 季报`;
  }
  if (isCurrent) return '今年年报';
  return `${anchor.year()} 年报`;
}

export function periodShortLabel(kind, period) {
  const anchor = periodAnchor(kind, period);
  if (kind === 'weekly') return `第 ${anchor.isoWeek()} 周`;
  if (kind === 'monthly') return `${anchor.year()} 年 ${anchor.month() + 1} 月`;
  if (kind === 'quarterly') return `${anchor.year()} Q${anchor.quarter()}`;
  return `${anchor.year()} 年`;
}

export function periodSubLabel(kind, period) {
  const [start, end] = periodRange(kind, period);
  return `${start.format('MM-DD')} ~ ${end.format('MM-DD')}`;
}

export function periodProgress(kind, period, now = dayjs()) {
  const [start, end] = periodRange(kind, period);
  const n = dayjs(now).startOf('day');
  if (n.isBefore(start, 'day')) return { current: false, pct: 0, text: '未开始' };
  if (n.isAfter(end, 'day')) {
    const done = { weekly: '整周已结', monthly: '整月已结', quarterly: '整季已结', annual: '全年已结' };
    return { current: false, pct: 100, text: done[kind] || '已结束' };
  }
  const total = end.diff(start, 'day') + 1;
  const elapsed = n.diff(start, 'day') + 1;
  const pct = Math.max(0, Math.min(100, Math.round((elapsed / total) * 100)));
  if (kind === 'weekly') return { current: true, pct, text: `第 ${elapsed} / 7 天` };
  if (kind === 'monthly') return { current: true, pct, text: `第 ${elapsed} / ${total} 天` };
  if (kind === 'quarterly') {
    return { current: true, pct, text: `第 ${n.diff(start, 'month') + 1} / 3 个月` };
  }
  return { current: true, pct, text: `第 ${n.diff(start, 'month') + 1} / 12 个月` };
}

export function dateAnchor(kind, dateLike) {
  return periodOf(kind, dateLike || dayjs());
}
