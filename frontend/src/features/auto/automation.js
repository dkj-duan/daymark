const today = "date('now','localtime')";
export const templates = [
  {
    name: '今日待办',
    category: '日常',
    icon: 'todo',
    title: '读取未完成待办',
    goal: '按优先级列出逾期和今天到期的待办',
    schedule: { kind: 'daily', time: '09:00' },
    sql: "SELECT title AS 事项, datetime(due_at/1000,'unixepoch','localtime') AS 截止时间, priority AS 优先级 FROM todos WHERE done=0 AND due_at>0 AND date(due_at/1000,'unixepoch','localtime') <= " + today + " ORDER BY priority DESC, due_at LIMIT 80",
  },
  {
    name: '下班小结',
    category: '日常',
    icon: 'report',
    title: '读取今日记录',
    goal: '从今天的工作记录生成简洁日报',
    schedule: { kind: 'weekdays', time: '18:00' },
    sql: "SELECT title, content FROM report_entries WHERE day=" + today + " ORDER BY id DESC LIMIT 80",
    prompt: '按已完成、进行中、需协助三节写简洁日报。合并重复工作，不推断未记录的成果。',
  },
  {
    name: '每周复盘',
    category: '日常',
    icon: 'calendar',
    title: '读取七天记录',
    goal: '每周五整理近七天记录，归纳成果和风险',
    schedule: { kind: 'weekly', day: 4, time: '17:30' },
    sql: "SELECT day, title, content FROM report_entries WHERE day BETWEEN date('now','localtime','-6 days') AND " + today + " ORDER BY day DESC, id DESC LIMIT 150",
    prompt: '整理最近七天的工作，按主题归纳成果、风险和下一步。引用日期和具体记录，缺少依据的内容请省略。',
  },
  {
    name: '热榜精选',
    category: '研发',
    icon: 'fire',
    title: 'GitHub 热榜',
    goal: '每天抓取今日 GitHub 热榜，AI 精选 5 个值得关注的项目存入收件箱',
    schedule: { kind: 'daily', time: '09:30' },
    customGraph: {
      nodes: [
        { id: 'fetch', title: '今日 GitHub 热榜', type: 'local_fetch', x: 224, y: 72,
          params: { source: 'trending', skip_empty: 'skip', max_chars: 14000 } },
        { id: 'pick', title: 'AI 挑出 Top 5', type: 'ai_generate', x: 504, y: 72,
          params: { prompt: '从今日热榜中挑选最值得关注的 5 个项目，每个用 1 句话说明核心用途与亮点。' } },
        { id: 'save', title: '写入收件箱', type: 'write_inbox', x: 784, y: 72,
          params: { title: 'GitHub 热榜精选 · {{today}}' } },
      ],
      edges: [
        { id: 'e1', from: 'fetch', to: 'pick' },
        { id: 'e2', from: 'pick', to: 'save' },
      ],
    },
  },
  {
    name: '站点故障诊断',
    category: '运维',
    icon: 'alert',
    title: '事件触发诊断',
    goal: '站点监控发生故障时自动梳理告警上下文并推送诊断建议',
    schedule: { kind: 'event', event: 'monitor.down', match: '', cooldown_sec: 120 },
    customGraph: {
      nodes: [
        { id: 'fetch', title: '读取站点监控状态', type: 'local_fetch', x: 224, y: 72,
          params: { source: 'monitors', max_chars: 8000 } },
        { id: 'ai', title: 'AI 排查建议', type: 'ai_generate', x: 504, y: 72,
          params: { prompt: '结合事件载荷 {{event}} 与当前站点监控状态，列出故障站点、最可能原因与前 3 条排查命令。' } },
        { id: 'notify', title: '推送告警通知', type: 'notify', x: 784, y: 72,
          params: { title: '站点故障诊断 · {{today}}', content_mode: 'upstream_digest', digest_len: 260 } },
      ],
      edges: [
        { id: 'e1', from: 'fetch', to: 'ai' },
        { id: 'e2', from: 'ai', to: 'notify' },
      ],
    },
  },
  {
    name: '接口健康拨测',
    category: '运维',
    icon: 'api',
    title: 'HTTP 拨测',
    goal: '按 Cron 定时请求核心接口，异常时自动发送通知',
    schedule: { kind: 'cron', expr: '*/15 * * * *' },
    customGraph: {
      nodes: [
        { id: 'probe', title: '请求健康检查接口', type: 'http_fetch', x: 224, y: 72,
          params: { method: 'GET', url: 'https://httpbin.org/status/200', timeout_sec: 10, max_chars: 4000 } },
        { id: 'check', title: '检查状态码', type: 'condition', x: 504, y: 72,
          params: { judge_mode: 'rule', operator: 'contains', value: 'HTTP 200' } },
        { id: 'alert', title: '异常告警通知', type: 'notify', x: 784, y: 120,
          params: { title: '接口拨测异常', content_mode: 'upstream_digest', digest_len: 200 } },
      ],
      edges: [
        { id: 'e1', from: 'probe', to: 'check' },
        { id: 'e2', from: 'check', to: 'alert', branch: 'no' },
      ],
    },
  },
  {
    name: '服务器巡检',
    category: '运维',
    icon: 'ssh',
    title: 'SSH 远端巡检',
    goal: '连接指定服务器执行只读巡检命令，AI 汇总负载、磁盘与内存健康摘要',
    schedule: { kind: 'daily', time: '08:30' },
    customGraph: {
      nodes: [
        { id: 'ssh', title: '采集负载与磁盘', type: 'ssh_exec', x: 224, y: 72,
          params: { host_id: '', command: 'uptime && df -h / && free -h', timeout_sec: 20, max_chars: 8000 } },
        { id: 'ai', title: 'AI 健康摘要', type: 'ai_generate', x: 504, y: 72,
          params: { prompt: '根据服务器采集的负载、磁盘、内存信息给出简短健康评估，标出超过 80% 的风险项。' } },
      ],
      edges: [{ id: 'e1', from: 'ssh', to: 'ai' }],
    },
  },
  {
    name: '任务统计',
    category: '效率',
    icon: 'chart',
    title: '汇总待办状态',
    goal: '按优先级统计完成量和未完成量',
    schedule: { kind: 'weekdays', time: '17:00' },
    sql: 'SELECT CASE priority WHEN 2 THEN \'高\' WHEN 1 THEN \'中\' ELSE \'低\' END AS 优先级, SUM(done) AS 已完成, COUNT(*)-SUM(done) AS 未完成 FROM todos GROUP BY priority ORDER BY priority DESC',
  },
];

export function templateTask(t) {
  if (t.customGraph) {
    return {
      name: t.name,
      goal: t.goal,
      enabled: false,
      schedule: t.schedule,
      graph: JSON.parse(JSON.stringify(t.customGraph)),
    };
  }
  const nodes = [{ id: 'source', title: t.title, type: 'local_fetch', x: 224, y: 72,
    params: { source: 'sqlite', sql: t.sql, skip_empty: 'skip', max_chars: 16000 } }];
  if (t.prompt) nodes.push({ id: 'summary', title: t.name, type: 'ai_generate', x: 504, y: 72,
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
  if (!task.enabled || ['chain', 'event', 'webhook', 'cron'].includes(s.kind)) return null;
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
  const kind = task.schedule?.kind;
  if (kind === 'chain') return '上游成功后触发';
  if (kind === 'event') return '事件监听触发';
  if (kind === 'webhook') return task.schedule?.has_token ? 'Webhook 触发（等待调用）' : 'Webhook（待生成地址）';
  if (kind === 'cron') return 'Cron：' + (task.schedule?.expr || '* * * * *');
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
