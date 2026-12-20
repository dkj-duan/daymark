const today = "date('now','localtime')";
export const templates = [
  { name: '今日待办', title: '读取未完成待办', goal: '按优先级列出逾期和今天到期的待办',
    schedule: { kind: 'daily', time: '09:00' },
    sql: "SELECT title AS 事项, datetime(due_at/1000,'unixepoch','localtime') AS 截止时间, priority AS 优先级 FROM todos WHERE done=0 AND due_at>0 AND date(due_at/1000,'unixepoch','localtime') <= " + today + " ORDER BY priority DESC, due_at LIMIT 80" },
  { name: '下班小结', title: '读取今日记录', goal: '从今天的工作记录生成简洁日报',
    schedule: { kind: 'weekdays', time: '18:00' },
    sql: "SELECT title, content FROM report_entries WHERE day=" + today + " ORDER BY id DESC LIMIT 80",
    prompt: '按已完成、进行中、需协助三节写简洁日报。合并重复工作，不推断未记录的成果。' },
  { name: '每周复盘', title: '读取七天记录', goal: '每周五整理近七天记录，归纳成果和风险',
    schedule: { kind: 'weekly', day: 4, time: '17:30' },
    sql: "SELECT day, title, content FROM report_entries WHERE day BETWEEN date('now','localtime','-6 days') AND " + today + " ORDER BY day DESC, id DESC LIMIT 150",
    prompt: '整理最近七天的工作，按主题归纳成果、风险和下一步。引用日期和具体记录，缺少依据的内容请省略。' },
  { name: '任务统计', title: '汇总待办状态', goal: '按优先级统计完成量和未完成量',
    schedule: { kind: 'weekdays', time: '17:00' },
    sql: 'SELECT CASE priority WHEN 2 THEN \'高\' WHEN 1 THEN \'中\' ELSE \'低\' END AS 优先级, SUM(done) AS 已完成, COUNT(*)-SUM(done) AS 未完成 FROM todos GROUP BY priority ORDER BY priority DESC' },
];

export function templateTask(t) {
  const nodes = [{ id: 'source', title: t.title, type: 'local_fetch', x: 180, y: 65,
    params: { source: 'sqlite', sql: t.sql, skip_empty: 'skip', max_chars: 16000 } }];
  if (t.prompt) nodes.push({ id: 'summary', title: t.name, type: 'ai_generate', x: 470, y: 65,
    params: { prompt: t.prompt } });
  return { name: t.name, goal: t.goal, enabled: false, schedule: t.schedule,
    graph: { nodes, edges: t.prompt ? [{ id: 'link', from: 'source', to: 'summary' }] : [] } };
}

export function filteredTasks(tasks, search, filter, sort) {
  const words = search.toLowerCase().trim().split(/\s+/);
  const matches = tasks.filter(t => {
    if (filter === 'failed' && t.last_status !== 'failed') return false;
    if (filter === 'enabled' && !t.enabled) return false;
    if (filter === 'paused' && t.enabled) return false;
    const text = [t.name, t.goal, ...(t.graph?.nodes || []).map(n => n.title)].join(' ').toLowerCase();
    return words.every(word => text.includes(word));
  });
  if (sort === 'last') matches.sort((a,b) => (b.last_run || 0) - (a.last_run || 0));
  if (sort === 'recent') matches.sort((a,b) => (b.updated_at || 0) - (a.updated_at || 0));
  if (sort === 'name') matches.sort((a,b) => a.name.localeCompare(b.name, 'zh', { numeric: true }));
  return matches;
}

// 按本机日历推算时间。跨天用日历日期，避免夏令时导致时刻偏移。
export function nextDue(task, now = Date.now()) {
  const s = task.schedule || {};
  if (!task.enabled || s.kind === 'chain') return null;
  const last = task.last_run || task.lastRun || 0;
  const created = task.created_at || now;
  if (s.kind === 'interval') return (last || created) + (s.hours || 24) * 3600000;
  const date = new Date(now);
  const [h, m] = (s.time || '09:00').split(':').map(Number);
  date.setHours(h, m, 0, 0);
  for (let i = 0; i < 8; i++) {
    const day = (date.getDay() + 6) % 7;
    if ((s.kind !== 'weekly' || day === (s.day ?? 0)) && (s.kind !== 'weekdays' || day < 5)
      && date.getTime() >= created && date.getTime() > last) return date.getTime();
    date.setDate(date.getDate() + 1);
  }
  return null;
}

export function dueLabel(task, now = Date.now()) {
  if (!task.enabled) return '仅手动运行';
  if (task.schedule?.kind === 'chain') return '上游成功后触发';
  const time = nextDue(task, now);
  if (!time) return '待确认时间';
  if (time <= now) return '已到计划时间';
  const date = new Date(time);
  const pad = n => String(n).padStart(2, '0');
  const day = date.toDateString() === new Date(now).toDateString() ? '今天' : (date.getMonth()+1) + '月' + date.getDate() + '日';
  return '下次 ' + day + ' ' + pad(date.getHours()) + ':' + pad(date.getMinutes());
}

export function changes(before, after) {
  const old = new Map(before.nodes.map(node => [node.id, node]));
  const incoming = (graph, id) => graph.edges.filter(e => e.to === id).map(e => [e.from, e.branch || '']);
  const result = after.nodes.map(node => {
    const prev = old.get(node.id);
    old.delete(node.id);
    const fields = Object.keys({ ...prev?.params, ...node.params }).filter(k => prev?.params?.[k] !== node.params[k]);
    const rewired = JSON.stringify(incoming(before, node.id)) !== JSON.stringify(incoming(after, node.id));
    const changed = prev && (fields.length || prev.type !== node.type || prev.title !== node.title || rewired);
    return { node, prev, fields, rewired, label: !prev ? '新增' : changed ? '修改' : '保留' };
  });
  for (const node of old.values()) result.push({ node, label: '删除' });
  return result;
}

// 只识别明确的频率和时间。推断结果仅供审核，绝不自行启用调度。
export function scheduleHint(text) {
  if (/不(?:要|用|再)?(?:自动|定时|每)|仅手动/.test(text)) return null;
  const interval = text.match(/每(?:隔)?\s*(\d{1,2})\s*(?:个)?小时/);
  if (interval && +interval[1] >= 1 && +interval[1] <= 72) {
    return { kind: 'interval', hours: +interval[1] };
  }
  const normalized = text.replace(/\s+/g, '').replace(/(?<!周|星期)[零一二两三四五六七八九十]+(?=[点时])/g, value => {
    const digit = c => '零一二三四五六七八九'.indexOf(c === '两' ? '二' : c);
    if (value.length === 1 && value !== '十') return String(digit(value));
    if (!/^[一二]?十[一二三四五六七八九]?$/.test(value)) return value;
    const [tens, ones] = value.split('十');
    return String((tens ? digit(tens) : 1) * 10 + (ones ? digit(ones) : 0));
  });
  const match = normalized.match(/(每周[一二三四五六日天]|每星期[一二三四五六日天]|(?:每个?)?工作日|周一[至到]周五|每天|每日|每晚|每早)[，,\s]*(早上|上午|下午|晚上|中午|晚间)?\s*(\d{1,2})(?:[:：]([0-5]\d)|[点时](半|[0-5]?\d分?)?)(?!\d)/);
  if (!match) return null;
  const [, frequency, period, h, colon, minute] = match;
  let hour = +h;
  if (hour > 23) return null;
  if (/下午|晚上|晚间|每晚/.test(period || frequency) && hour < 12) hour += 12;
  if (period === '中午' && hour > 0 && hour < 6) hour += 12;
  const m = colon || (minute === '半' ? '30' : String(parseInt(minute, 10) || 0).padStart(2, '0'));
  const time = String(hour).padStart(2, '0') + ':' + m;
  if (/工作日|^周一/.test(frequency)) return { kind: 'weekdays', time };
  if (/^每(?:周|星期)/.test(frequency)) return { kind: 'weekly', day: '一二三四五六日'.indexOf(frequency.at(-1).replace('天', '日')), time };
  return { kind: 'daily', time };
}
