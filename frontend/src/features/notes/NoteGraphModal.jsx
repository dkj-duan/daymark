/* 轻量知识关联图谱弹窗：纯 SVG 力导向布局展示笔记双链与所属项目脉络，支持拖拽/缩放/悬停高亮/点击跳转。 */
import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { Button, Empty, Modal, Select, Space, Spin, Switch, Tag } from 'antd';
import {
  ApartmentOutlined, AimOutlined, FolderOutlined, MinusOutlined,
  PlusOutlined, ProjectOutlined, ReloadOutlined,
} from '@ant-design/icons';
import SearchInput from '../../components/SearchInput.jsx';
import { api } from '../../lib/api.js';

const CANVAS_W = 920;
const CANVAS_H = 540;
const FOLDER_COLORS = ['#2563eb', '#7c5cfc', '#0aa5c2', '#16a34a', '#d97706', '#db2777', '#4f46e5', '#0d9488'];

function colorForFolder(folder) {
  if (!folder) return '#64748b';
  let h = 0;
  for (let i = 0; i < folder.length; i += 1) h = (h * 31 + folder.charCodeAt(i)) | 0;
  return FOLDER_COLORS[Math.abs(h) % FOLDER_COLORS.length];
}

function runForceLayout(nodes, edges) {
  if (!nodes.length) return new Map();
  const cx = CANVAS_W / 2;
  const cy = CANVAS_H / 2;
  const pos = new Map();
  const vel = new Map();
  const n = nodes.length;

  // 确定性初始分布：项目节点落内圈，笔记节点落外圈螺旋
  const projList = nodes.filter((x) => x.kind === 'project');
  const noteList = nodes.filter((x) => x.kind !== 'project');
  projList.forEach((nd, i) => {
    const a = (i / Math.max(1, projList.length)) * Math.PI * 2;
    const r = projList.length === 1 ? 0 : 120;
    pos.set(nd.id, { x: cx + Math.cos(a) * r, y: cy + Math.sin(a) * r });
    vel.set(nd.id, { vx: 0, vy: 0 });
  });
  noteList.forEach((nd, i) => {
    const a = i * 2.39996; // 黄金角均匀分布
    const r = 75 + Math.sqrt(i + 1) * 34;
    pos.set(nd.id, { x: cx + Math.cos(a) * r, y: cy + Math.sin(a) * r });
    vel.set(nd.id, { vx: 0, vy: 0 });
  });

  const iters = n > 140 ? 85 : 130;
  const repulse = n > 100 ? 1500 : 2400;
  for (let step = 0; step < iters; step += 1) {
    const cool = 1 - step / (iters + 10);
    // 斥力
    for (let i = 0; i < n; i += 1) {
      const a = nodes[i].id;
      const pa = pos.get(a);
      const va = vel.get(a);
      for (let j = i + 1; j < n; j += 1) {
        const b = nodes[j].id;
        const pb = pos.get(b);
        const vb = vel.get(b);
        let dx = pa.x - pb.x;
        let dy = pa.y - pb.y;
        const d2 = dx * dx + dy * dy + 25;
        const dist = Math.sqrt(d2);
        const f = repulse / d2;
        dx = (dx / dist) * f;
        dy = (dy / dist) * f;
        va.vx += dx; va.vy += dy;
        vb.vx -= dx; vb.vy -= dy;
      }
    }
    // 边引力
    for (const e of edges) {
      const pa = pos.get(e.source);
      const pb = pos.get(e.target);
      if (!pa || !pb) continue;
      const va = vel.get(e.source);
      const vb = vel.get(e.target);
      const dx = pb.x - pa.x;
      const dy = pb.y - pa.y;
      const dist = Math.sqrt(dx * dx + dy * dy) || 1;
      const targetLen = e.kind === 'project' ? 92 : 108;
      const pull = (dist - targetLen) * 0.045;
      const fx = (dx / dist) * pull;
      const fy = (dy / dist) * pull;
      va.vx += fx; va.vy += fy;
      vb.vx -= fx; vb.vy -= fy;
    }
    // 轻微向心 + 阻尼
    for (const nd of nodes) {
      const p = pos.get(nd.id);
      const v = vel.get(nd.id);
      v.vx = (v.vx + (cx - p.x) * 0.008) * 0.78 * cool;
      v.vy = (v.vy + (cy - p.y) * 0.008) * 0.78 * cool;
      p.x += Math.max(-24, Math.min(24, v.vx));
      p.y += Math.max(-24, Math.min(24, v.vy));
    }
  }
  return pos;
}

export default function NoteGraphModal({ open, onClose, onOpenNote, onOpenProject, activeNoteUid = '' }) {
  const [raw, setRaw] = useState(null);
  const [loading, setLoading] = useState(false);
  const [query, setQuery] = useState('');
  const [onlyLinked, setOnlyLinked] = useState(false);
  const [projectFilter, setProjectFilter] = useState('all');
  const [hoveredId, setHoveredId] = useState('');
  const [positions, setPositions] = useState(() => new Map());
  const [cam, setCam] = useState({ x: 0, y: 0, scale: 1 });
  const dragRef = useRef(null);
  const svgRef = useRef(null);

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const data = await api('GET', '/api/notes/graph?limit=240');
      setRaw(data);
    } catch {
      setRaw({ nodes: [], edges: [], stats: {} });
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    if (open) { setHoveredId(''); setCam({ x: 0, y: 0, scale: 1 }); load(); }
  }, [open, load]);

  const projectOptions = useMemo(() => {
    const projs = (raw?.nodes || []).filter((n) => n.kind === 'project');
    return [{ value: 'all', label: '全部项目' }, ...projs.map((p) => ({ value: p.id, label: p.label }))];
  }, [raw]);

  const { nodes, edges, neighborMap } = useMemo(() => {
    const allNodes = raw?.nodes || [];
    const allEdges = raw?.edges || [];
    const kw = query.trim().toLowerCase();

    let keepIds = new Set(allNodes.map((n) => n.id));
    if (projectFilter !== 'all') {
      const linked = new Set([projectFilter]);
      for (const e of allEdges) {
        if (e.source === projectFilter) linked.add(e.target);
        if (e.target === projectFilter) linked.add(e.source);
      }
      keepIds = linked;
    }
    if (onlyLinked) {
      keepIds = new Set([...keepIds].filter((id) => {
        const nd = allNodes.find((x) => x.id === id);
        return nd && (nd.degree > 0 || nd.kind === 'project');
      }));
    }
    if (kw) {
      const matched = new Set();
      for (const nd of allNodes) {
        if (!keepIds.has(nd.id)) continue;
        const hay = `${nd.label || ''} ${nd.folder || ''} ${(nd.tags || []).join(' ')}`.toLowerCase();
        if (hay.includes(kw)) matched.add(nd.id);
      }
      // 保留命中节点的一跳邻居以便看到上下文
      const expanded = new Set(matched);
      for (const e of allEdges) {
        if (matched.has(e.source) && keepIds.has(e.target)) expanded.add(e.target);
        if (matched.has(e.target) && keepIds.has(e.source)) expanded.add(e.source);
      }
      keepIds = expanded;
    }

    const fNodes = allNodes.filter((n) => keepIds.has(n.id));
    const fEdges = allEdges.filter((e) => keepIds.has(e.source) && keepIds.has(e.target));
    const nmap = new Map();
    for (const nd of fNodes) nmap.set(nd.id, new Set([nd.id]));
    for (const e of fEdges) {
      nmap.get(e.source)?.add(e.target);
      nmap.get(e.target)?.add(e.source);
    }
    return { nodes: fNodes, edges: fEdges, neighborMap: nmap };
  }, [raw, query, onlyLinked, projectFilter]);

  useEffect(() => {
    setPositions(runForceLayout(nodes, edges));
  }, [nodes, edges]);

  const hoveredNode = useMemo(
    () => nodes.find((n) => n.id === hoveredId) || null,
    [nodes, hoveredId],
  );
  const activeSet = hoveredId ? (neighborMap.get(hoveredId) || null) : null;

  const clientToWorld = (clientX, clientY) => {
    const rect = svgRef.current?.getBoundingClientRect();
    if (!rect) return { x: 0, y: 0 };
    const sx = ((clientX - rect.left) / rect.width) * CANVAS_W;
    const sy = ((clientY - rect.top) / rect.height) * CANVAS_H;
    return { x: (sx - cam.x) / cam.scale, y: (sy - cam.y) / cam.scale };
  };

  const onCanvasPointerDown = (e) => {
    if (e.target.closest?.('[data-node-id]')) return;
    dragRef.current = { kind: 'pan', startX: e.clientX, startY: e.clientY, camX: cam.x, camY: cam.y, moved: false };
  };

  const onNodePointerDown = (e, nodeId) => {
    e.stopPropagation();
    const p = positions.get(nodeId);
    if (!p) return;
    const w = clientToWorld(e.clientX, e.clientY);
    dragRef.current = { kind: 'node', nodeId, dx: p.x - w.x, dy: p.y - w.y, startX: e.clientX, startY: e.clientY, moved: false };
  };

  const onPointerMove = (e) => {
    const d = dragRef.current;
    if (!d) return;
    if (Math.hypot(e.clientX - d.startX, e.clientY - d.startY) > 4) d.moved = true;
    if (d.kind === 'pan') {
      const rect = svgRef.current?.getBoundingClientRect();
      if (!rect) return;
      const ratioX = CANVAS_W / rect.width;
      const ratioY = CANVAS_H / rect.height;
      setCam((c) => ({ ...c, x: d.camX + (e.clientX - d.startX) * ratioX, y: d.camY + (e.clientY - d.startY) * ratioY }));
    } else if (d.kind === 'node') {
      const w = clientToWorld(e.clientX, e.clientY);
      setPositions((prev) => {
        const next = new Map(prev);
        next.set(d.nodeId, { x: w.x + d.dx, y: w.y + d.dy });
        return next;
      });
    }
  };

  const onPointerUp = (node) => {
    const d = dragRef.current;
    dragRef.current = null;
    if (d && !d.moved && node) {
      if (node.kind === 'project') {
        onClose();
        onOpenProject?.(node.project_id);
      } else if (node.uid) {
        onClose();
        onOpenNote?.(node.uid);
      }
    }
  };

  const onWheel = (e) => {
    e.preventDefault();
    const factor = e.deltaY < 0 ? 1.12 : 0.89;
    setCam((c) => ({ ...c, scale: Math.max(0.38, Math.min(2.4, c.scale * factor)) }));
  };

  const stats = raw?.stats || {};

  return (
    <Modal
      open={open}
      onCancel={onClose}
      footer={null}
      width={1020}
      className="note-graph-modal"
      title={
        <div className="note-graph-head">
          <span><ApartmentOutlined /> 知识关联图谱</span>
          <span className="note-graph-stats">
            {stats.note_count ?? 0} 篇笔记 · {stats.project_count ?? 0} 个项目 · {stats.link_edge_count ?? 0} 条双链
          </span>
        </div>
      }
    >
      <div className="note-graph-bar">
        <SearchInput
          style={{ width: 220 }}
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          placeholder="搜索笔记或项目节点…"
        />
        {projectOptions.length > 1 && (
          <Select
            size="small"
            style={{ width: 150 }}
            value={projectFilter}
            options={projectOptions}
            onChange={setProjectFilter}
          />
        )}
        <label className="note-graph-toggle">
          <Switch size="small" checked={onlyLinked} onChange={setOnlyLinked} />
          <span>仅看有关联节点</span>
        </label>
        <Space size={4} style={{ marginLeft: 'auto' }}>
          <Button size="small" icon={<MinusOutlined />} onClick={() => setCam((c) => ({ ...c, scale: Math.max(0.38, c.scale * 0.85) }))} />
          <Button size="small" icon={<PlusOutlined />} onClick={() => setCam((c) => ({ ...c, scale: Math.min(2.4, c.scale * 1.18) }))} />
          <Button size="small" icon={<AimOutlined />} onClick={() => setCam({ x: 0, y: 0, scale: 1 })}>重置</Button>
          <Button size="small" icon={<ReloadOutlined spin={loading} />} onClick={load} />
        </Space>
      </div>

      <div className="note-graph-stage">
        {loading ? (
          <div className="note-graph-empty"><Spin /></div>
        ) : !nodes.length ? (
          <div className="note-graph-empty">
            <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="暂无可展示的笔记节点，输入 [[ 建立双链或关联项目后会更丰富" />
          </div>
        ) : (
          <svg
            ref={svgRef}
            className="note-graph-svg"
            viewBox={`0 0 ${CANVAS_W} ${CANVAS_H}`}
            onPointerDown={onCanvasPointerDown}
            onPointerMove={onPointerMove}
            onPointerUp={() => onPointerUp(null)}
            onPointerLeave={() => { dragRef.current = null; }}
            onWheel={onWheel}
          >
            <g transform={`translate(${cam.x} ${cam.y}) scale(${cam.scale})`}>
              {edges.map((e, idx) => {
                const pa = positions.get(e.source);
                const pb = positions.get(e.target);
                if (!pa || !pb) return null;
                const lit = !activeSet || (activeSet.has(e.source) && activeSet.has(e.target));
                return (
                  <line
                    key={`${e.source}-${e.target}-${idx}`}
                    x1={pa.x} y1={pa.y} x2={pb.x} y2={pb.y}
                    className={`ng-edge is-${e.kind}${lit ? '' : ' is-dim'}`}
                  />
                );
              })}

              {nodes.map((nd) => {
                const p = positions.get(nd.id);
                if (!p) return null;
                const isProj = nd.kind === 'project';
                const isCur = !isProj && nd.uid === activeNoteUid;
                const lit = !activeSet || activeSet.has(nd.id);
                const radius = isProj ? 14 : Math.min(13, 6.5 + Math.sqrt(nd.degree || 0) * 2.1);
                const fill = isProj ? '#f59e0b' : colorForFolder(nd.folder);
                const label = nd.label.length > 14 ? `${nd.label.slice(0, 14)}…` : nd.label;
                return (
                  <g
                    key={nd.id}
                    data-node-id={nd.id}
                    className={`ng-node${isProj ? ' is-proj' : ''}${isCur ? ' is-cur' : ''}${lit ? '' : ' is-dim'}`}
                    transform={`translate(${p.x} ${p.y})`}
                    onMouseEnter={() => setHoveredId(nd.id)}
                    onMouseLeave={() => setHoveredId('')}
                    onPointerDown={(ev) => onNodePointerDown(ev, nd.id)}
                    onPointerUp={() => onPointerUp(nd)}
                  >
                    {isCur && <circle r={radius + 5} className="ng-cur-ring" />}
                    {isProj ? (
                      <rect x={-radius} y={-radius} width={radius * 2} height={radius * 2} rx={6} fill={fill} className="ng-shape" />
                    ) : (
                      <circle r={radius} fill={fill} className="ng-shape" />
                    )}
                    <text y={radius + 14} textAnchor="middle" className="ng-label">{label}</text>
                  </g>
                );
              })}
            </g>
          </svg>
        )}

        {hoveredNode && (
          <div className="note-graph-tip">
            <div className="note-graph-tip-head">
              {hoveredNode.kind === 'project' ? <ProjectOutlined /> : <FolderOutlined />}
              <strong>{hoveredNode.label}</strong>
              <Tag bordered={false} color={hoveredNode.kind === 'project' ? 'orange' : 'blue'}>
                {hoveredNode.kind === 'project' ? '项目' : (hoveredNode.folder || '未分组')}
              </Tag>
            </div>
            {hoveredNode.excerpt && <p>{hoveredNode.excerpt}</p>}
            <div className="note-graph-tip-foot">
              <span>{hoveredNode.degree || 0} 条关联</span>
              <span>点击打开{hoveredNode.kind === 'project' ? '项目视图' : '笔记'}</span>
            </div>
          </div>
        )}
      </div>

      <div className="note-graph-legend">
        <span><i className="ng-lg-proj" /> 项目节点（点击直达项目视图）</span>
        <span><i className="ng-lg-note" /> 笔记节点（按分组着色，大小随连接数增长）</span>
        <span><i className="ng-lg-link" /> 笔记双链</span>
        <span><i className="ng-lg-plink" /> 项目归属</span>
        <span className="note-graph-hint">拖拽节点调整布局 · 滚轮缩放 · 拖动空白平移</span>
      </div>
    </Modal>
  );
}
