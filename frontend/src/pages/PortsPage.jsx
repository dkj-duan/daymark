import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { App as AntApp, Button, Empty, Input, Segmented, Spin, Tooltip } from 'antd';
import {
  ClearOutlined, DesktopOutlined, ReloadOutlined,
  SearchOutlined, StopOutlined, DownOutlined, RightOutlined,
} from '@ant-design/icons';
import { api } from '../api.js';
import { PageError, FreshAt, BackToTop } from '../ui.jsx';

const TABS = [
  { label: '全部', value: 'all' },
  { label: 'CPU', value: 'cpu' },
  { label: '内存', value: 'mem' },
  { label: '网络', value: 'net' },
  { label: '界面', value: 'gui' },
  { label: '监听', value: 'listen' },
];

const PAGE = 80;

function fmtMem(mb) {
  const v = Number(mb) || 0;
  if (v >= 1024) return `${(v / 1024).toFixed(1)} GB`;
  if (v >= 1) return `${v.toFixed(1)} MB`;
  return `${(v * 1024).toFixed(0)} KB`;
}

function cpuTone(pct) {
  if (pct >= 40) return 'hi';
  if (pct >= 15) return 'mid';
  if (pct > 0) return 'lo';
  return 'idle';
}

/** 沿 parent 链判断是否应可见：根始终可见；子节点需祖先均在 expanded 中 */
function isVisibleInTree(row, byPid, expanded) {
  if (!row.depth) return true;
  let cur = row;
  let guard = 0;
  while (cur.depth > 0 && guard++ < 8) {
    const pp = cur.parent;
    if (!pp || !expanded.has(pp)) return false;
    cur = byPid.get(pp);
    if (!cur) return false;
  }
  return true;
}

/** 进程管理：树形默认折叠 + 滚动加载 + 返回顶部 */
export default function PortsPage({ initialQ = '', selectedPid = null }) {
  const { message, modal } = AntApp.useApp();
  const [rows, setRows] = useState([]);
  const [total, setTotal] = useState(0);
  const [filteredCount, setFilteredCount] = useState(0);
  const [summary, setSummary] = useState(null);
  const [freshAt, setFreshAt] = useState(null);
  const [loadError, setLoadError] = useState(false);
  const [loading, setLoading] = useState(false);
  const [loadingMore, setLoadingMore] = useState(false);
  const [q, setQ] = useState(initialQ);
  const [tab, setTab] = useState('all');
  const [selPid, setSelPid] = useState(null);
  const [detail, setDetail] = useState(null);
  const [killing, setKilling] = useState(false);
  const [hasMore, setHasMore] = useState(false);
  const [icons, setIcons] = useState({});
  const [expanded, setExpanded] = useState(() => new Set());
  const [expandAll, setExpandAll] = useState(false);
  const offsetRef = useRef(0);
  const rowsRef = useRef([]);
  const listRef = useRef(null);
  const loadingMoreRef = useRef(false);

  useEffect(() => {
    if (initialQ) setQ(initialQ);
  }, [initialQ]);

  const load = useCallback(async ({ force = false, reset = true, keepLen = false, silent = false } = {}) => {
    if (reset && !silent) setLoading(true);
    if (!reset) {
      if (loadingMoreRef.current) return;
      loadingMoreRef.current = true;
      setLoadingMore(true);
    }
    setLoadError(false);
    try {
      const prevLen = rowsRef.current.length;
      const want = keepLen && prevLen > 0
        ? Math.min(400, Math.max(PAGE, prevLen))
        : PAGE;
      const offset = reset ? 0 : offsetRef.current;
      const qs = `?force=${force ? 1 : 0}&tab=${encodeURIComponent(tab)}`
        + `&limit=${want}&offset=${offset}`;
      const d = await api('GET', `/api/processes${qs}`);
      const list = d.processes || [];
      /* offset 是服务端「根块」序号，不要再 +list.length（含子进程会错位） */
      offsetRef.current = Number(d.offset) || 0;
      const next = reset ? list : [...rowsRef.current, ...list];
      rowsRef.current = next;
      setRows(next);
      setTotal(d.total || 0);
      setFilteredCount(d.count || 0);
      setSummary(d.summary || null);
      const rootsCount = d.roots ?? d.count ?? 0;
      setHasMore(offsetRef.current < rootsCount);
      setFreshAt(Date.now());
    } catch (e) {
      setLoadError(true);
      if (!reset || rowsRef.current.length === 0) message.error(e.message);
    } finally {
      if (reset && !silent) setLoading(false);
      if (!reset) {
        loadingMoreRef.current = false;
        setLoadingMore(false);
      }
    }
  }, [message, tab]);

  useEffect(() => {
    rowsRef.current = [];
    setRows([]);
    setHasMore(false);
    setDetail(null);
    setSelPid(null);
    setIcons({});
    setExpanded(new Set());
    setExpandAll(false);
    load({ force: true, reset: true });
    const t = setInterval(() => {
      if (document.hidden) return;
      const loaded = rowsRef.current.length;
      load({ force: false, reset: true, keepLen: loaded > PAGE, silent: true });
    }, 20000);
    return () => clearInterval(t);
  }, [load]);

  useEffect(() => {
    if (!rows.length) return undefined;
    let alive = true;
    const t = setTimeout(async () => {
      try {
        const visible = rows.filter((r) => r.depth === 0).slice(0, 50);
        const pids = visible.map((r) => r.pid);
        const d = await api('GET', `/api/processes/icons?pids=${pids.join(',')}`);
        if (alive && d.icons) setIcons((prev) => ({ ...prev, ...d.icons }));
      } catch { /* ignore */ }
    }, 80);
    return () => { alive = false; clearTimeout(t); };
  }, [rows]);

  useEffect(() => {
    if (selPid == null) { setDetail(null); return undefined; }
    let alive = true;
    api('GET', `/api/processes/detail?pid=${selPid}`).then((d) => {
      if (alive) setDetail(d.process || null);
    }).catch(() => { if (alive) setDetail(rowsRef.current.find((r) => r.pid === selPid) || null); });
    return () => { alive = false; };
  }, [selPid]);

  useEffect(() => {
    if (selectedPid != null) setSelPid(selectedPid);
  }, [selectedPid]);

  /* 滚动到底自动加载 */
  useEffect(() => {
    const el = listRef.current;
    if (!el) return undefined;
    const onScroll = () => {
      if (!hasMore || loadingMoreRef.current) return;
      if (el.scrollTop + el.clientHeight >= el.scrollHeight - 80) {
        load({ reset: false });
      }
    };
    el.addEventListener('scroll', onScroll, { passive: true });
    return () => el.removeEventListener('scroll', onScroll);
  }, [hasMore, load, rows.length]);

  const toggleExpand = async (pid) => {
    setExpanded((prev) => {
      const next = new Set(prev);
      if (next.has(pid)) next.delete(pid);
      else next.add(pid);
      return next;
    });
    /* 若子进程尚未加载，补拉直到出现子行或没有更多 */
    const hasChildInCache = rowsRef.current.some((r) => r.parent === pid);
    if (!hasChildInCache && hasMore && !loadingMoreRef.current) {
      await load({ reset: false });
    }
  };

  const toggleExpandAll = () => {
    if (expandAll) {
      setExpanded(new Set());
      setExpandAll(false);
    } else {
      const roots = rowsRef.current.filter((r) => !r.depth).map((r) => r.pid);
      setExpanded(new Set(roots));
      setExpandAll(true);
      if (hasMore && !loadingMoreRef.current) load({ reset: false });
    }
  };

  const selected = useMemo(
    () => detail || rows.find((r) => r.pid === selPid) || null,
    [detail, rows, selPid],
  );

  const killProc = (row) => {
    modal.confirm({
      title: '结束进程？',
      width: 460,
      content: (
        <div style={{ fontSize: 13, lineHeight: 1.7 }}>
          <p>将强制结束该进程，未保存数据可能丢失：</p>
          <p style={{
            background: 'var(--orange-bg)',
            border: '1px solid var(--orange)',
            borderRadius: 8,
            padding: '8px 12px',
          }}
          >
            <b>{row.name}</b> · PID {row.pid}
            {row.listen_ports?.length ? <><br />监听：{row.listen_ports.join(', ')}</> : null}
            {detail?.path ? <><br /><code style={{ fontSize: 11 }}>{detail.path}</code></> : null}
          </p>
        </div>
      ),
      okText: '结束进程',
      okButtonProps: { danger: true },
      cancelText: '取消',
      onOk: async () => {
        setKilling(true);
        try {
          await api('POST', '/api/processes/kill', { pid: row.pid });
          message.success(`已结束 PID ${row.pid}`);
          setSelPid(null);
          setDetail(null);
          await load({ force: true, reset: true });
        } catch (e) {
          message.error(e.message);
        } finally {
          setKilling(false);
        }
      },
    });
  };

  const totalMem = summary?.mem_mb || 0;
  const clientQ = q.trim().toLowerCase();

  const byPid = useMemo(() => {
    const m = new Map();
    rows.forEach((r) => m.set(r.pid, r));
    return m;
  }, [rows]);

  /* 可见行：本地搜索命中行 + 其父链展开；无搜索时按折叠规则 */
  const viewRows = useMemo(() => {
    if (clientQ) {
      const hit = new Set();
      const match = (r) => String(r.name || '').toLowerCase().includes(clientQ)
        || String(r.pid).includes(clientQ)
        || (r.listen_ports || []).some((p) => String(p).includes(clientQ));
      rows.forEach((r) => { if (match(r)) hit.add(r.pid); });
      /* 命中子进程时把祖先也显示出来，便于定位 */
      const show = new Set(hit);
      hit.forEach((pid) => {
        let cur = byPid.get(pid);
        let g = 0;
        while (cur && cur.depth > 0 && g++ < 8) {
          show.add(cur.parent);
          cur = byPid.get(cur.parent);
        }
      });
      return rows.filter((r) => show.has(r.pid));
    }
    if (expandAll) return rows;
    return rows.filter((r) => isVisibleInTree(r, byPid, expanded));
  }, [rows, clientQ, expanded, expandAll, byPid]);

  /* 可见的根数量（含子计数） */
  const rootStats = useMemo(() => {
    const roots = rows.filter((r) => !r.depth);
    let kids = 0;
    roots.forEach((r) => {
      kids += rows.filter((c) => c.parent === r.pid).length;
    });
    return { roots: roots.length, kids };
  }, [rows]);

  if (loadError && rows.length === 0) {
    return (
      <div className="page">
        <PageError description="获取进程列表失败" onRetry={() => load({ force: true, reset: true })} />
      </div>
    );
  }

  return (
    <div className="page pm-screen">
      {/* ── 顶部工作区标题 ── */}
      <header className="pm-hero">
        <div className="pm-hero-main">
          <div className="pm-title">
            <span className="pm-title-ico"><DesktopOutlined /></span>
            <div>
              <div className="pm-title-main">进程管理</div>
              <div className="pm-title-sub">主进程在上 · 子进程默认折叠 · 滚动加载</div>
            </div>
          </div>
          <div className="pm-head-acts">
            <FreshAt time={freshAt} />
            <Button
              size="small"
              ghost
              className="pm-btn"
              icon={<ReloadOutlined spin={loading} />}
              onClick={() => load({ force: true, reset: true })}
            >
              刷新
            </Button>
          </div>
        </div>

        <div className="pm-metrics">
          <div className="pm-metric">
            <em>进程</em>
            <b>{summary?.count ?? '—'}</b>
          </div>
          <i />
          <div className="pm-metric">
            <em>CPU</em>
            <b className={cpuTone(summary?.cpu_pct || 0)}>{summary?.cpu_pct ?? 0}%</b>
          </div>
          <i />
          <div className="pm-metric">
            <em>内存</em>
            <b>{fmtMem(totalMem)}</b>
          </div>
          <i />
          <div className="pm-metric">
            <em>监听</em>
            <b>{summary?.listening ?? 0}</b>
          </div>
          <i />
          <div className="pm-metric">
            <em>连接</em>
            <b>{summary?.net ?? 0}</b>
          </div>
          <i />
          <div className="pm-metric">
            <em>主进程</em>
            <b>{rootStats.roots}</b>
          </div>
        </div>

        <div className="pm-tools">
          <Segmented size="small" value={tab} onChange={setTab} options={TABS} />
          <div className="pm-search">
            <Input
              allowClear
              size="small"
              prefix={<SearchOutlined style={{ color: 'var(--text3)' }} />}
              placeholder="进程名 / PID / 端口…"
              value={q}
              onChange={(e) => setQ(e.target.value)}
              onPressEnter={() => load({ force: false, reset: true })}
              suffix={q ? (
                <ClearOutlined onClick={() => { setQ(''); load({ reset: true }); }} />
              ) : null}
            />
          </div>
          <Button size="small" type="text" onClick={toggleExpandAll}>
            {expandAll ? '全部折叠' : '展开主进程'}
          </Button>
          <span className="pm-count">
            显示 {viewRows.length}
            {clientQ ? ` / 匹配` : ''}
            {' · 共 '}
            {filteredCount}
          </span>
        </div>
      </header>

      <div className="pm-body">
        {/* ── 左：进程树 ── */}
        <section className="pm-list card" aria-label="进程列表">
          <div className="pm-col-head">
            <span className="c-name">进程</span>
            <span className="c-pid">PID</span>
            <span className="c-cpu">CPU</span>
            <span className="c-mem">内存</span>
            <span className="c-port">端口 / 连接</span>
            <span className="c-act" />
          </div>

          <div className="pm-rows" ref={listRef}>
            {loading && rows.length === 0 ? (
              <div className="pm-loading"><Spin /> 扫描进程树…</div>
            ) : viewRows.length === 0 ? (
              <Empty style={{ padding: '40px 0' }} description={clientQ ? '没有匹配进程' : '暂无进程'} />
            ) : viewRows.map((r) => {
              const active = selPid === r.pid;
              const depth = Math.min(6, r.depth || 0);
              const hasKids = rows.some((c) => c.parent === r.pid && c.pid !== r.pid);
              const open = expanded.has(r.pid) || expandAll;
              return (
                <div
                  key={r.pid}
                  className={`pm-row${active ? ' active' : ''}${depth ? ' child' : ' root'}`}
                  style={{ '--d': depth }}
                  onClick={() => setSelPid(active ? null : r.pid)}
                >
                  <span className="c-name" title={r.name}>
                    {depth === 0 && (
                      <button
                        type="button"
                        className={`pm-twisty${hasKids ? '' : ' empty'}${open ? ' open' : ''}`}
                        aria-label={open ? '折叠' : '展开'}
                        onClick={(e) => {
                          e.stopPropagation();
                          if (hasKids) toggleExpand(r.pid);
                        }}
                      >
                        {hasKids ? (open ? <DownOutlined /> : <RightOutlined />) : null}
                      </button>
                    )}
                    {depth > 0 && <span className="pm-tree-elbow" aria-hidden="true" />}
                    {icons[r.pid] ? (
                      <img className="pm-ico" src={icons[r.pid]} alt="" width={16} height={16} />
                    ) : (
                      <i
                        className={`pm-dot${r.gui ? ' gui' : r.port_count ? ' listen' : ' bg'}`}
                      />
                    )}
                    <span className="pm-name-text">{r.name}</span>
                    {depth === 0 && hasKids && (
                      <span className="pm-kids">
                        {rows.filter((c) => c.parent === r.pid && c.pid !== r.pid).length} 子
                      </span>
                    )}
                    {depth === 0 && !r.gui && !r.port_count && !r.conns && (
                      <span className="pm-tag">后台</span>
                    )}
                  </span>
                  <span className="c-pid">{r.pid}</span>
                  <span className="c-cpu">
                    <i className={`pm-bar pm-bar-${cpuTone(r.cpu_pct)}`}>
                      <b style={{ width: `${Math.min(100, r.cpu_pct || 0)}%` }} />
                    </i>
                    <em>{r.cpu_pct ? `${r.cpu_pct}%` : '—'}</em>
                  </span>
                  <span className="c-mem">
                    <i className="pm-bar pm-bar-mem">
                      <b style={{
                        width: totalMem
                          ? `${Math.min(100, ((r.mem_mb || 0) / totalMem) * 100 * 3)}%`
                          : '0%',
                      }}
                      />
                    </i>
                    <em>{fmtMem(r.mem_mb)}</em>
                  </span>
                  <span className="c-port">
                    {r.listen_ports?.length
                      ? <code>{r.listen_ports.slice(0, 5).join(' ')}</code>
                      : <span className="muted">{r.conns ? `${r.conns} 连接` : '—'}</span>}
                  </span>
                  <span className="c-act">
                    <Tooltip title="结束进程">
                      <Button
                        size="small"
                        type="text"
                        danger
                        icon={<StopOutlined />}
                        loading={killing && active}
                        onClick={(e) => { e.stopPropagation(); killProc(r); }}
                      />
                    </Tooltip>
                  </span>
                </div>
              );
            })}

            <div id="pm-sentinel" className="pm-sentinel" aria-hidden="true">
              {loadingMore && (
                <span className="pm-sentinel-text"><Spin size="small" /> 加载中…</span>
              )}
              {!hasMore && rows.length > 0 && (
                <span className="pm-sentinel-text">
                  已加载 {rows.length} / {filteredCount}
                  {expandAll || expanded.size ? '' : ' · 子进程默认折叠'}
                </span>
              )}
              {hasMore && !loadingMore && (
                <span className="pm-sentinel-text">
                  <DownOutlined /> 继续下滑加载主进程
                </span>
              )}
            </div>
          </div>

          <BackToTop containerRef={listRef} threshold={240} fixed />
        </section>

        {/* ── 右：详情 ── */}
        <aside className="pm-detail card" aria-label="进程详情">
          {!selected ? (
            <div className="pm-empty">
              <DesktopOutlined />
              <p>选择进程查看详情</p>
              <span>点行选择；点 ▸ 展开子进程。路径仅在选中时读取。</span>
            </div>
          ) : (
            <div className="pm-detail-body">
              <div className="pm-detail-head">
                {icons[selected.pid] ? (
                  <img className="pm-ico big" src={icons[selected.pid]} alt="" width={40} height={40} />
                ) : (
                  <span className="pm-ico big placeholder" />
                )}
                <div className="pm-detail-titles">
                  <div className="pm-detail-name">{selected.name}</div>
                  <div className="pm-detail-pid">PID {selected.pid}</div>
                </div>
              </div>
              <div className="pm-kv">
                <div><span>内存</span><b>{fmtMem(selected.mem_mb)}</b></div>
                <div><span>CPU</span><b>{selected.cpu_pct}%</b></div>
                <div><span>类型</span><b>{selected.gui ? '界面应用' : '后台'}</b></div>
                <div><span>连接</span><b>{selected.conns || 0}</b></div>
                <div className="full">
                  <span>父进程</span>
                  <b>{selected.parent
                    ? (byPid.get(selected.parent)?.name || `PID ${selected.parent}`)
                    : '—（主进程）'}
                  </b>
                </div>
                <div className="full">
                  <span>监听端口</span>
                  <b>{selected.listen_ports?.join(', ') || '无'}</b>
                </div>
                <div className="full">
                  <span>路径</span>
                  <b className="path">{detail?.path || selected.path || '读取中…'}</b>
                </div>
              </div>
              <div className="pm-detail-act">
                <Button
                  danger
                  block
                  icon={<StopOutlined />}
                  loading={killing}
                  onClick={() => killProc(selected)}
                >
                  结束进程
                </Button>
              </div>
            </div>
          )}
        </aside>
      </div>
    </div>
  );
}
