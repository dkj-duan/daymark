/* 自动化任务的节点画布：手写 SVG 连线 + 绝对定位节点卡。
 *
 * 为什么不用 reactflow：本项目前端只收「确实需要」的依赖，而这里要的东西
 * 很有限——拖动、连线、缩放平移。手写就够，样式走 auto.css 的设计令牌
 * （--card / --border / --tone …），不引入第二套设计语言。
 *
 * 交互约定：
 *   · 拖节点卡空白处移动节点；拖画布空白处平移；滚轮缩放（向光标中心）
 *   · **点一下节点卡（没拖动）= 选中并打开右侧检查器**（onOpenNode）；拖动
 *     超过 4px 判定为移动、不触发——port / 删除叉上的 mousedown 已 stopPropagation
 *   · 指针在节点卡的可滚动正文上时，滚轮先滚卡片（滚到边界才交给画布缩放）
 *   · 点节点右侧圆点 → 再点另一个节点左侧圆点 = 连线（点两次，比拖拽稳）
 *   · 连线中点的小 × 删除该连线；节点卡右上角 × 删除节点
 *   · 客户端就拦掉成环与重复连线，不用等后端报错
 *
 * 节点卡高度**按内容实测**（useLayoutEffect 量 offsetHeight），连线锚点、
 * 画布边界都用实测高度——卡片正文是**摘要**（最多 3 行截断，meta 只放
 * 非默认参数），全文悬停 title 或开右侧检查器看；正文不内部滚动，滚轮
 * 在任何卡上都直接缩放画布。拖动画布 / 拖节点时（is-dragging）正文淡出，
 * 只剩卡片骨架跟着走，几何尺寸不变、连线锚点不跳。
 */
import {
  useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState,
} from 'react';
import {
  AimOutlined,
  ApiOutlined,
  AppstoreOutlined,
  BellOutlined,
  CheckCircleFilled,
  CheckSquareOutlined,
  CloseCircleFilled,
  CloseOutlined,
  CodeOutlined,
  CompressOutlined,
  DatabaseOutlined,
  FileTextOutlined,
  FilterOutlined,
  FunctionOutlined,
  InboxOutlined,
  MinusOutlined,
  NodeIndexOutlined,
  PlusOutlined,
  RobotOutlined,
  SaveOutlined,
  ThunderboltOutlined,
} from '@ant-design/icons';

const NODE_W = 216;
const NODE_MIN_H = 96;          // 量到高度前的兜底，也是最矮的卡
const MIN_ZOOM = 0.45;
const MAX_ZOOM = 1.8;

const ICONS = {
  database: <DatabaseOutlined />,
  sparkles: <RobotOutlined />,
  terminal: <CodeOutlined />,
  function: <FunctionOutlined />,
  branch: <NodeIndexOutlined />,
  api: <ApiOutlined />,
  save: <SaveOutlined />,
  bell: <BellOutlined />,
  check: <CheckSquareOutlined />,
  note: <FileTextOutlined />,
  inbox: <InboxOutlined />,
  filter: <FilterOutlined />,
  batch: <AppstoreOutlined />,
};

const TONE = {
  cyan: 'var(--cyan)',
  purple: 'var(--purple)',
  blue: 'var(--primary)',
  gold: 'var(--gold)',
  pink: 'var(--pink)',
  green: 'var(--green)',
  orange: 'var(--orange)',
};

const STATUS_COLOR = {
  running: 'var(--primary)',
  ok: 'var(--green)',
  failed: 'var(--red)',
};

/** 卡片正文摘要：main 最多 3 行（CSS 截断，悬停 title 看全文）。
 *  meta 只放**非默认**的关键参数——整段 SQL/脚本怼在卡上、默认值刷屏
 *  是「参数很乱」的根源；全文与完整参数在右侧检查器里看。 */
export function nodeDetail(node) {
  const p = node.params || {};
  const oneLine = (text) => String(text || '').replace(/\s+/g, ' ').trim();
  const clip = p.max_chars && p.max_chars !== 8000 ? `截断 ${p.max_chars} 字` : '';
  const timeout = p.timeout_sec && p.timeout_sec !== 30 ? `超时 ${p.timeout_sec}s` : '';
  const cwd = p.cwd ? oneLine(p.cwd) : '';
  if (node.type === 'local_fetch') {
    const presetLabels = {
      todos: '未完成待办',
      inbox: '待处理收件箱',
      monitors: '站点监控与异常',
      memory: `屏幕活动（偏移 ${p.day_offset ?? 0} 天）`,
      trending: 'GitHub 热榜今日榜单',
    };
    if (presetLabels[p.source]) {
      return { main: presetLabels[p.source], meta: [clip].filter(Boolean) };
    }
    if (p.source === 'sqlite') {
      return { main: String(p.sql || '').trim() || '未填写 SQL',
               meta: [clip].filter(Boolean), mono: true };
    }
    if (p.source === 'file') {
      return { main: oneLine(p.path) || '未填写文件路径',
               meta: [clip].filter(Boolean) };
    }
    return {
      main: oneLine(p.path) || '未填写仓库路径',
      meta: [p.since ? `近 ${p.since}` : '', p.author ? `作者 ${p.author}` : '', clip]
        .filter(Boolean),
    };
  }
  if (node.type === 'ai_generate') {
    return {
      main: oneLine(p.prompt) || '未填写生成要求',
      meta: [
        p.max_chars && p.max_chars !== 6000 ? `输出上限 ${p.max_chars} 字` : '',
        p.memory === 'last' ? '参考上次产出' : '',
      ].filter(Boolean),
    };
  }
  if (node.type === 'condition') {
    if (p.judge_mode === 'rule') {
      const ruleText = [p.operator || 'not_empty', p.field_path, p.value].filter(Boolean).join(' ');
      return { main: ruleText, meta: ['规则判断', '零 Token'], mono: true };
    }
    return { main: oneLine(p.criteria) || '未填写判断标准', meta: ['AI 判断'] };
  }
  if (node.type === 'transform') {
    const modeLabel = {
      template: '模板拼装', json_extract: 'JSON 提取', regex_extract: '正则提取',
      filter_lines: '行过滤', count_lines: '行数统计', strip_html: 'HTML 去标签', pretty_json: 'JSON 美化',
    }[p.mode || 'template'] || p.mode;
    return { main: oneLine(p.expression) || modeLabel, meta: [modeLabel, '零 Token'], mono: p.mode !== 'template' };
  }
  if (node.type === 'foreach') {
    const actLabel = {
      template: '模板', create_todo: '建待办', write_inbox: '存收件箱',
      http_get: 'HTTP GET', ai_each: '逐条 AI',
    }[p.action || 'template'] || p.action;
    return {
      main: oneLine(p.template) || '{{item}}',
      meta: [p.split_mode === 'json_array' ? 'JSON 数组' : '按行', actLabel, `上限 ${p.max_items || 10}`],
    };
  }
  if (node.type === 'create_todo') {
    return { main: oneLine(p.title) || '取上游首行作为待办标题', meta: [p.due_days ? `+${p.due_days} 天` : '今天截止'] };
  }
  if (node.type === 'append_note') {
    return { main: oneLine(p.title) || '自动化 · 当天日期', meta: [p.mode === 'append' ? '追加' : '新建'] };
  }
  if (node.type === 'write_inbox') {
    return { main: oneLine(p.title) || '取上游首行作为标题', meta: ['统一收件箱'] };
  }
  if (node.type === 'http_fetch') {
    return {
      main: oneLine(p.url) || '未填写地址',
      meta: [p.method && p.method !== 'GET' ? p.method : '',
             p.timeout_sec && p.timeout_sec !== 15 ? `超时 ${p.timeout_sec}s` : '',
             clip].filter(Boolean),
      mono: true,
    };
  }
  if (node.type === 'save_file') {
    return {
      main: oneLine(p.path) || '未填写文件路径',
      meta: [p.write_mode === 'append' ? '追加' : '覆盖',
             p.content_mode === 'fixed' ? '自定义内容' : '上游产出'].filter(Boolean),
    };
  }
  if (node.type === 'notify') {
    return {
      main: p.content_mode === 'fixed'
        ? (oneLine(p.content) || '未填写通知内容')
        : '发送上游产出摘要',
      meta: [p.title ? `标题：${oneLine(p.title)}` : ''].filter(Boolean),
    };
  }
  if (node.type === 'shell_run') {
    return {
      main: oneLine(p.command) || '未填写命令',
      meta: [cwd, timeout, clip].filter(Boolean),
      mono: true,
    };
  }
  if (node.type === 'script_run') {
    // 只露第一行有效代码（跳过注释与空行），整段脚本进检查器看
    const first = String(p.script || '').split('\n').map((l) => l.trim())
      .find((l) => l && !l.startsWith('#')) || '';
    return {
      main: first || (p.script ? '（脚本已填写）' : '未填写脚本'),
      meta: [p.language === 'javascript' ? 'JavaScript' : 'Python',
             cwd, timeout, clip].filter(Boolean),
      mono: true,
    };
  }
  return { main: '', meta: [] };
}

/** 判断 from 能否顺着边走到 target——用来在客户端拦掉成环。 */
function reaches(edges, from, target, seen = new Set()) {
  if (from === target) return true;
  if (seen.has(from)) return false;
  seen.add(from);
  return edges
    .filter((e) => e.from === from)
    .some((e) => reaches(edges, e.to, target, seen));
}

export default function AutoCanvas({
  nodes,
  edges,
  types,
  onChange,
  onSelect,
  onOpenNode,
  selectedId,
  statusById,
  onDraggingChange,
  onBlankPress,
}) {
  const wrapRef = useRef(null);
  const dragRef = useRef(null);
  const nodeRefs = useRef(new Map());
  const heightsRef = useRef({});
  const [heights, setHeights] = useState({});
  const [view, setView] = useState({ x: 28, y: 20, k: 1 });
  const [pending, setPending] = useState(null);
  const [pendingBranch, setPendingBranch] = useState('');
  const [dragging, setDragging] = useState(false);
  const [hint, setHint] = useState('');
  /* 焦点跟随：执行时把正在跑的节点平移到视野正中（缩放不动）。
     开关持久化在 localStorage，默认开。三条例外让画布不乱跳：
     ① 节点整个已经在视野里 → 不动；
     ② 用户正在拖（平移 / 拖节点）→ 暂停跟随，手动的优先；
     ③ 只有程序化移动才挂 transition——手动平移时若带着过渡，画布会跟在
        鼠标后面（所以 startPan / startNodeDrag 里要把 glide 立刻摘掉）。 */
  const [follow, setFollow] = useState(
    () => localStorage.getItem('vigil_auto_follow') !== '0');
  const [glide, setGlide] = useState(false);
  const glideTimer = useRef(0);

  const runningId = useMemo(() => {
    const byId = statusById || {};
    const hit = nodes.find((n) => byId[n.id] === 'running');
    return hit ? hit.id : '';
  }, [nodes, statusById]);

  useEffect(() => {
    if (!follow || dragging || !runningId) return;
    const el = wrapRef.current;
    const node = nodes.find((n) => n.id === runningId);
    if (!el || !node) return;
    const rect = el.getBoundingClientRect();
    const k = view.k;
    const w = NODE_W * k;
    const h = (heightsRef.current[runningId] || NODE_MIN_H) * k;
    const sx = view.x + (node.x || 0) * k;
    const sy = view.y + (node.y || 0) * k;
    const margin = 24;      // 只防「贴边被裁」：整卡可见就不动（刚点过「适应」不该被拉回正中）
    if (sx >= margin && sy >= margin
      && sx + w <= rect.width - margin && sy + h <= rect.height - margin) return;
    setGlide(true);
    setView((v) => ({
      ...v,
      x: (rect.width - w) / 2 - (node.x || 0) * v.k,
      y: (rect.height - h) / 2 - (node.y || 0) * v.k,
    }));
    clearTimeout(glideTimer.current);
    glideTimer.current = setTimeout(() => setGlide(false), 380);
  }, [runningId, follow, dragging, nodes, view]);

  useEffect(() => () => clearTimeout(glideTimer.current), []);

  // 拖动状态上抛（右侧检查器拖动期间隐藏）——在事件回调里同步调，
  // 不走 effect：慢一帧就会让面板闪现
  const onDraggingChangeRef = useRef(onDraggingChange);
  onDraggingChangeRef.current = onDraggingChange;
  // 点到画布空白处（含平移起手）：上抛给页面收起悬浮层，规则同上走 ref
  const onBlankPressRef = useRef(onBlankPress);
  onBlankPressRef.current = onBlankPress;

  const specOf = useCallback(
    (key) => (types || []).find((t) => t.type === key) || {},
    [types],
  );

  const heightOf = useCallback(
    (node) => heights[node.id] || NODE_MIN_H,
    [heights],
  );

  // 实测卡片高度：正文完整展示后卡有高有矮，连线锚点必须跟着走。
  // 卡片本体不写死 height（内容自然撑开），量的是卡的 offsetHeight；
  // 只在高度真的变了才 setState，拖动时每帧测量但不触发多余渲染。
  useLayoutEffect(() => {
    const next = {};
    nodes.forEach((node) => {
      const el = nodeRefs.current.get(node.id);
      if (el) next[node.id] = Math.max(NODE_MIN_H, el.offsetHeight);
    });
    const prev = heightsRef.current;
    const same = Object.keys(next).length === Object.keys(prev).length
      && Object.keys(next).every((k) => prev[k] === next[k]);
    if (!same) {
      heightsRef.current = next;
      setHeights(next);
    }
  }, [nodes]);

  const bounds = useMemo(() => {
    if (!nodes.length) return { w: 960, h: 520 };
    const maxX = Math.max(...nodes.map((n) => (n.x || 0) + NODE_W)) + 240;
    const maxY = Math.max(
      ...nodes.map((n) => (n.y || 0) + heightOf(n)),
    ) + 200;
    return { w: Math.max(960, maxX), h: Math.max(520, maxY) };
  }, [nodes, heightOf]);

  // 拖动：节点移动 / 画布平移共用一条 window 监听；
  // 抬手时若节点位移 < 4px 视为「点了一下」→ 打开编辑弹窗
  useEffect(() => {
    function onMove(event) {
      const drag = dragRef.current;
      if (!drag) return;
      const dx = event.clientX - drag.sx;
      const dy = event.clientY - drag.sy;
      if (drag.kind === 'pan') {
        setView((v) => ({ ...v, x: drag.ox + dx, y: drag.oy + dy }));
        return;
      }
      if (!drag.moved && (Math.abs(dx) > 4 || Math.abs(dy) > 4)) {
        drag.moved = true;
      }
      if (!drag.moved) return;
      const k = drag.k || 1;
      onChange(
        nodes.map((n) =>
          n.id === drag.id
            ? { ...n, x: Math.round(drag.ox + dx / k), y: Math.round(drag.oy + dy / k) }
            : n,
        ),
        edges, 'move-' + drag.id,
      );
    }
    function onUp() {
      const drag = dragRef.current;
      dragRef.current = null;
      setDragging(false);
      onDraggingChangeRef.current?.(false);
      if (drag && drag.kind === 'node' && !drag.moved) {
        const node = nodes.find((n) => n.id === drag.id);
        if (node) onOpenNode?.(node);
      }
    }
    window.addEventListener('mousemove', onMove);
    window.addEventListener('mouseup', onUp);
    return () => {
      window.removeEventListener('mousemove', onMove);
      window.removeEventListener('mouseup', onUp);
    };
  }, [nodes, edges, onChange, onOpenNode]);

  // 滚轮缩放要 preventDefault，React 的 onWheel 在部分浏览器里是被动监听。
  useEffect(() => {
    const el = wrapRef.current;
    if (!el) return undefined;
    function onWheel(event) {
      event.preventDefault();
      const rect = el.getBoundingClientRect();
      const mx = event.clientX - rect.left;
      const my = event.clientY - rect.top;
      setView((v) => {
        const next = Math.min(MAX_ZOOM, Math.max(MIN_ZOOM, v.k * (event.deltaY < 0 ? 1.12 : 0.89)));
        const ratio = next / v.k;
        return { k: next, x: mx - (mx - v.x) * ratio, y: my - (my - v.y) * ratio };
      });
    }
    el.addEventListener('wheel', onWheel, { passive: false });
    return () => el.removeEventListener('wheel', onWheel);
  }, []);

  function flash(text) {
    setHint(text);
    window.setTimeout(() => setHint(''), 2600);
  }

  function startNodeDrag(event, node) {
    if (event.button !== 0) return;
    event.stopPropagation();
    // 连线进行中：点目标节点卡片即可完成连接（不用瞄准小圆点）；
    // 点上游自己 = 取消。绝不在这里清 pending——那是「连不上」的元凶
    if (pending) {
      if (pending === node.id) {
        setPending(null);
        setPendingBranch('');
        flash('已取消连线');
      } else {
        tryConnect(pending, node.id, pendingBranch);
      }
      return;
    }
    onSelect(node.id);
    setGlide(false);        // 手动拖：过渡必须立刻摘掉，不然画布跟在鼠标后面
    dragRef.current = {
      kind: 'node', id: node.id, sx: event.clientX, sy: event.clientY,
      ox: node.x || 0, oy: node.y || 0, k: view.k, moved: false,
    };
    setDragging(true);
    onDraggingChangeRef.current?.(true);
  }

  function startPan(event) {
    if (event.button !== 0) return;
    if (event.target !== event.currentTarget && event.target.dataset?.pan !== '1') return;
    // 空白处按下＝「我要动图，不看对话了」：上抛让页面收起 AI 编排面板
    onBlankPressRef.current?.();
    setPending(null);
    setPendingBranch('');
    onSelect(null);
    setGlide(false);        // 同上：平移起手就取消程序化过渡
    dragRef.current = {
      kind: 'pan', sx: event.clientX, sy: event.clientY, ox: view.x, oy: view.y,
    };
    setDragging(true);
    onDraggingChangeRef.current?.(true);
  }

  function pickOutput(event, node, branch = '') {
    event.stopPropagation();
    setPending(node.id);
    setPendingBranch(branch);
    if (branch) {
      flash(branch === 'yes' ? '再点下游节点完成「满足」连线' : '再点下游节点完成「不满足」连线');
    } else {
      flash('再点目标节点（卡片或左侧圆点）完成连线');
    }
  }

  /** 连线公共校验：去重 + 拦成环；都过了才落边。 */
  function tryConnect(fromId, toId, branch = '') {
    if (edges.some((e) => e.from === fromId && e.to === toId
      && (e.branch || '') === (branch || ''))) {
      flash('这两步已经连过了');
      setPending(null);
      setPendingBranch('');
      return;
    }
    if (reaches(edges, toId, fromId)) {
      flash('这条连线会让流程成环，已阻止');
      setPending(null);
      setPendingBranch('');
      return;
    }
    const edge = { id: `e${Date.now()}`, from: fromId, to: toId };
    if (branch) edge.branch = branch;
    onChange(nodes, [...edges, edge]);
    setPending(null);
    setPendingBranch('');
    flash('已连接');
  }

  function pickInput(event, node) {
    event.stopPropagation();
    if (!pending) {
      flash('先点上游节点右侧的圆点');
      return;
    }
    if (pending === node.id) {
      setPending(null);
      setPendingBranch('');
      return;
    }
    tryConnect(pending, node.id, pendingBranch);
  }

  function removeNode(event, nodeId) {
    event.stopPropagation();
    onChange(
      nodes.filter((n) => n.id !== nodeId),
      edges.filter((e) => e.from !== nodeId && e.to !== nodeId),
    );
    if (selectedId === nodeId) onSelect(null);
  }

  function removeEdge(event, edgeId) {
    event.stopPropagation();
    onChange(nodes, edges.filter((e) => e.id !== edgeId));
  }

  function addNode(typeKey) {
    const spec = specOf(typeKey);
    const column = nodes.length % 3;
    const row = Math.floor(nodes.length / 3);
    const node = {
      id: `n${Date.now().toString(36)}`,
      type: typeKey,
      title: spec.label || typeKey,
      // x 从 240 起排：左上是常驻节点面板，别让新节点被压在面板底下
      x: 240 + column * 280,
      y: 70 + row * 170,
      params: Object.fromEntries(
        (spec.fields || []).map((f) => [f.key, f.default ?? (f.type === 'number' ? 0 : '')]),
      ),
    };
    onChange([...nodes, node], edges);
    onSelect(node.id);
  }

  /** 适应画布：把所有节点缩放平移到视口内（Coze 同款「fit view」）。 */
  function fitView() {
    const el = wrapRef.current;
    if (!el || !nodes.length) {
      setView({ x: 28, y: 20, k: 1 });
      return;
    }
    const rect = el.getBoundingClientRect();
    const maxX = Math.max(...nodes.map((n) => (n.x || 0) + NODE_W));
    const maxY = Math.max(...nodes.map((n) => (n.y || 0) + heightOf(n)));
    const pad = 48;
    const k = Math.min(MAX_ZOOM,
      Math.max(MIN_ZOOM,
        Math.min((rect.width - pad * 2) / (maxX + pad),
                 (rect.height - pad * 2) / (maxY + pad), 1)));
    setView({
      x: (rect.width - maxX * k) / 2,
      y: Math.max(pad, (rect.height - maxY * k) / 2),
      k,
    });
  }

  /** 出口锚点：普通节点在垂直中点；condition 双出口在 1/3（满足）与 2/3（不满足）。 */
  const outAnchor = (node, branch) => {
    const h = heightOf(node);
    const two = ((specOf(node.type).outputs) || 1) >= 2;
    if (two) {
      const y = node.y || 0;
      return branch === 'no'
        ? { x: (node.x || 0) + NODE_W, y: y + h * 0.68 }
        : { x: (node.x || 0) + NODE_W, y: y + h * 0.32 };
    }
    return { x: (node.x || 0) + NODE_W, y: (node.y || 0) + h / 2 };
  };

  const inAnchor = (node) => ({
    x: node.x || 0,
    y: (node.y || 0) + heightOf(node) / 2,
  });

  const byId = Object.fromEntries(nodes.map((n) => [n.id, n]));

  // SVG 视口必须覆盖负坐标区：节点可以拖到 y<0（容器 overflow:hidden 只裁视口，
  // 平移就能把卡看回来），但 svg 默认 overflow:hidden 且视口从 (0,0) 起，会把
  // 负坐标那半段线裁掉——看起来就是「线从半空开始、连不上」（2026-10 用户截图
  // 实锤）。viewBox 与世界坐标对齐、原点外扩到最小坐标，线在多上面都画全。
  const svgOrigin = useMemo(() => ({
    x: Math.min(0, ...nodes.map((n) => (n.x || 0))) - 160,
    y: Math.min(0, ...nodes.map((n) => (n.y || 0))) - 160,
  }), [nodes]);

  return (
    <div
      ref={wrapRef}
      className={`auto-canvas${dragging ? ' is-dragging' : ''}`}
      onMouseDown={startPan}
      data-pan="1"
      style={{
        backgroundImage:
          'radial-gradient(circle, var(--soft-border) 1px, transparent 1px)',
        backgroundSize: `${24 * view.k}px ${24 * view.k}px`,
        backgroundPosition: `${view.x}px ${view.y}px`,
      }}
    >
      <aside className="auto-palette" onMouseDown={(e) => e.stopPropagation()}>
        <div className="auto-palette-head">节点</div>
        {(types || []).map((t) => (
          <button
            key={t.type}
            type="button"
            className="auto-palette-item"
            title={t.desc}
            style={{ '--tone': TONE[t.tone] || 'var(--primary)' }}
            onClick={() => addNode(t.type)}
          >
            <span className="auto-palette-ico">{ICONS[t.icon] || <PlusOutlined />}</span>
            <span className="auto-palette-label">{t.label}</span>
            <PlusOutlined className="auto-palette-plus" />
          </button>
        ))}
        <div className="auto-palette-tip">点节点卡打开编辑 · 拖空白处平移</div>
      </aside>

      <div className="auto-zoom">
        <button
          type="button"
          className="auto-zoom-btn"
          onMouseDown={(e) => e.stopPropagation()}
          onClick={() => setView((v) => ({ ...v, k: Math.max(MIN_ZOOM, v.k * 0.89) }))}
          title="缩小"
        >
          <MinusOutlined />
        </button>
        <span className="auto-zoom-val">{Math.round(view.k * 100)}%</span>
        <button
          type="button"
          className="auto-zoom-btn"
          onMouseDown={(e) => e.stopPropagation()}
          onClick={() => setView((v) => ({ ...v, k: Math.min(MAX_ZOOM, v.k * 1.12) }))}
          title="放大"
        >
          <PlusOutlined />
        </button>
        <button
          type="button"
          className={`auto-zoom-btn auto-zoom-follow${follow ? ' on' : ''}`}
          onMouseDown={(e) => e.stopPropagation()}
          onClick={() => setFollow((f) => {
            const next = !f;
            localStorage.setItem('vigil_auto_follow', next ? '1' : '0');
            return next;
          })}
          title={follow
            ? '执行时自动把正在跑的节点移到视野正中（点击关闭跟随）'
            : '当前不会自动移动画布，点击开启「跟随执行节点」'}
        >
          <AimOutlined />
          跟随
        </button>
        <button
          type="button"
          className="auto-zoom-btn auto-zoom-fit"
          onMouseDown={(e) => e.stopPropagation()}
          onClick={fitView}
          title="把所有节点收进视野"
        >
          <CompressOutlined />
          适应
        </button>
        <button
          type="button"
          className="auto-zoom-btn auto-zoom-reset"
          onMouseDown={(e) => e.stopPropagation()}
          onClick={() => setView({ x: 28, y: 20, k: 1 })}
        >
          复位
        </button>
      </div>

      {hint && <div className="auto-hint">{hint}</div>}

      {!nodes.length && (
        <div className="auto-empty" data-pan="1">
          <div>画布还是空的</div>
          <div className="auto-empty-sub">
            用上面一句话生成流程，或点左上角按钮手动加节点；点节点卡打开编辑
          </div>
        </div>
      )}

      <div
        data-pan="1"
        className={`auto-layer${glide ? ' is-gliding' : ''}`}
        style={{
          position: 'absolute', left: 0, top: 0,
          width: bounds.w, height: bounds.h,
          transform: `translate(${view.x}px, ${view.y}px) scale(${view.k})`,
          transformOrigin: '0 0',
        }}
      >
        <svg
          width={bounds.w - svgOrigin.x}
          height={bounds.h - svgOrigin.y}
          viewBox={`${svgOrigin.x} ${svgOrigin.y} ${bounds.w - svgOrigin.x} ${bounds.h - svgOrigin.y}`}
          style={{ position: 'absolute', left: svgOrigin.x, top: svgOrigin.y,
                   overflow: 'visible', pointerEvents: 'none' }}
        >
          {edges.map((edge) => {
            const a = byId[edge.from];
            const b = byId[edge.to];
            if (!a || !b) return null;
            const p1 = outAnchor(a, edge.branch);
            const p2 = inAnchor(b);
            const mid = (p1.x + p2.x) / 2;
            const d = `M ${p1.x} ${p1.y} C ${mid} ${p1.y}, ${mid} ${p2.y}, ${p2.x} ${p2.y}`;
            const mx = (p1.x + p2.x) / 2;
            const my = (p1.y + p2.y) / 2;
            // 目标节点正在跑 = 流向它的线做「推进」动画；两端跑完 = 线转绿
            const toStatus = statusById?.[edge.to];
            const lineClass = toStatus === 'running' ? ' auto-edge-live'
              : toStatus === 'ok' ? ' auto-edge-done'
                : edge.branch === 'yes' ? ' auto-edge-yes'
                  : edge.branch === 'no' ? ' auto-edge-no' : '';
            const marker = edge.branch === 'yes' ? 'autoArrowYes'
              : edge.branch === 'no' ? 'autoArrowNo' : 'autoArrow';
            return (
              <g key={edge.id}>
                <path
                  className={`auto-edge-line${lineClass}`}
                  d={d}
                  fill="none"
                  strokeWidth={1.6}
                  markerEnd={`url(#${marker})`}
                />
                <g
                  className="auto-edge-del"
                  style={{ pointerEvents: 'all', cursor: 'pointer' }}
                  onMouseDown={(e) => e.stopPropagation()}
                  onClick={(e) => removeEdge(e, edge.id)}
                >
                  <title>点击删除这条连线</title>
                  <circle cx={mx} cy={my} r={9} />
                  <text x={mx} y={my + 3.5} textAnchor="middle" fontSize={11}>
                    ×
                  </text>
                </g>
              </g>
            );
          })}
          <defs>
            <marker
              id="autoArrow"
              viewBox="0 0 10 10"
              refX="9"
              refY="5"
              markerWidth="6"
              markerHeight="6"
              orient="auto-start-reverse"
            >
              <path d="M 0 0 L 10 5 L 0 10 z" fill="var(--text3)" />
            </marker>
            <marker
              id="autoArrowYes"
              viewBox="0 0 10 10"
              refX="9"
              refY="5"
              markerWidth="6"
              markerHeight="6"
              orient="auto-start-reverse"
            >
              <path d="M 0 0 L 10 5 L 0 10 z" fill="var(--green)" />
            </marker>
            <marker
              id="autoArrowNo"
              viewBox="0 0 10 10"
              refX="9"
              refY="5"
              markerWidth="6"
              markerHeight="6"
              orient="auto-start-reverse"
            >
              <path d="M 0 0 L 10 5 L 0 10 z" fill="var(--red)" />
            </marker>
          </defs>
        </svg>

        {nodes.map((node, index) => {
          const spec = specOf(node.type);
          const status = statusById?.[node.id];
          const selected = node.id === selectedId;
          const tone = TONE[spec.tone] || 'var(--primary)';
          const detail = nodeDetail(node);
          const h = heightOf(node);
          return (
            <div
              key={node.id}
              className={`auto-node${selected ? ' is-selected' : ''}${status ? ` st-${status}` : ''}`}
              ref={(el) => {
                if (el) nodeRefs.current.set(node.id, el);
                else nodeRefs.current.delete(node.id);
              }}
              onMouseDown={(e) => startNodeDrag(e, node)}
              style={{
                left: node.x || 0,
                top: node.y || 0,
                '--tone': tone,
                animationDelay: `${Math.min(index * 35, 420)}ms`,
              }}
            >
              <div className="auto-node-head">
                <span className="auto-node-ico">
                  {ICONS[spec.icon] || <ThunderboltOutlined />}
                </span>
                <span className="auto-node-title" title={node.title}>
                  {node.title || spec.label || node.type}
                </span>
                {status === 'running' && (
                  <span
                    className="auto-node-status"
                    title="正在执行"
                    style={{
                      background: STATUS_COLOR.running,
                      boxShadow: '0 0 0 3px var(--primary-weak)',
                    }}
                  />
                )}
                {status === 'ok' && (
                  <CheckCircleFilled className="auto-node-badge is-ok"
                    title="已完成" />
                )}
                {status === 'failed' && (
                  <CloseCircleFilled className="auto-node-badge is-failed"
                    title="执行失败" />
                )}
                <button
                  type="button"
                  className="auto-node-x"
                  onMouseDown={(e) => e.stopPropagation()}
                  onClick={(e) => removeNode(e, node.id)}
                  title="删除这个节点"
                >
                  <CloseOutlined />
                </button>
              </div>
              <div className="auto-node-body">
                <div className="auto-node-type">{spec.label || node.type}</div>
                <div
                  className={`auto-node-detail${detail.mono ? ' is-mono' : ''}`}
                  title={detail.main}
                >
                  {detail.main}
                </div>
                {detail.meta.length > 0 && (
                  <div className="auto-node-meta">
                    {detail.meta.map((m) => (
                      <span key={m}>{m}</span>
                    ))}
                  </div>
                )}
              </div>

              {spec.inputs > 0 && (
                <span
                  className={`auto-port auto-port-in${pending && pending !== node.id ? ' is-active' : ''}`}
                  style={{ top: h / 2 - 5 }}
                  onMouseDown={(e) => e.stopPropagation()}
                  onClick={(e) => pickInput(e, node)}
                  title="点这里接收上游"
                />
              )}
              {spec.outputs >= 2 ? (
                <>
                  <span
                    className={`auto-port auto-port-out is-yes${pending === node.id && pendingBranch === 'yes' ? ' is-active' : ''}`}
                    style={{ top: h * 0.32 - 5 }}
                    onMouseDown={(e) => e.stopPropagation()}
                    onClick={(e) => pickOutput(e, node, 'yes')}
                    title="满足 →"
                  >
                    <span className="auto-port-tag">满足</span>
                  </span>
                  <span
                    className={`auto-port auto-port-out is-no${pending === node.id && pendingBranch === 'no' ? ' is-active' : ''}`}
                    style={{ top: h * 0.68 - 5 }}
                    onMouseDown={(e) => e.stopPropagation()}
                    onClick={(e) => pickOutput(e, node, 'no')}
                    title="不满足 →"
                  >
                    <span className="auto-port-tag">不满足</span>
                  </span>
                </>
              ) : spec.outputs > 0 && (
                <span
                  className={`auto-port auto-port-out${pending === node.id ? ' is-active' : ''}`}
                  style={{ top: h / 2 - 5 }}
                  onMouseDown={(e) => e.stopPropagation()}
                  onClick={(e) => pickOutput(e, node)}
                  title="点这里开始连线"
                />
              )}
            </div>
          );
        })}
      </div>
    </div>
  );
}
