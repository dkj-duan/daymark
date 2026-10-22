/** 倒数日的显示口径（前端唯一实现）。
 *
 *  **日期数学在后端**（vigil/countdowns.py）：循环（周/月/年）与农历换算都在那边算好，
 *  接口直接给 `next_day / days_left / days_since`。这里只决定「显示成什么」——
 *  农历要 lunar_python，JS 侧没有；前端再算一遍必然和提醒、和别的设备不同步。
 *
 *  days_left  ：距离下次发生还有几天（今天 = 0）；一次性且已过 = null
 *  days_since ：从锚点起已经过了几天（纪念日的大数字）
 */
import dayjs from 'dayjs';

/** 今天就是正日子（倒数日当天 / 纪念日的今年同日） */
export function isToday(item) {
  return item?.days_left === 0 && !(item.kind === 'anniversary' && item.days_since < 0);
}

/** 卡片上的大数字与单位：纪念日看「已经 N 天」，其余看「还有 N 天」 */
export function bigNumber(item) {
  if (!item) return { big: '—', unit: '' };
  if (item.kind === 'anniversary') {
    const since = item.days_since;
    if (since == null) return { big: '—', unit: '' };
    return since >= 0 ? { big: since, unit: '天' } : { big: -since, unit: '天后' };
  }
  const left = item.days_left;
  if (left == null) {
    const since = item.days_since;
    return since == null ? { big: '—', unit: '' } : { big: Math.abs(since), unit: '天前' };
  }
  return { big: Math.abs(left), unit: left >= 0 ? '天后' : '天前' };
}

/** 首页那张卡统一说「还有 N 天」：它列的是接下来要发生的事 */
export function leftNumber(item) {
  const left = item?.days_left;
  if (left == null) return { big: '—', unit: '' };
  return { big: Math.abs(left), unit: left >= 0 ? '天后' : '天前' };
}

/** 下次发生的日期文本（循环条目用；一次性条目就是它自己那天） */
export function nextDayText(item) {
  const day = item?.kind === 'anniversary' && item.days_since < 0
    ? item.day : item?.next_day || item?.day;
  return day && dayjs(day).isValid() ? dayjs(day).format('YYYY年M月D日') : '';
}

export const REPEAT_LABEL = { none: '', week: '每周', month: '每月', year: '每年' };

const WEEKDAY_CN = ['星期日', '星期一', '星期二', '星期三', '星期四', '星期五', '星期六'];

/** 「2026年11月15日 · 星期日」 */
export function fullDayText(day) {
  if (!day) return '';
  const d = dayjs(day);
  if (!d.isValid()) return '';
  return `${d.format('YYYY年M月D日')} · ${WEEKDAY_CN[d.day()]}`;
}

export function progressOf(item) {
  const progress = item?.progress;
  if (!progress) return null;
  const { mode, pct, start_day: start, end_day: end, elapsed_days: elapsed,
    total_days: total, remaining_days: remaining } = progress;
  return {
    pct,
    title: mode === 'cycle' ? '本轮进度' : mode === 'passed' ? '时光足迹' : '倒数进度',
    fromText: dayjs(start).format('YYYY.MM.DD'),
    toText: dayjs(end).format('YYYY.MM.DD'),
    fromLabel: mode === 'cycle' ? '本轮起点' : mode === 'passed' ? '那一天' : '开始记录',
    toLabel: mode === 'passed' ? '今天' : mode === 'cycle' ? '本次到来' : '目标日',
    caption: mode === 'passed' ? `这一天已经过去 ${elapsed} 天`
      : `已走过 ${elapsed} 天 · ${remaining === 0 ? '今天就是这一天' : `还剩 ${remaining} 天`}`,
    totalText: mode === 'passed' ? '已留在回忆里' : `全程 ${total} 天`,
  };
}
