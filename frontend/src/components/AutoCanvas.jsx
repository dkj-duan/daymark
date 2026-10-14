/* 自动化任务的节点画布：手写 SVG 连线 + 绝对定位节点卡。
 *
 * 为什么不用 reactflow：本项目前端只收「确实需要」的依赖，而这里要的东西
 * 很有限——拖动、连线、缩放平移。手写约 300 行就够，样式还能跟主题变量
 * （--card / --border / --cyan …）完全统一，不引入第二套设计语言。
 *
 * 交互约定：
 *   · 拖节点卡空白处移动节点；拖画布空白处平移；滚轮缩放（向光标中心）
 *   · 点节点右侧圆点 → 再点另一个节点左侧圆点 = 连线（点两次，比拖拽稳）
 *   · 连线中点的小 × 删除该连线；节点卡右上角 × 删除节点
 *   · 客户端就拦掉成环与重复连线，不用等后端报错
 */
import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  CloseOutlined,
  DatabaseOutlined,
  PlusOutlined,
  ThunderboltOutlined,
} from '@ant-design/icons';

const NODE_W = 216;
const NODE_H = 96;
const MIN_ZOOM = 0.45;
const MAX_ZOOM = 1.8;

const ICONS = {
  database: <DatabaseOutlined />,
  sparkles: <ThunderboltOutlined />,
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
  const p = node.params || {};
  if (node.type === 'local_fetch') {
    if (p.source === 'sqlite') {
      return p.sql ? p.sql.replace(/\s+/g, ' ').trim() : '未填写 SQL';
    }
    if (p.source === 'file') return p.path || '未填写文件路径';
    return [p.path, p.since].filter(Boolean).join(' · ') || '未填写仓库路径';
  }
  if (node.type === 'ai_generate') {
    return p.prompt ? p.prompt.replace(/\s+/g, ' ').trim() : '未填写生成要求';
  }
  return '';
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
  selectedId,
  statusById,
}) {
  const wrapRef = useRef(null);
  const dragRef = useRef(null);
  const [view, setView] = useState({ x: 28, y: 20, k: 1 });
  const [pending, setPending] = useState(null);
  const [hint, setHint] = useState('');

  const specOf = useCallback(
    (key) => (types || []).find((t) => t.type === key) || {},
    [types],
  );

  const bounds = useMemo(() => {
    if (!nodes.length) return { w: 960, h: 520 };
    const maxX = Math.max(...nodes.map((n) => (n.x || 0) + NODE_W)) + 240;
    const maxY = Math.max(...nodes.map((n) => (n.y || 0) + NODE_H)) + 200;
    return { w: Math.max(960, maxX), h: Math.max(520, maxY) };
  }, [nodes]);

  // 拖动：节点移动 / 画布平移共用一条 window 监听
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
      dragRef.current = null;
    }
    window.addEventListener('mousemove', onMove);
    window.addEventListener('mouseup', onUp);
    return () => {
      window.removeEventListener('mousemove', onMove);
      window.removeEventListener('mouseup', onUp);
    };
  }, [nodes, edges, onChange]);

  // 滚轮缩放要 preventDefault，React 的 onWheel 在部分浏览器里是被动监听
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
    onSelect(node.id);
    setPending(null);
    dragRef.current = {
      kind: 'node', id: node.id, sx: event.clientX, sy: event.clientY,
      ox: node.x || 0, oy: node.y || 0, k: view.k,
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
    flash('再点目标节点左侧的圆点完成连线');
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
    if (edges.some((e) => e.from === pending && e.to === node.id)) {
      flash('这两步已经连过了');
      setPending(null);
      return;
    }
    if (reaches(edges, node.id, pending)) {
      flash('这条连线会让流程成环，已阻止');
      setPending(null);
      return;
    }
    onChange(nodes, [...edges, { id: `e${Date.now()}`, from: pending, to: node.id }]);
    setPending(null);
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

  const center = (node) => ({
    inX: node.x || 0,
    inY: (node.y || 0) + NODE_H / 2,
    outX: (node.x || 0) + NODE_W,
    outY: (node.y || 0) + NODE_H / 2,
  });

  const byId = Object.fromEntries(nodes.map((n) => [n.id, n]));

  return (
    <div
      ref={wrapRef}
      onMouseDown={startPan}
      data-pan="1"
      style={{
        position: 'relative',
        height: '100%',
        minHeight: 380,
        overflow: 'hidden',
        borderRadius: 'var(--radius)',
        border: '1px solid var(--border)',
        background: 'var(--surface-2)',
        backgroundImage:
          'radial-gradient(circle, var(--soft-border) 1px, transparent 1px)',
        backgroundSize: `${24 * view.k}px ${24 * view.k}px`,
        backgroundPosition: `${view.x}px ${view.y}px`,
        cursor: 'grab',
        userSelect: 'none',
      }}
    >
      <div style={{ position: 'absolute', left: 12, top: 12, zIndex: 6, display: 'flex', gap: 8 }}>
        {(types || []).map((t) => (
          <button
            key={t.type}
            type="button"
            onMouseDown={(e) => e.stopPropagation()}
            onClick={() => addNode(t.type)}
            style={{
              display: 'inline-flex', alignItems: 'center', gap: 6,
              padding: '5px 11px', borderRadius: 999, fontSize: 12, cursor: 'pointer',
              border: '1px solid var(--border)', background: 'var(--card)',
              color: 'var(--text2)',
            }}
          >
            <PlusOutlined style={{ fontSize: 11 }} />
            {t.label}
          </button>
        ))}
      </div>

      <div style={{ position: 'absolute', right: 12, top: 12, zIndex: 6, display: 'flex', gap: 6, alignItems: 'center' }}>
        <button
          type="button"
          onMouseDown={(e) => e.stopPropagation()}
          onClick={() => setView((v) => ({ ...v, k: Math.max(MIN_ZOOM, v.k * 0.89) }))}
          style={zoomBtn}
        >
          −
        </button>
        <span style={{ fontSize: 11, color: 'var(--text3)', minWidth: 34, textAlign: 'center' }}>
          {Math.round(view.k * 100)}%
        </span>
        <button
          type="button"
          onMouseDown={(e) => e.stopPropagation()}
          onClick={() => setView((v) => ({ ...v, k: Math.min(MAX_ZOOM, v.k * 1.12) }))}
          style={zoomBtn}
        >
          +
        </button>
        <button
          type="button"
          onMouseDown={(e) => e.stopPropagation()}
          onClick={() => setView({ x: 28, y: 20, k: 1 })}
          style={{ ...zoomBtn, width: 'auto', padding: '0 10px' }}
        >
          复位
        </button>
      </div>

      {hint && (
        <div
          style={{
            position: 'absolute', left: '50%', bottom: 16, transform: 'translateX(-50%)',
            zIndex: 7, padding: '6px 14px', borderRadius: 999, fontSize: 12,
            background: 'var(--card)', border: '1px solid var(--border)',
            color: 'var(--text2)', boxShadow: 'var(--shadow-2)',
          }}
        >
          {hint}
        </div>
      )}

      {!nodes.length && (
        <div
          style={{
            position: 'absolute', inset: 0, display: 'grid', placeContent: 'center',
            color: 'var(--text3)', fontSize: 13, textAlign: 'center', lineHeight: 2,
          }}
        >
          <div>画布还是空的</div>
          <div style={{ fontSize: 12 }}>
            用上面一句话生成流程，或点左上角按钮手动加节点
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
            return (
              <g key={edge.id}>
                <path
                  d={d}
                  fill="none"
                  stroke="var(--text3)"
                  strokeWidth={1.6}
                  markerEnd="url(#autoArrow)"
                />
                <g
                  style={{ pointerEvents: 'all', cursor: 'pointer' }}
                  onMouseDown={(e) => e.stopPropagation()}
                  onClick={(e) => removeEdge(e, edge.id)}
                >
                  <title>点击删除这条连线</title>
                  <circle cx={mx} cy={my} r={9} fill="var(--card)" stroke="var(--border)" />
                  <text
                    x={mx}
                    y={my + 3.5}
                    textAnchor="middle"
                    fontSize={11}
                    fill="var(--text3)"
                  >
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
          return (
            <div
              key={node.id}
              onMouseDown={(e) => startNodeDrag(e, node)}
              style={{
                position: 'absolute',
                left: node.x || 0,
                top: node.y || 0,
                width: NODE_W,
                height: NODE_H,
                borderRadius: 12,
                background: 'var(--card)',
                border: `1.5px solid ${selected ? tone : 'var(--border)'}`,
                boxShadow: selected ? 'var(--shadow-3)' : 'var(--shadow-1)',
                cursor: 'grab',
                overflow: 'hidden',
              }}
            >
              <div
                style={{
                  display: 'flex', alignItems: 'center', gap: 7,
                  padding: '7px 10px', borderBottom: '1px solid var(--soft-border)',
                }}
              >
                <span
                  style={{
                    width: 20, height: 20, borderRadius: 6, display: 'grid',
                    placeContent: 'center', fontSize: 11, color: '#fff',
                    background: tone, flex: '0 0 auto',
                  }}
                >
                  {ICONS[spec.icon] || <ThunderboltOutlined />}
                </span>
                <span
                  style={{
                    flex: 1, fontSize: 12.5, fontWeight: 600, color: 'var(--text)',
                    overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap',
                  }}
                >
                  {node.title || spec.label || node.type}
                </span>
                {status && (
                  <span
                    title={status}
                    style={{
                      width: 7, height: 7, borderRadius: '50%',
                      background: STATUS_COLOR[status] || 'var(--text3)',
                      boxShadow: status === 'running' ? '0 0 0 3px var(--primary-weak)' : 'none',
                      flex: '0 0 auto',
                    }}
                  />
                )}
                <button
                  type="button"
                  onMouseDown={(e) => e.stopPropagation()}
                  onClick={(e) => removeNode(e, node.id)}
                  title="删除这个节点"
                  style={{
                    border: 'none', background: 'transparent', cursor: 'pointer',
                    color: 'var(--text3)', fontSize: 10, padding: 2, lineHeight: 1,
                    flex: '0 0 auto',
                  }}
                >
                  <CloseOutlined />
                </button>
              </div>
              <div
                style={{
                  padding: '8px 10px', fontSize: 11.5, color: 'var(--text3)',
                  lineHeight: 1.5, height: NODE_H - 35, overflow: 'hidden',
                }}
              >
                <div style={{ color: 'var(--text2)', marginBottom: 3 }}>{spec.label || node.type}</div>
                <div style={{ display: '-webkit-box', WebkitLineClamp: 2, WebkitBoxOrient: 'vertical', overflow: 'hidden' }}>
                  {nodeSummary(node)}
                </div>
              </div>

              {spec.inputs > 0 && (
                <span
                  onMouseDown={(e) => e.stopPropagation()}
                  onClick={(e) => pickInput(e, node)}
                  title="点这里接收上游"
                  style={portStyle(-5, tone, pending && pending !== node.id)}
                />
              )}
              {spec.outputs > 0 && (
                <span
                  onMouseDown={(e) => e.stopPropagation()}
                  onClick={(e) => pickOutput(e, node)}
                  title="点这里开始连线"
                  style={{ ...portStyle(NODE_W - 5, tone, pending === node.id), right: -5, left: 'auto' }}
                />
              )}
            </div>
          );
        })}
      </div>
    </div>
  );
}

const zoomBtn = {
  width: 24, height: 24, borderRadius: 7, border: '1px solid var(--border)',
  background: 'var(--card)', color: 'var(--text2)', cursor: 'pointer',
  fontSize: 12, lineHeight: 1, padding: 0,
};

function portStyle(left, tone, active) {
  return {
    position: 'absolute',
    top: NODE_H / 2 - 5,
    left,
    width: 10,
    height: 10,
    borderRadius: '50%',
    background: active ? tone : 'var(--card)',
    border: `1.6px solid ${tone}`,
    cursor: 'crosshair',
    boxShadow: active ? `0 0 0 4px var(--primary-weak)` : 'none',
  };
}
