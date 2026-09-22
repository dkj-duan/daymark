import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { App as AntApp, Button, Empty, Input, Select, Tooltip, Typography } from 'antd';
import {
  ApiOutlined, CopyOutlined, DesktopOutlined, ReloadOutlined,
  SearchOutlined, StopOutlined,
} from '@ant-design/icons';
import { api } from '../api.js';
import { PageLoading, PageError, FreshAt, BackToTop } from '../ui.jsx';

/** 行唯一键：同一 PID 可监听多个地址/端口，必须按 地址+端口+PID 选中 */
function rowKey(r) {
  return r.key || `${r.addr}:${r.port}:${r.pid}`;
}

function addrKind(addr) {
  const a = String(addr || '').toLowerCase();
  if (a === '0.0.0.0' || a === '::' || a === '*') return { label: '全部网卡', tone: 'all' };
  if (a === '127.0.0.1' || a === '::1' || a.startsWith('127.')) return { label: '本机回环', tone: 'loop' };
  return { label: '指定地址', tone: 'lan' };
}

const KIND_OPTIONS = [
  { label: '全部', value: 'all' },
  { label: '全部网卡', value: 'net' },
  { label: '本机回环', value: 'loop' },
  { label: '指定地址', value: 'lan' },
];

const SORT_OPTIONS = [
  { label: '端口', value: 'port' },
  { label: '进程', value: 'proc' },
  { label: 'PID', value: 'pid' },
];

/** 空检查器快捷入口：只写入搜索框，纯前端过滤 */
const QUICK_PORTS = [
  { port: '80', label: 'HTTP' },
  { port: '443', label: 'HTTPS' },
  { port: '3306', label: 'MySQL' },
  { port: '5432', label: 'PG' },
  { port: '6379', label: 'Redis' },
  { port: '8080', label: 'Alt' },
];

function sortRows(list, mode) {
  const arr = [...list];
  if (mode === 'proc') {
    arr.sort((a, b) => String(a.process || a.name || '').localeCompare(String(b.process || b.name || ''), 'zh')
      || a.port - b.port || a.pid - b.pid);
  } else if (mode === 'pid') {
    arr.sort((a, b) => a.pid - b.pid || a.port - b.port || String(a.addr).localeCompare(b.addr));
  } else {
    arr.sort((a, b) => a.port - b.port || a.pid - b.pid || String(a.addr).localeCompare(b.addr));
  }
  return arr;
}

function matchKind(row, kindFilter) {
  if (kindFilter === 'all') return true;
  const tone = addrKind(row.addr).tone;
  if (kindFilter === 'net') return tone === 'all';
  return tone === kindFilter;
}

/**
 * 端口监听 · 极简扫读：大号端口 + 色点类型，详情/关闭在右侧检查器
 */
export default function PortsPage({ initialQ = '', selectedPid = null }) {
  const { message, modal } = AntApp.useApp();
  const [rows, setRows] = useState(null);
  const [freshAt, setFreshAt] = useState(null);
  const [loadError, setLoadError] = useState(false);
  const [q, setQ] = useState(initialQ);
  const [kindFilter, setKindFilter] = useState('all');
  const [selKey, setSelKey] = useState(null);
  const [sortMode, setSortMode] = useState('port');
  const [busy, setBusy] = useState(false);
  const [killing, setKilling] = useState(false);
  const rowsRef = useRef(null);
  const listRef = useRef(null);

  useEffect(() => {
    if (initialQ) setQ(initialQ);
  }, [initialQ]);

  const load = useCallback(async (force = false) => {
    setLoadError(false);
    try {
      const d = await api('GET', `/api/ports${force ? '?force=1' : ''}`);
      const list = d.ports || [];
      rowsRef.current = list;
      setRows(list);
      setFreshAt(Date.now());
    } catch (e) {
      setLoadError(true);
      if (rowsRef.current == null) message.error(e.message);
    }
  }, [message]);

  useEffect(() => {
    load(true);
    const t = setInterval(() => { if (!document.hidden) load(false); }, 15000);
    return () => clearInterval(t);
  }, [load]);

  /* 全局搜索带 pid+端口进入：只选中匹配的那一行 */
  useEffect(() => {
    if (selectedPid == null || !rows) return;
    const portS = String(initialQ || '').trim();
    const hit = rows.find((r) => r.pid === selectedPid && (!portS || String(r.port) === portS))
      || rows.find((r) => r.pid === selectedPid && portS && String(r.port).includes(portS))
      || null;
    if (hit) setSelKey(rowKey(hit));
  }, [selectedPid, initialQ, rows]);

  useEffect(() => {
    if (!selKey || !listRef.current) return;
    const el = listRef.current.querySelector(`[data-key="${CSS.escape(selKey)}"]`);
    if (el) el.scrollIntoView({ block: 'nearest', behavior: 'smooth' });
  }, [selKey, rows]);

  const filtered = useMemo(() => {
    const list = rows ?? [];
    const s = q.trim().toLowerCase();
    const base = (s
      ? list.filter((r) => (
        String(r.port).includes(s)
        || String(r.addr).toLowerCase().includes(s)
        || String(r.process || '').toLowerCase().includes(s)
        || String(r.pid).includes(s)
        || String(r.name || '').toLowerCase().includes(s)
      ))
      : list).filter((r) => matchKind(r, kindFilter));
    return sortRows(base, sortMode);
  }, [rows, q, kindFilter, sortMode]);

  const selected = useMemo(
    () => filtered.find((r) => rowKey(r) === selKey)
      || (rows || []).find((r) => rowKey(r) === selKey)
      || null,
    [filtered, rows, selKey],
  );

  const siblings = useMemo(() => {
    if (!selected) return [];
    return (rows || []).filter((r) => r.pid === selected.pid && rowKey(r) !== rowKey(selected))
      .sort((a, b) => a.port - b.port);
  }, [rows, selected]);

  const stats = useMemo(() => {
    const list = rows ?? [];
    return {
      total: list.length,
      ports: new Set(list.map((r) => r.port)).size,
      pids: new Set(list.map((r) => r.pid)).size,
      filtered: filtered.length,
    };
  }, [rows, filtered.length]);

  const filterActive = Boolean(q.trim()) || kindFilter !== 'all';

  const killPort = (row) => {
    const label = `${row.addr}:${row.port}`;
    modal.confirm({
      title: `关闭端口 ${label}？`,
      width: 480,
      content: (
        <div style={{ fontSize: 13, lineHeight: 1.7 }}>
          <p>将强制结束进程以停止监听：</p>
          <p style={{
            background: 'var(--orange-bg)',
            border: '1px solid var(--orange)',
            borderRadius: 8,
            padding: '8px 12px',
            color: 'var(--text)',
          }}
          >
            <b>{row.process || '未知进程'}</b>
            <br />
            PID <b>{row.pid}</b> · {row.addr}:{row.port}
          </p>
          <Typography.Text type="secondary" style={{ fontSize: 12 }}>
            结束的是该进程（可能同时占用多个端口）；系统关键进程请勿结束。
          </Typography.Text>
        </div>
      ),
      okText: '结束进程并关闭端口',
      okButtonProps: { danger: true },
      cancelText: '取消',
      onOk: async () => {
        const key = rowKey(row);
        setKilling(true);
        setBusy(true);
        try {
          await api('POST', '/api/ports/kill', { pid: row.pid, port: row.port });
          message.success(`已结束 PID ${row.pid}（进程占用的监听会一并消失）`);
          if (selKey === key) setSelKey(null);
          await load(true);
        } catch (e) {
          message.error(e.message || '关闭失败');
          await load(true);
        }
        setBusy(false);
        setKilling(false);
      },
    });
  };

  const copyAddr = async (row) => {
    const text = `${row.addr}:${row.port}`;
    try {
      await navigator.clipboard.writeText(text);
      message.success(`已复制 ${text}`);
    } catch {
      message.warning(text);
    }
  };

  if (rows === null && loadError) return <PageError onRetry={() => load(true)} />;
  if (rows === null) return <PageLoading minHeight={200} />;

  const showClearFilter = filtered.length === 0 && filterActive;

  return (
    <div className="page-screen ports-screen">
      <header className="fit-none ports-head">
        <div className="ports-head-top">
          <div className="ports-head-title">
            <span className="ports-head-ico"><ApiOutlined /></span>
            <div>
              <h1 className="page-title" style={{ margin: 0 }}>
                端口监听
                <span className="sub">本机 TCP LISTEN · 点选行，操作在右侧</span>
              </h1>
            </div>
          </div>
          <FreshAt time={freshAt} />
          <Button
            icon={<ReloadOutlined spin={busy} />}
            loading={busy}
            onClick={() => load(true)}
          >
            重新扫描
          </Button>
        </div>

        <div className="ports-summary-line" aria-label="监听概览">
          <b>{stats.ports}</b> 端口 · <b>{stats.total}</b> 监听 · <b>{stats.pids}</b> 进程
          {filterActive && (
            <span className="ports-summary-filter"> · {stats.filtered} 筛选</span>
          )}
        </div>
      </header>

      <div className="ports-body">
        <section className="ports-list-pane card" aria-label="监听列表">
          <div className="ports-list-toolbar">
            <Input
              allowClear
              prefix={<SearchOutlined style={{ color: 'var(--text3)' }} />}
              placeholder="搜索端口 / 进程 / PID / 地址"
              value={q}
              onChange={(e) => setQ(e.target.value)}
            />
            <label className="ports-tool">
              <span>范围</span>
              <Select
                size="small"
                value={kindFilter}
                onChange={setKindFilter}
                options={KIND_OPTIONS}
                popupMatchSelectWidth
                style={{ minWidth: 104 }}
              />
            </label>
            <label className="ports-tool">
              <span>排序</span>
              <Select
                size="small"
                value={sortMode}
                onChange={setSortMode}
                options={SORT_OPTIONS}
                popupMatchSelectWidth
                style={{ minWidth: 84 }}
              />
            </label>
            {selKey && (
              <Button size="small" type="text" className="ports-clear-sel" onClick={() => setSelKey(null)}>
                取消
              </Button>
            )}
          </div>

          <div className="ports-col-head" aria-hidden="true">
            <span>端口</span>
            <span>进程</span>
            <span>地址</span>
            <span>PID</span>
          </div>

          <div className="ports-list" ref={listRef}>
            {filtered.length === 0 ? (
              <Empty
                style={{ padding: '48px 0' }}
                description={(
                  <span>
                    {filterActive ? '没有匹配的监听端口' : '没有发现 TCP LISTEN 端口'}
                    {showClearFilter && (
                      <>
                        {' · '}
                        <button
                          type="button"
                          className="link-btn"
                          onClick={() => { setQ(''); setKindFilter('all'); }}
                        >
                          清除筛选
                        </button>
                      </>
                    )}
                  </span>
                )}
              />
            ) : filtered.map((r) => {
              const key = rowKey(r);
              const active = selKey === key;
              const kind = addrKind(r.addr);
              return (
                <button
                  key={key}
                  type="button"
                  data-key={key}
                  className={`ports-row-btn${active ? ' active' : ''}`}
                  onClick={() => setSelKey(active ? null : key)}
                  aria-pressed={active}
                  title={`${kind.label} · PID ${r.pid}`}
                >
                  <span className="ports-col-port">{r.port}</span>
                  <span className="ports-col-proc">
                    <i className={`ports-dot ports-dot-${kind.tone}`} aria-hidden="true" />
                    <span className="ports-proc-name">{r.process || r.name || '未知进程'}</span>
                  </span>
                  <span className="ports-col-addr">
                    <code className="ports-addr-text">{r.addr}</code>
                  </span>
                  <span className="ports-col-pid">{r.pid}</span>
                </button>
              );
            })}
            {filtered.length > 0 && (
              <div className="scroll-load-end">
                <span className="scroll-load-text">已显示全部 {filtered.length} 条</span>
              </div>
            )}
          </div>
          <BackToTop containerRef={listRef} />
        </section>

        <aside className="ports-inspector card" aria-label="监听详情">
          {!selected ? (
            <div className="ports-insp-empty">
              <div className="ports-insp-empty-ico"><ApiOutlined /></div>
              <div className="ports-insp-empty-title">选择一条监听</div>
              <div className="ports-insp-empty-sub">
                左侧点击行查看详情；关闭端口在右侧操作，避免误触。
              </div>
              <div className="ports-quick">
                <div className="ports-quick-title">按端口找</div>
                <div className="ports-quick-list">
                  {QUICK_PORTS.map((it) => (
                    <button
                      key={it.port}
                      type="button"
                      className="ports-quick-chip"
                      onClick={() => setQ(it.port)}
                      title={`筛选端口 ${it.port}（${it.label}）`}
                    >
                      :{it.port} {it.label}
                    </button>
                  ))}
                </div>
              </div>
            </div>
          ) : (
            <div className="ports-insp-body">
              <div className="ports-insp-head">
                <div className="ports-insp-port">{selected.port}</div>
                <div className="ports-insp-meta">
                  <div className="ports-insp-proc">{selected.process || selected.name || '未知进程'}</div>
                  <div className="ports-insp-sub">
                    <i className={`ports-dot ports-dot-${addrKind(selected.addr).tone}`} aria-hidden="true" />
                    {' '}
                    {addrKind(selected.addr).label}
                    {' · '}
                    <code>{selected.addr}:{selected.port}</code>
                  </div>
                </div>
              </div>

              <dl className="ports-insp-grid">
                <div>
                  <dt>PID</dt>
                  <dd>{selected.pid}</dd>
                </div>
                <div>
                  <dt>监听地址</dt>
                  <dd><code>{selected.addr}</code></dd>
                </div>
                <div>
                  <dt>端口</dt>
                  <dd>{selected.port}</dd>
                </div>
                <div>
                  <dt>同 PID 监听</dt>
                  <dd>{1 + siblings.length} 项</dd>
                </div>
              </dl>

              <div className="ports-insp-actions">
                <Tooltip title="复制 地址:端口">
                  <Button
                    icon={<CopyOutlined />}
                    onClick={() => copyAddr(selected)}
                  >
                    复制
                  </Button>
                </Tooltip>
                <Tooltip title="结束进程以关闭该端口">
                  <Button
                    className="port-kill-btn"
                    icon={<StopOutlined />}
                    loading={killing}
                    onClick={() => killPort(selected)}
                  >
                    关闭端口
                  </Button>
                </Tooltip>
              </div>

              {siblings.length > 0 && (
                <div className="ports-siblings">
                  <div className="ports-siblings-title">
                    同一进程的其他监听
                    <span>点选切换</span>
                  </div>
                  <div className="ports-siblings-list">
                    {siblings.map((s) => (
                      <button
                        key={rowKey(s)}
                        type="button"
                        className="ports-sib"
                        onClick={() => setSelKey(rowKey(s))}
                      >
                        <b>:{s.port}</b>
                        <code>{s.addr}</code>
                      </button>
                    ))}
                  </div>
                </div>
              )}

              <p className="ports-insp-note">
                结束进程会关闭该 PID 占用的全部监听；系统关键进程请勿结束。
              </p>
            </div>
          )}
        </aside>
      </div>
    </div>
  );
}
