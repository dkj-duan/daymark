/* 交互式知识关联图谱弹窗（Apache ECharts 5 Canvas 力导向 / 环形双布局）：
   支持分组星群聚合、标签桥接、笔记双链箭头、项目节点、实时物理拖拽、滚轮缩放平移、
   防标签重叠（labelLayout.hideOverlap）、悬停邻接聚光灯、图例交互筛选与 2x PNG 导出。 */
import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { Button, Empty, Modal, Segmented, Select, Space, Spin, Switch, Tooltip, message } from 'antd';
import {
  ApartmentOutlined, AimOutlined, DownloadOutlined, MinusOutlined,
  PlusOutlined, ReloadOutlined,
} from '@ant-design/icons';
import SearchInput from '../../components/SearchInput.jsx';
import { api } from '../../lib/api.js';

const PALETTE = [
  '#3b82f6', '#8b5cf6', '#06b6d4', '#10b981', '#ec4899',
  '#f97316', '#6366f1', '#14b8a6', '#84cc16', '#0ea5e9',
];
const PROJ_COLOR = '#f59e0b';
const UNGROUPED_COLOR = '#64748b';

function escHtml(str) {
  return String(str ?? '')
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;');
}

function getThemeColors() {
  const isDark = typeof document !== 'undefined' && document.documentElement.dataset.theme === 'dark';
  return {
    isDark,
    text: isDark ? '#eff2f6' : '#181c23',
    subText: isDark ? '#8e97a6' : '#647084',
    cardBg: isDark ? 'rgba(28, 30, 36, 0.96)' : 'rgba(255, 255, 255, 0.98)',
    legendBg: isDark ? 'rgba(20, 22, 26, 0.92)' : 'rgba(255, 255, 255, 0.92)',
    border: isDark ? 'rgba(255, 255, 255, 0.09)' : 'rgba(15, 23, 42, 0.09)',
    nodeBorder: isDark ? '#14161a' : '#ffffff',
    canvasBg: isDark ? '#14161a' : '#f6f7f9',
    linkColor: isDark ? '#3b82f6' : '#2563eb',
    folderEdge: isDark ? 'rgba(148, 163, 184, 0.24)' : 'rgba(100, 116, 139, 0.22)',
    tagEdge: isDark ? 'rgba(34, 211, 238, 0.42)' : 'rgba(8, 145, 178, 0.38)',
  };
}

export default function NoteGraphModal({ open, onClose, onOpenNote, onOpenProject, activeNoteUid = '' }) {
  const [raw, setRaw] = useState(null);
  const [loading, setLoading] = useState(false);
  const [query, setQuery] = useState('');
  const [projectFilter, setProjectFilter] = useState('all');
  const [layoutMode, setLayoutMode] = useState('force'); // 'force' | 'circular'
  const [groupByFolder, setGroupByFolder] = useState(true);
  const [showTagLinks, setShowTagLinks] = useState(true);
  const [onlyLinked, setOnlyLinked] = useState(false);
  const [themeRev, setThemeRev] = useState(0);

  const chartHostRef = useRef(null);
  const chartRef = useRef(null);
  const zoomRef = useRef(1);
  const nodeMetaRef = useRef(new Map());
  const callbacksRef = useRef({ onClose, onOpenNote, onOpenProject });
  callbacksRef.current = { onClose, onOpenNote, onOpenProject };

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
    if (open) {
      zoomRef.current = 0.84;
      load();
    }
  }, [open, load]);

  // 跟随全局深浅色主题实时刷新画布配色
  useEffect(() => {
    if (!open) return undefined;
    const obs = new MutationObserver(() => setThemeRev((v) => v + 1));
    obs.observe(document.documentElement, { attributes: true, attributeFilter: ['data-theme'] });
    return () => obs.disconnect();
  }, [open]);

  const projectOptions = useMemo(() => {
    const projs = (raw?.nodes || []).filter((n) => n.kind === 'project');
    return [{ value: 'all', label: '全部项目' }, ...projs.map((p) => ({ value: p.id, label: p.label }))];
  }, [raw]);

  // 组装用于 ECharts 的图谱数据（含分组星群中枢、标签桥接、双链与项目边）
  const graphModel = useMemo(() => {
    const allNodes = raw?.nodes || [];
    const allEdges = raw?.edges || [];
    if (!allNodes.length) return { nodes: [], edges: [], categories: [], tagEdgeCount: 0, folderCount: 0 };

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
      const expanded = new Set(matched);
      for (const e of allEdges) {
        if (matched.has(e.source) && keepIds.has(e.target)) expanded.add(e.target);
        if (matched.has(e.target) && keepIds.has(e.source)) expanded.add(e.source);
      }
      keepIds = expanded;
    }

    const baseNodes = allNodes.filter((n) => keepIds.has(n.id));
    const baseEdges = allEdges.filter((e) => keepIds.has(e.source) && keepIds.has(e.target));

    // 分组集合与分类颜色映射
    const folderCounts = new Map();
    for (const nd of baseNodes) {
      if (nd.kind === 'note') {
        const fname = nd.folder || '未分组';
        folderCounts.set(fname, (folderCounts.get(fname) || 0) + 1);
      }
    }
    const folderNames = [...folderCounts.keys()].sort((a, b) => {
      if (a === '未分组') return 1;
      if (b === '未分组') return -1;
      return (folderCounts.get(b) || 0) - (folderCounts.get(a) || 0);
    });

    const categories = [];
    const catIndex = new Map();
    const hasProj = baseNodes.some((n) => n.kind === 'project');
    if (hasProj) {
      catIndex.set('__project__', categories.length);
      categories.push({ name: '项目', itemStyle: { color: PROJ_COLOR } });
    }
    folderNames.forEach((fname, idx) => {
      const color = fname === '未分组' ? UNGROUPED_COLOR : PALETTE[idx % PALETTE.length];
      catIndex.set(fname, categories.length);
      categories.push({ name: fname, itemStyle: { color } });
    });

    const outNodes = [];
    const outEdges = [];

    // 1. 项目节点
    for (const nd of baseNodes) {
      if (nd.kind === 'project') {
        outNodes.push({
          ...nd,
          category: catIndex.get('__project__') ?? 0,
          color: PROJ_COLOR,
        });
      }
    }

    // 2. 分组中枢节点（开启分组聚合且有多于 1 个分组或有笔记时生成星群中心）
    const activeFolders = groupByFolder ? folderNames.filter((f) => (folderCounts.get(f) || 0) > 0) : [];
    for (const fname of activeFolders) {
      const ci = catIndex.get(fname) ?? 0;
      const col = categories[ci]?.itemStyle?.color || UNGROUPED_COLOR;
      const cnt = folderCounts.get(fname) || 0;
      outNodes.push({
        id: `folder:${fname}`,
        kind: 'folder',
        folder: fname,
        label: fname,
        note_count: cnt,
        degree: cnt,
        category: ci,
        color: col,
      });
    }

    // 3. 笔记节点 + 分组归属边
    const noteNodes = baseNodes.filter((n) => n.kind === 'note');
    for (const nd of noteNodes) {
      const fname = nd.folder || '未分组';
      const ci = catIndex.get(fname) ?? 0;
      const col = categories[ci]?.itemStyle?.color || UNGROUPED_COLOR;
      outNodes.push({
        ...nd,
        category: ci,
        color: col,
      });
      if (groupByFolder) {
        outEdges.push({
          source: `folder:${fname}`,
          target: nd.id,
          kind: 'folder',
        });
      }
    }

    // 4. 原始双链与项目归属边
    for (const e of baseEdges) {
      outEdges.push(e);
    }

    // 5. 可选同标签桥接边（每个标签最多串联前 10 篇，避免稠密成毛线球）
    let tagEdgeCount = 0;
    if (showTagLinks && noteNodes.length > 1) {
      const byTag = new Map();
      for (const nd of noteNodes) {
        for (const t of nd.tags || []) {
          if (!byTag.has(t)) byTag.set(t, []);
          byTag.get(t).push(nd.id);
        }
      }
      const seenPair = new Set(outEdges.map((e) => `${e.source}|${e.target}`));
      for (const [tagName, uids] of byTag.entries()) {
        if (uids.length < 2) continue;
        const slice = uids.slice(0, 10);
        // 链式连接同标签笔记（而不是全连接 N² 爆炸）
        for (let i = 0; i < slice.length - 1; i += 1) {
          const a = slice[i];
          const b = slice[i + 1];
          const k1 = `${a}|${b}`;
          const k2 = `${b}|${a}`;
          if (seenPair.has(k1) || seenPair.has(k2)) continue;
          seenPair.add(k1);
          outEdges.push({ source: a, target: b, kind: 'tag', tag: tagName });
          tagEdgeCount += 1;
        }
      }
    }

    return {
      nodes: outNodes,
      edges: outEdges,
      categories,
      tagEdgeCount,
      folderCount: folderNames.length,
    };
  }, [raw, query, projectFilter, onlyLinked, groupByFolder, showTagLinks]);

  // 渲染与更新 ECharts 实例
  useEffect(() => {
    if (!open || loading || !graphModel.nodes.length) return undefined;
    const host = chartHostRef.current;
    if (!host) return undefined;

    let alive = true;
    let ro = null;

    (async () => {
      const [echarts, { GraphChart }, { TooltipComponent, LegendComponent }, { CanvasRenderer }] = await Promise.all([
        import('echarts/core'),
        import('echarts/charts'),
        import('echarts/components'),
        import('echarts/renderers'),
      ]);
      if (!alive || !host) return;
      echarts.use([GraphChart, TooltipComponent, LegendComponent, CanvasRenderer]);

      let inst = chartRef.current;
      if (!inst || inst.isDisposed?.()) {
        inst = echarts.init(host, null, { renderer: 'canvas' });
        chartRef.current = inst;
        inst.on('click', (params) => {
          if (params.dataType !== 'node') return;
          const meta = nodeMetaRef.current.get(params.data?.id);
          if (!meta) return;
          if (meta.kind === 'project' && meta.project_id) {
            callbacksRef.current.onClose?.();
            callbacksRef.current.onOpenProject?.(meta.project_id);
          } else if (meta.kind === 'note' && meta.uid) {
            callbacksRef.current.onClose?.();
            callbacksRef.current.onOpenNote?.(meta.uid);
          }
        });
        inst.on('graphRoam', (params) => {
          if (typeof params.zoom === 'number') {
            zoomRef.current = Math.max(0.28, Math.min(4.2, zoomRef.current * params.zoom));
          }
        });
      }

      const tc = getThemeColors();
      const kw = query.trim().toLowerCase();
      const metaMap = new Map();

      const ecNodes = graphModel.nodes.map((nd) => {
        metaMap.set(nd.id, nd);
        const isProj = nd.kind === 'project';
        const isFolder = nd.kind === 'folder';
        const isCur = nd.kind === 'note' && nd.uid === activeNoteUid;
        const isHit = kw && `${nd.label || ''} ${nd.folder || ''}`.toLowerCase().includes(kw);

        let symbol = 'circle';
        let symbolSize = Math.min(26, 12 + Math.sqrt(nd.degree || 0) * 3.2);
        if (isProj) {
          symbol = 'roundRect';
          symbolSize = 34;
        } else if (isFolder) {
          symbol = 'diamond';
          symbolSize = Math.min(34, 22 + Math.sqrt(nd.note_count || 1) * 2.6);
        } else if (isCur) {
          symbolSize = Math.max(symbolSize, 19);
        }

        const shortLabel = nd.label.length > 13 ? `${nd.label.slice(0, 13)}…` : nd.label;
        return {
          id: nd.id,
          name: isFolder ? `${shortLabel} (${nd.note_count})` : shortLabel,
          category: nd.category,
          symbol,
          symbolSize,
          value: nd.degree || 0,
          itemStyle: {
            color: nd.color,
            borderColor: isCur ? tc.linkColor : (isHit ? '#f59e0b' : tc.nodeBorder),
            borderWidth: isCur ? 3.5 : (isProj || isFolder || isHit ? 2.5 : 1.8),
            shadowBlur: isProj || isFolder || isCur ? 14 : 6,
            shadowColor: isCur
              ? 'rgba(37, 99, 235, 0.48)'
              : (isProj ? 'rgba(245, 158, 11, 0.42)' : 'rgba(15, 23, 42, 0.16)'),
          },
          label: {
            show: true,
            position: layoutMode === 'circular' ? 'right' : 'bottom',
            distance: isProj || isFolder ? 7 : 5,
            fontSize: isProj || isFolder ? 12.5 : 11,
            fontWeight: isProj || isFolder || isCur ? 600 : 400,
            color: isProj || isFolder || isCur ? tc.text : tc.subText,
          },
        };
      });
      nodeMetaRef.current = metaMap;

      const ecLinks = graphModel.edges.map((e) => {
        if (e.kind === 'link') {
          return {
            source: e.source,
            target: e.target,
            symbol: ['none', 'arrow'],
            symbolSize: [4, 8],
            lineStyle: { color: tc.linkColor, width: 2, opacity: 0.78, curveness: 0.18 },
          };
        }
        if (e.kind === 'project') {
          return {
            source: e.source,
            target: e.target,
            lineStyle: { color: PROJ_COLOR, width: 1.8, type: 'dashed', opacity: 0.72, curveness: 0.14 },
          };
        }
        if (e.kind === 'tag') {
          return {
            source: e.source,
            target: e.target,
            lineStyle: { color: tc.tagEdge, width: 1.2, type: 'dotted', opacity: 0.75, curveness: 0.24 },
          };
        }
        // folder 聚合边
        return {
          source: e.source,
          target: e.target,
          lineStyle: { color: tc.folderEdge, width: 1.15, opacity: 0.8, curveness: layoutMode === 'circular' ? 0.28 : 0.08 },
        };
      });

      const nodeCount = ecNodes.length;
      const option = {
        backgroundColor: 'transparent',
        animationDuration: 520,
        animationDurationUpdate: 420,
        animationEasingUpdate: 'cubicOut',
        tooltip: {
          trigger: 'item',
          confine: true,
          showDelay: 90,
          hideDelay: 0,
          transitionDuration: 0.1,
          alwaysShowContent: false,
          backgroundColor: tc.cardBg,
          borderColor: tc.border,
          borderWidth: 1,
          padding: [10, 13],
          extraCssText: 'border-radius:12px;box-shadow:0 12px 28px rgba(15,23,42,0.16);max-width:300px;white-space:normal;',
          formatter: (params) => {
            if (params.dataType !== 'node') return '';
            const m = nodeMetaRef.current.get(params.data?.id);
            if (!m) return '';
            const badge = m.kind === 'project'
              ? '<span style="background:rgba(245,158,11,0.16);color:#d97706;padding:1px 7px;border-radius:99px;font-size:11px;font-weight:600">项目</span>'
              : m.kind === 'folder'
                ? '<span style="background:rgba(37,99,235,0.14);color:#2563eb;padding:1px 7px;border-radius:99px;font-size:11px;font-weight:600">分组</span>'
                : `<span style="background:rgba(100,116,139,0.15);color:${tc.subText};padding:1px 7px;border-radius:99px;font-size:11px">${escHtml(m.folder || '未分组')}</span>`;
            const tagsHtml = m.tags?.length
              ? `<div style="display:flex;flex-wrap:wrap;gap:4px;margin-top:6px">${m.tags.slice(0, 5).map(
                (t) => `<span style="background:rgba(37,99,235,0.1);color:#3b82f6;padding:1px 6px;border-radius:4px;font-size:10.5px">#${escHtml(t)}</span>`,
              ).join('')}</div>`
              : '';
            const excerptHtml = m.excerpt
              ? `<div style="margin-top:6px;font-size:11.5px;line-height:1.5;color:${tc.subText};display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;overflow:hidden">${escHtml(m.excerpt)}</div>`
              : '';
            const foot = m.kind === 'project'
              ? `关联 ${m.degree || 0} 篇笔记 · 点击直达项目工作台`
              : m.kind === 'folder'
                ? `包含 ${m.note_count || 0} 篇笔记 · 拖拽可调整星群位置`
                : `关联度 ${m.degree || 0} · 点击打开笔记`;
            return (
              `<div style="color:${tc.text}">`
              + `<div style="display:flex;align-items:center;gap:8px;justify-content:space-between">`
              + `<strong style="font-size:13px;line-height:1.35;word-break:break-word">${escHtml(m.label)}</strong>${badge}`
              + `</div>`
              + excerptHtml
              + tagsHtml
              + `<div style="margin-top:7px;padding-top:5px;border-top:1px solid ${tc.border};font-size:11px;color:${tc.subText}">${foot}</div>`
              + `</div>`
            );
          },
        },
        legend: [{
          type: 'scroll',
          bottom: 10,
          left: 'center',
          itemWidth: 9,
          itemHeight: 9,
          itemGap: 14,
          padding: [6, 14],
          borderRadius: 99,
          backgroundColor: tc.legendBg,
          borderColor: tc.border,
          borderWidth: 1,
          icon: 'circle',
          textStyle: { color: tc.subText, fontSize: 11.5 },
          pageIconColor: tc.text,
          pageTextStyle: { color: tc.subText },
          data: graphModel.categories.map((c) => c.name),
        }],
        series: [{
          name: '知识关联图谱',
          type: 'graph',
          layout: layoutMode,
          roam: true,
          draggable: layoutMode === 'force',
          scaleLimit: { min: 0.28, max: 4.2 },
          zoom: zoomRef.current,
          top: 40,
          bottom: 72,
          left: 48,
          right: 48,
          data: ecNodes,
          links: ecLinks,
          categories: graphModel.categories,
          circular: { rotateLabel: true },
          force: {
            initLayout: 'circular',
            repulsion: nodeCount > 100 ? 180 : 230,
            gravity: 0.22,
            edgeLength: groupByFolder ? [46, 96] : [64, 122],
            friction: 0.64,
            layoutAnimation: true,
          },
          labelLayout: { hideOverlap: true },
          emphasis: {
            focus: 'adjacency',
            scale: 1.24,
            label: { show: true, fontWeight: 600, color: tc.text },
            lineStyle: { width: 2.6, opacity: 0.96 },
          },
          blur: {
            itemStyle: { opacity: 0.16 },
            lineStyle: { opacity: 0.06 },
            label: { opacity: 0.12 },
          },
        }],
      };

      inst.setOption(option, { notMerge: true });
      ro = new ResizeObserver(() => {
        if (!inst.isDisposed?.()) inst.resize();
      });
      ro.observe(host);
    })();

    return () => {
      alive = false;
      ro?.disconnect();
    };
  }, [open, loading, graphModel, layoutMode, groupByFolder, activeNoteUid, query, themeRev]);

  // 弹窗关闭时销毁 Canvas 释放显存
  useEffect(() => {
    if (!open && chartRef.current) {
      try { chartRef.current.dispose(); } catch { /* ignore */ }
      chartRef.current = null;
    }
  }, [open]);

  useEffect(() => () => {
    if (chartRef.current) {
      try { chartRef.current.dispose(); } catch { /* ignore */ }
      chartRef.current = null;
    }
  }, []);

  const applyZoom = (factor) => {
    const inst = chartRef.current;
    if (!inst || inst.isDisposed?.()) return;
    const next = Math.max(0.28, Math.min(4.2, zoomRef.current * factor));
    zoomRef.current = next;
    inst.setOption({ series: [{ zoom: next }] });
  };

  const resetCamera = () => {
    const inst = chartRef.current;
    if (!inst || inst.isDisposed?.()) return;
    zoomRef.current = 0.84;
    inst.setOption({ series: [{ zoom: 0.84, center: null }] });
  };

  const exportPng = () => {
    const inst = chartRef.current;
    if (!inst || inst.isDisposed?.()) return;
    const tc = getThemeColors();
    const url = inst.getDataURL({ type: 'png', pixelRatio: 2, backgroundColor: tc.canvasBg });
    const a = document.createElement('a');
    a.href = url;
    a.download = `daymark-knowledge-graph-${new Date().toISOString().slice(0, 10)}.png`;
    a.click();
    message.success('已导出高清知识图谱 PNG');
  };

  const stats = raw?.stats || {};

  return (
    <Modal
      open={open}
      onCancel={onClose}
      footer={null}
      width={1080}
      className="note-graph-modal"
      title={
        <div className="note-graph-head">
          <span><ApartmentOutlined /> 知识关联图谱</span>
          <span className="note-graph-stats">
            {stats.note_count ?? 0} 篇笔记 · {graphModel.folderCount} 个分组 · {stats.project_count ?? 0} 个项目 · {stats.link_edge_count ?? 0} 条双链
            {graphModel.tagEdgeCount > 0 ? ` · ${graphModel.tagEdgeCount} 条标签桥接` : ''}
          </span>
        </div>
      }
    >
      <div className="note-graph-bar">
        <SearchInput
          style={{ width: 200 }}
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          placeholder="搜索笔记、分组或标签…"
        />
        <Segmented
          size="small"
          value={layoutMode}
          onChange={setLayoutMode}
          options={[
            { label: '星图力导向', value: 'force' },
            { label: '环形脉络', value: 'circular' },
          ]}
        />
        {projectOptions.length > 1 && (
          <Select
            size="small"
            style={{ width: 132 }}
            value={projectFilter}
            options={projectOptions}
            onChange={setProjectFilter}
          />
        )}
        <label className="note-graph-toggle" title="用分组中枢节点聚合各分组笔记，形成清晰星群">
          <Switch size="small" checked={groupByFolder} onChange={setGroupByFolder} />
          <span>分组聚合</span>
        </label>
        <label className="note-graph-toggle" title="连接拥有相同标签的笔记">
          <Switch size="small" checked={showTagLinks} onChange={setShowTagLinks} />
          <span>标签桥接</span>
        </label>
        <label className="note-graph-toggle" title="仅保留已有双链或项目关联的笔记">
          <Switch size="small" checked={onlyLinked} onChange={setOnlyLinked} />
          <span>仅双链/项目</span>
        </label>
        <Space size={4} style={{ marginLeft: 'auto' }}>
          <Tooltip title="缩小"><Button size="small" icon={<MinusOutlined />} onClick={() => applyZoom(0.8)} /></Tooltip>
          <Tooltip title="放大"><Button size="small" icon={<PlusOutlined />} onClick={() => applyZoom(1.25)} /></Tooltip>
          <Tooltip title="重置视角"><Button size="small" icon={<AimOutlined />} onClick={resetCamera}>重置</Button></Tooltip>
          <Tooltip title="导出高清 PNG"><Button size="small" icon={<DownloadOutlined />} onClick={exportPng} /></Tooltip>
          <Tooltip title="刷新数据"><Button size="small" icon={<ReloadOutlined spin={loading} />} onClick={load} /></Tooltip>
        </Space>
      </div>

      <div className="note-graph-stage">
        {loading ? (
          <div className="note-graph-empty"><Spin /></div>
        ) : !graphModel.nodes.length ? (
          <div className="note-graph-empty">
            <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="暂无可展示的笔记节点，可关闭筛选或输入 [[ 建立双链" />
          </div>
        ) : (
          <div ref={chartHostRef} className="note-graph-canvas" />
        )}
      </div>

      <div className="note-graph-legend">
        <span><i className="ng-lg-proj" /> 项目中枢</span>
        <span><i className="ng-lg-folder" /> 分组星群</span>
        <span><i className="ng-lg-note" /> 笔记（点击打开）</span>
        <span><i className="ng-lg-link" /> 笔记双链</span>
        <span><i className="ng-lg-plink" /> 项目归属</span>
        <span><i className="ng-lg-tlink" /> 标签桥接</span>
        <span className="note-graph-hint">滚轮缩放 · 拖拽节点实时联动 · 悬停高亮邻接 · 点击图例显隐分组</span>
      </div>
    </Modal>
  );
}
