/* 自动化任务的节点画布：手写 SVG 连线 + 绝对定位节点卡。
 *
 * 为什么不用 reactflow：本项目前端只收「确实需要」的依赖，而这里要的东西
 * 很有限——拖动、连线、缩放平移。手写就够，样式走 auto.css 的设计令牌
 * （--card / --border / --tone …），不引入第二套设计语言。
 *
 * 交互约定：
 *   · 拖节点卡空白处移动节点；拖画布空白处平移；滚轮缩放（向光标中心）
 *   · **点一下节点卡（没拖动）= 打开编辑弹窗**（onOpenNode）；拖动超过 4px
 *     判定为移动、不触发弹窗——port / 删除叉上的 mousedown 已 stopPropagation
 *   · 指针在节点卡的可滚动正文上时，滚轮先滚卡片（滚到边界才交给画布缩放）
 *   · 点节点右侧圆点 → 再点另一个节点左侧圆点 = 连线（点两次，比拖拽稳）
 *   · 连线中点的小 × 删除该连线；节点卡右上角 × 删除节点
 *   · 客户端就拦掉成环与重复连线，不用等后端报错
 *
 * 节点卡高度**按内容实测**（useLayoutEffect 量 offsetHeight），连线锚点、
 * 画布边界都用实测高度——卡片正文完整展示（不截断，超高内部滚动），
 * 端口仍然钉在卡片垂直中点。
 */
import {
  useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState,
} from 'react';
import {
  CheckCircleFilled,
  CloseCircleFilled,
  CloseOutlined,
  CodeOutlined,
  DatabaseOutlined,
  FunctionOutlined,
  PlusOutlined,
  ThunderboltOutlined,
} from '@ant-design/icons';

const NODE_W = 216;
const NODE_MIN_H = 96;          // 量到高度前的兜底，也是最矮的卡
const DETAIL_MAX_H = 300;       // 正文内部滚动上限，防一张卡占满画布
const MIN_ZOOM = 0.45;
const MAX_ZOOM = 1.8;

const ICONS = {
  database: <DatabaseOutlined />,
  sparkles: <ThunderboltOutlined />,
  terminal: <CodeOutlined />,
  function: <FunctionOutlined />,
};

const TONE = {
  cyan: 'var(--cyan)',
  purple: 'var(--purple)',
  blue: 'var(--primary)',
  green: 'var(--green)',
  orange: 'var(--orange)',
};

const STATUS_COLOR = {
  running: 'var(--primary)',
  ok: 'var(--green)',
  failed: 'var(--red)',
};

/** 节点卡上显示的一行摘要——让人不点开也知道这步在干什么。 */
export function nodeSummary(node) {
  return nodeDetail(node).main.replace(/\s+/g, ' ').trim();
}

/**
 * 卡片正文（完整信息）：main = 主内容不截断，meta = 参数脚注行。
 * 与检查器字段一一对应——卡片上看得全，不用点开也知道超时/截断是多少。
 */
export function nodeDetail(node) {
  const p = node.params || {};
  const clip = p.max_chars ? `截断 ${p.max_chars} 字` : '';
  if (node.type === 'local_fetch') {
    if (p.source === 'sqlite') {
      return {
        main: p.sql || '未填写 SQL',
        meta: p.sql ? [clip] : [],
        mono: !!p.sql,
      };
    }
    if (p.source === 'file') {
      return { main: p.path || '未填写文件路径', meta: p.path ? [clip] : [] };
    }
    return {
      main: p.path || '未填写仓库路径',
      meta: [p.since, p.author ? `作者 ${p.author}` : '', clip]
        .filter(Boolean),
    };
  }
  if (node.type === 'ai_generate') {
    return {
      main: p.prompt || '未填写生成要求',
      meta: p.prompt && p.max_chars ? [`输出上限 ${p.max_chars} 字`] : [],
    };
  }
  if (node.type === 'shell_run') {
    return {
      main: p.command || '未填写命令',
      meta: [p.cwd || '本项目目录', `超时 ${p.timeout_sec ?? 30}s`, clip]
        .filter(Boolean),
      mono: !!p.command,
    };
  }
  if (node.type === 'script_run') {
    const lang = p.language === 'javascript' ? 'JavaScript' : 'Python';
    return {
      main: p.script || '未填写脚本',
      meta: [lang, p.cwd || '本项目目录', `超时 ${p.timeout_sec ?? 30}s`, clip]
        .filter(Boolean),
      mono: !!p.script,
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
}) {
  const wrapRef = useRef(null);
  const dragRef = useRef(null);
  const nodeRefs = useRef(new Map());
  const heightsRef = useRef({});
  const [heights, setHeights] = useState({});
  const [view, setView] = useState({ x: 28, y: 20, k: 1 });
  const [pending, setPending] = useState(null);
  const [hint, setHint] = useState('');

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
      const k = drag.k || 1;
      onChange(
        nodes.map((n) =>
          n.id === drag.id
            ? { ...n, x: Math.round(drag.ox + dx / k), y: Math.round(drag.oy + dy / k) }
            : n,
        ),
        edges,
      );
    }
    function onUp() {
      const drag = dragRef.current;
      dragRef.current = null;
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
  // 指针落在「可滚动的节点正文」上时先让卡片滚（到边界再交给画布缩放）。
  useEffect(() => {
    const el = wrapRef.current;
    if (!el) return undefined;
    function onWheel(event) {
      const detail = event.target && event.target.closest
        ? event.target.closest('.auto-node-detail')
        : null;
      if (detail && detail.scrollHeight > detail.clientHeight + 1) {
        const atTop = detail.scrollTop <= 0 && event.deltaY < 0;
        const atBottom = detail.scrollTop + detail.clientHeight
          >= detail.scrollHeight - 1 && event.deltaY > 0;
        if (!atTop && !atBottom) return;   // 卡片还有滚动余量，别抢它的轮子
      }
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
        flash('已取消连线');
      } else {
        tryConnect(pending, node.id);
      }
      return;
    }
    onSelect(node.id);
    dragRef.current = {
      kind: 'node', id: node.id, sx: event.clientX, sy: event.clientY,
      ox: node.x || 0, oy: node.y || 0, k: view.k, moved: false,
    };
  }

  function startPan(event) {
    if (event.button !== 0) return;
    if (event.target !== event.currentTarget && event.target.dataset?.pan !== '1') return;
    setPending(null);
    onSelect(null);
    dragRef.current = {
      kind: 'pan', sx: event.clientX, sy: event.clientY, ox: view.x, oy: view.y,
    };
  }

  function pickOutput(event, node) {
    event.stopPropagation();
    setPending(node.id);
    flash('再点目标节点（卡片或左侧圆点）完成连线');
  }

  /** 连线公共校验：去重 + 拦成环；都过了才落边。 */
  function tryConnect(fromId, toId) {
    if (edges.some((e) => e.from === fromId && e.to === toId)) {
      flash('这两步已经连过了');
      setPending(null);
      return;
    }
    if (reaches(edges, toId, fromId)) {
      flash('这条连线会让流程成环，已阻止');
      setPending(null);
      return;
    }
    onChange(nodes, [...edges, { id: `e${Date.now()}`, from: fromId, to: toId }]);
    setPending(null);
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
      return;
    }
    tryConnect(pending, node.id);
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
      x: 60 + column * 280,
      y: 70 + row * 170,
      params: Object.fromEntries(
        (spec.fields || []).map((f) => [f.key, f.default ?? (f.type === 'number' ? 0 : '')]),
      ),
    };
    onChange([...nodes, node], edges);
    onSelect(node.id);
  }

  const center = (node) => {
    const h = heightOf(node);
    return {
      inX: node.x || 0,
      inY: (node.y || 0) + h / 2,
      outX: (node.x || 0) + NODE_W,
      outY: (node.y || 0) + h / 2,
    };
  };

  const byId = Object.fromEntries(nodes.map((n) => [n.id, n]));

  return (
    <div
      ref={wrapRef}
      className="auto-canvas"
      onMouseDown={startPan}
      data-pan="1"
      style={{
        backgroundImage:
          'radial-gradient(circle, var(--soft-border) 1px, transparent 1px)',
        backgroundSize: `${24 * view.k}px ${24 * view.k}px`,
        backgroundPosition: `${view.x}px ${view.y}px`,
      }}
    >
      <div className="auto-toolbar">
        {(types || []).map((t) => (
          <button
            key={t.type}
            type="button"
            className="auto-add-btn"
            title={t.desc}
            onMouseDown={(e) => e.stopPropagation()}
            onClick={() => addNode(t.type)}
          >
            <PlusOutlined className="auto-add-ico" />
            {t.label}
          </button>
        ))}
      </div>

      <div className="auto-zoom">
        <button
          type="button"
          className="auto-zoom-btn"
          onMouseDown={(e) => e.stopPropagation()}
          onClick={() => setView((v) => ({ ...v, k: Math.max(MIN_ZOOM, v.k * 0.89) }))}
          title="缩小"
        >
          −
        </button>
        <span className="auto-zoom-val">{Math.round(view.k * 100)}%</span>
        <button
          type="button"
          className="auto-zoom-btn"
          onMouseDown={(e) => e.stopPropagation()}
          onClick={() => setView((v) => ({ ...v, k: Math.min(MAX_ZOOM, v.k * 1.12) }))}
          title="放大"
        >
          +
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
        <div className="auto-empty">
          <div>画布还是空的</div>
          <div className="auto-empty-sub">
            用上面一句话生成流程，或点左上角按钮手动加节点；点节点卡打开编辑
          </div>
        </div>
      )}

      <div
        style={{
          position: 'absolute', left: 0, top: 0,
          width: bounds.w, height: bounds.h,
          transform: `translate(${view.x}px, ${view.y}px) scale(${view.k})`,
          transformOrigin: '0 0',
        }}
      >
        <svg
          width={bounds.w}
          height={bounds.h}
          style={{ position: 'absolute', left: 0, top: 0, pointerEvents: 'none' }}
        >
          {edges.map((edge) => {
            const a = byId[edge.from];
            const b = byId[edge.to];
            if (!a || !b) return null;
            const p1 = center(a);
            const p2 = center(b);
            const mid = (p1.outX + p2.inX) / 2;
            const d = `M ${p1.outX} ${p1.outY} C ${mid} ${p1.outY}, ${mid} ${p2.inY}, ${p2.inX} ${p2.inY}`;
            const mx = (p1.outX + p2.inX) / 2;
            const my = (p1.outY + p2.inY) / 2;
            // 目标节点正在跑 = 流向它的线做「推进」动画；两端跑完 = 线转绿
            const toStatus = statusById?.[edge.to];
            const lineClass = toStatus === 'running' ? ' auto-edge-live'
              : toStatus === 'ok' ? ' auto-edge-done' : '';
            return (
              <g key={edge.id}>
                <path
                  className={`auto-edge-line${lineClass}`}
                  d={d}
                  fill="none"
                  strokeWidth={1.6}
                  markerEnd="url(#autoArrow)"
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
          </defs>
        </svg>

        {nodes.map((node) => {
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
                  style={{ maxHeight: DETAIL_MAX_H }}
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
              {spec.outputs > 0 && (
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
