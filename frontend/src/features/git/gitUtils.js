import dayjs from 'dayjs';
import isoWeek from 'dayjs/plugin/isoWeek';

dayjs.extend(isoWeek);

export const WEEKDAYS = ['周日', '周一', '周二', '周三', '周四', '周五', '周六'];

export const COMMIT_TYPES = [
  { key: 'all', label: '全部', color: 'var(--primary)' },
  { key: 'feat', label: 'feat', color: 'var(--primary)' },
  { key: 'fix', label: 'fix', color: 'var(--red)' },
  { key: 'style', label: '优化', color: 'var(--purple)' },
  { key: 'docs', label: '文档', color: 'var(--cyan)' },
  { key: 'chore', label: '工程', color: 'var(--orange)' },
  { key: 'other', label: '其他', color: 'var(--text3)' },
];

export const QUICK_RANGES = [
  { key: 'all', label: '全部', get: () => null },
  { key: 'today', label: '今天', get: () => [dayjs().startOf('day'), dayjs().startOf('day')] },
  { key: 'week', label: '本周', get: () => [dayjs().startOf('isoWeek'), dayjs().startOf('day')] },
  { key: 'month', label: '本月', get: () => [dayjs().startOf('month'), dayjs().startOf('day')] },
  { key: '30d', label: '近 30 天', get: () => [dayjs().subtract(29, 'day').startOf('day'), dayjs().startOf('day')] },
];

export function matchQuickRangeKey(range) {
  if (!range || !range[0] || !range[1]) return 'all';
  const s = range[0].format('YYYY-MM-DD');
  const e = range[1].format('YYYY-MM-DD');
  for (const item of QUICK_RANGES) {
    if (item.key === 'all') continue;
    const r = item.get();
    if (r[0].format('YYYY-MM-DD') === s && r[1].format('YYYY-MM-DD') === e) {
      return item.key;
    }
  }
  return 'custom';
}

/* 按 conventional 前缀给提交归类；未知类型用 other */
export function commitTone(msg) {
  const s = String(msg || '').trim().toLowerCase();
  if (!s) return 'other';
  if (s.startsWith('feat') || s.startsWith('add')) return 'feat';
  if (s.startsWith('fix') || s.startsWith('bug') || s.startsWith('hotfix')) return 'fix';
  if (s.startsWith('style') || s.startsWith('refactor') || s.startsWith('perf') || s.startsWith('ui')) return 'style';
  if (s.startsWith('docs') || s.startsWith('doc')) return 'docs';
  if (s.startsWith('test') || s.startsWith('chore') || s.startsWith('build') || s.startsWith('ci') || s.startsWith('revert')) return 'chore';
  return 'other';
}

export function splitAuthorFilter(value) {
  if (Array.isArray(value)) {
    return value.map((v) => String(v).trim()).filter(Boolean);
  }
  return String(value || '').split(',').map((s) => s.trim()).filter(Boolean);
}

export function authorSelectOptions(current, authors) {
  const list = Array.isArray(authors) ? authors : [];
  const selected = splitAuthorFilter(current);
  const missing = selected.filter((v) => !list.some((a) => a.author === v));
  return [
    ...missing.map((v) => ({ value: v, label: v })),
    ...list.map((a) => ({
      value: a.author,
      label: `${a.author}（${a.n}）${a.from_repo ? ' · 本仓库' : ''}`,
    })),
  ];
}

export function mergeAuthors(...lists) {
  const by = new Map();
  lists.flat().filter(Boolean).forEach((a) => {
    if (!a?.author) return;
    const prev = by.get(a.author);
    if (!prev) {
      by.set(a.author, { ...a });
      return;
    }
    prev.n = Math.max(Number(prev.n) || 0, Number(a.n) || 0);
    if (a.from_repo) prev.from_repo = true;
  });
  return [...by.values()].sort((x, y) => (y.n - x.n) || x.author.localeCompare(y.author));
}

export function fmtAuthorNames(filter) {
  if (!filter) return '';
  const names = filter.split(',').filter(Boolean);
  if (names.length <= 1) return names[0] || '';
  return names.join('、').length <= 14
    ? names.join('、')
    : `${names[0]} +${names.length - 1}`;
}

export function defaultTodoDue() {
  const today18 = dayjs().startOf('day').hour(18).minute(0).second(0).millisecond(0);
  return today18.isAfter(dayjs()) ? today18 : today18.add(1, 'day');
}

/* 把单个文件的 unified diff 解析成带旧/新行号的行数组 */
export function parsePatchLines(patch) {
  if (!patch) return [];
  const lines = String(patch).split('\n');
  const out = [];
  let oldLn = 0;
  let newLn = 0;
  let inHunk = false;

  for (const raw of lines) {
    if (raw.startsWith('@@')) {
      inHunk = true;
      const m = raw.match(/@@ -(\d+)(?:,\d+)? \+(\d+)(?:,\d+)? @@/);
      if (m) {
        oldLn = Number(m[1]);
        newLn = Number(m[2]);
      }
      out.push({ kind: 'hunk', oldNo: '', newNo: '', text: raw });
      continue;
    }
    if (!inHunk) {
      if (raw.startsWith('diff --git') || raw.startsWith('index ') || raw.startsWith('--- ') || raw.startsWith('+++ ')) {
        continue;
      }
      out.push({ kind: 'meta', oldNo: '', newNo: '', text: raw });
      continue;
    }
    if (raw.startsWith('+')) {
      out.push({ kind: 'add', oldNo: '', newNo: newLn, text: raw.slice(1) });
      newLn += 1;
    } else if (raw.startsWith('-')) {
      out.push({ kind: 'del', oldNo: oldLn, newNo: '', text: raw.slice(1) });
      oldLn += 1;
    } else if (raw.startsWith('\\')) {
      out.push({ kind: 'meta', oldNo: '', newNo: '', text: raw });
    } else {
      out.push({ kind: 'ctx', oldNo: oldLn, newNo: newLn, text: raw.startsWith(' ') ? raw.slice(1) : raw });
      oldLn += 1;
      newLn += 1;
    }
  }
  return out;
}

export function heatLevel(n, max) {
  if (!n || n <= 0) return 0;
  if (max <= 1) return 4;
  const r = n / max;
  if (r <= 0.25) return 1;
  if (r <= 0.5) return 2;
  if (r <= 0.75) return 3;
  return 4;
}
