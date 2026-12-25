/* 待办页纯工具函数：截止/提醒预设、相对时间、自然输入解析 */
import dayjs from 'dayjs';

export const PAGE_SIZE = 50;

export const REPEAT_LABEL = {
  daily: '每天',
  weekly: '每周',
  weekdays: '工作日',
  monthly: '每月',
};

export const PRIORITY = {
  2: { label: '高', cls: 'high' },
  1: { label: '中', cls: 'mid' },
  0: { label: '低', cls: 'low' },
};

export const VIEW_KEYS = [
  { value: 'all', label: '全部' },
  { value: 'today', label: '今天' },
  { value: 'upcoming', label: '即将到来' },
  { value: 'done', label: '已完成' },
];

export const SORT_OPTIONS = [
  { value: 'smart', label: '智能排序' },
  { value: 'priority', label: '优先级优先' },
  { value: 'due', label: '截止时间优先' },
  { value: 'created', label: '最新创建' },
];

export function parseSubtasks(item) {
  try {
    const arr = JSON.parse(item?.subtasks || '[]');
    return Array.isArray(arr) ? arr : [];
  } catch {
    return [];
  }
}

export function dueInfo(it, now) {
  if (!it?.due_at) return null;
  const d = dayjs(it.due_at);
  const overdue = !it.done && it.due_at < now;
  const today = d.isSame(dayjs(now), 'day');
  const hm = d.format('HH:mm');
  let text;
  if (d.isSame(now, 'day')) {
    text = `今天 ${hm}`;
  } else if (d.isSame(dayjs(now).add(1, 'day'), 'day')) {
    text = `明天 ${hm}`;
  } else if (d.isSame(dayjs(now).subtract(1, 'day'), 'day')) {
    text = `昨天 ${hm}`;
  } else {
    text = d.format('M月D日 HH:mm');
  }
  return { text, overdue, today };
}

export function atHour(day, h) {
  return dayjs().startOf('day').add(day, 'day').hour(h).minute(0).second(0).millisecond(0);
}

/* 默认截止：今天 18:00（已过则明天 18:00），保证永远是未来时刻 */
export function defaultDue() {
  const t = atHour(0, 18);
  return t.isAfter(dayjs()) ? t : atHour(1, 18);
}

/* 截止快捷项：只列未来的时刻，过点的自动消失 */
export function duePresets() {
  const now = dayjs();
  const list = [{ key: '1h', label: '1 小时后', v: now.add(1, 'hour') }];
  const today18 = atHour(0, 18);
  if (today18.isAfter(now)) list.push({ key: 'today18', label: '今天 18:00', v: today18 });
  list.push({ key: 'tom9', label: '明早 9:00', v: atHour(1, 9) });
  list.push({ key: 'tom18', label: '明天 18:00', v: atHour(1, 18) });
  const toMonday = (8 - now.day()) % 7 || 7;
  list.push({ key: 'mon9', label: '下周一 9:00', v: atHour(toMonday, 9) });
  return list;
}

/* 顺延到明天：若原截止时间有具体时分则保留原时分并顺延到明天（至少晚于现在），否则定在明天 18:00 */
export function tomorrowDueFor(it) {
  if (it?.due_at) {
    const old = dayjs(it.due_at);
    const candidate = dayjs().add(1, 'day').hour(old.hour()).minute(old.minute()).second(0).millisecond(0);
    if (candidate.isAfter(dayjs())) return candidate;
  }
  return atHour(1, 18);
}

export function todoStatus(it) {
  if (it.done) return { label: '已完成', cls: 'done' };
  if (it.due_at && it.due_at < Date.now()) return { label: '已逾期', cls: 'overdue' };
  return { label: '进行中', cls: 'doing' };
}

/* 到期相对时间：已逾期 / 距到期 */
export function dueRelText(dueAt) {
  const diff = dueAt - Date.now();
  const abs = Math.abs(diff);
  const d = Math.floor(abs / 86400000);
  const h = Math.floor((abs % 86400000) / 3600000);
  const m = Math.floor((abs % 3600000) / 60000);
  const txt = d > 0 ? `${d} 天 ${h} 小时` : h > 0 ? `${h} 小时 ${m} 分` : `${Math.max(1, m)} 分钟`;
  return diff < 0 ? { cls: 'over', text: `已逾期 ${txt}` } : { cls: 'left', text: `距到期 ${txt}` };
}

/* 提醒相对截止的提前量标签（整除时才显示，否则只给绝对时间） */
export function leadLabel(remindAt, dueAt) {
  if (!remindAt || !dueAt) return null;
  const lead = dueAt - remindAt;
  if (lead <= 0) return null;
  if (lead % 3600000 === 0) return `提前 ${lead / 3600000} 小时`;
  if (lead % 60000 === 0) return `提前 ${lead / 60000} 分钟`;
  return null;
}

/* 智能快速添加解析：识别内联 #标签 与 !高 / !中 / !低 / !! 语法 */
export function parseQuickTodo(raw, fallbackPriority = 1, fallbackTags = []) {
  const text = String(raw || '').trim();
  if (!text) return { title: '', priority: fallbackPriority, tags: [...fallbackTags] };
  let priority = fallbackPriority;
  const foundTags = new Set((fallbackTags || []).map((t) => String(t).trim()).filter(Boolean));

  let cleaned = text.replace(/(^|\s)#([^\s#]{1,24})/g, (m, pre, tag) => {
    foundTags.add(tag.trim());
    return pre;
  });

  cleaned = cleaned.replace(/(^|\s)(!!|![高低中123])(?=\s|$)/g, (m, pre, tok) => {
    if (tok === '!!' || tok === '!高' || tok === '!1') priority = 2;
    else if (tok === '!中' || tok === '!2') priority = 1;
    else if (tok === '!低' || tok === '!3') priority = 0;
    return pre;
  });

  cleaned = cleaned.replace(/\s+/g, ' ').trim();
  return {
    title: cleaned || text,
    priority,
    tags: [...foundTags].slice(0, 6),
  };
}

export function buildNoteMarkdownFromTodo(it) {
  const lines = [];
  if (it.notes) lines.push(it.notes.trim(), '');
  const subs = parseSubtasks(it);
  if (subs.length) {
    lines.push('## 子任务');
    for (const s of subs) {
      lines.push(`- [${s.done ? 'x' : ' '}] ${s.title}`);
    }
    lines.push('');
  }
  if (it.due_at) {
    lines.push(`> 原待办截止：${dayjs(it.due_at).format('YYYY-MM-DD HH:mm')}`);
  }
  return lines.join('\n').trim() || it.title;
}
