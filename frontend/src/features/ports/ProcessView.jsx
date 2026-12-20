import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { Alert, Button, Drawer, Empty, Select, Spin } from 'antd';
import {
  ApiOutlined, ArrowDownOutlined, ArrowUpOutlined, CaretRightOutlined, ClusterOutlined,
  DashboardOutlined, DoubleRightOutlined, DownOutlined, PauseOutlined, ReloadOutlined,
  RightOutlined, DatabaseOutlined,
} from '@ant-design/icons';
import PageHead from '../../components/PageHead.jsx';
import SearchInput from '../../components/SearchInput.jsx';
import { api } from '../../lib/api.js';
import { ancestors, fmtMemory, isTreeView, processIndex, processRows } from './processModel.js';
import useScrollRows from './useScrollRows.js';
import useSnapshotPoll from './useSnapshotPoll.js';
import { clock } from './PortPanels.jsx';
import ProcessDetails, { ProcessIcon } from './ProcessDetails.jsx';

const EMPTY = [];
const DEFAULT = { query: '', filter: 'all', sort: null };
const FILTERS = [
  { value: 'all', label: '全部进程' }, { value: 'gui', label: '窗口应用' },
  { value: 'net', label: 'TCP 活动' }, { value: 'listen', label: 'TCP 监听' },
];
const COLUMNS = [
  ['name', '进程名称'], ['pid', 'PID'], ['cpu_pct', 'CPU'], ['mem_mb', '内存'], ['conns', 'TCP 活动'],
];
const INTERVALS = [5, 10, 20, 30].map((value) => ({ value, label: value + ' 秒' }));

function useIcons(visible, active, selected) {
  const [cache, setCache] = useState(new Map());
  const [loading, setLoading] = useState(false);
  const needed = [selected, ...visible].filter((r) => r?.pid && !cache.has(r.key));
  const batch = [...new Map(needed.map((r) => [r.pid, r.key]))].slice(0, 40);
  const signature = JSON.stringify(batch);
  useEffect(() => {
    if (!active || loading || signature === '[]') return undefined;
    const entries = JSON.parse(signature);
    const timer = setTimeout(async () => {
      setLoading(true);
      try {
        const ids = entries.map(([pid]) => pid).join(',');
        const data = await api('GET', '/api/processes/icons?pids=' + ids);
        setCache((prev) => {
          const next = new Map(prev);
          for (const [pid, key] of entries) next.set(key, data.icons?.[pid] || null);
          while (next.size > 600) next.delete(next.keys().next().value);
          return next;
        });
      } catch {
        // 图标不可用时沿用首字母，避免在接口异常时反复重试。
        setCache((prev) => new Map([...prev, ...entries.map(([, key]) => [key, null])]));
      } finally {
        setLoading(false);
      }
    }, 220);
    return () => clearTimeout(timer);
  }, [signature, active, loading]);
  return cache;
}

function Resource({ value, ratio }) {
  return <span className="pm-resource">
    <span>{value}</span><i><b style={{ width: Math.min(100, Math.max(0, ratio)) + '%' }} /></i>
  </span>;
}

function Ranking({ rows, locate }) {
  const top = useMemo(() => [...rows].sort((a, b) => b.mem_mb - a.mem_mb).slice(0, 5), [rows]);
  return (
    <aside className="card pm-side">
      <h3>内存占用前五</h3>
      {top.map((row, i) => (
        <button type="button" className="pm-rank" key={row.key} onClick={() => locate(row)}>
          <b>{i + 1}</b><span className="ep-cut" title={row.name}>{row.name}</span>
          <small>{fmtMemory(row.mem_mb)}</small>
        </button>
      ))}
      <p className="pm-guide">选择进程可查看父子关系、监听端口与可执行文件路径。</p>
    </aside>
  );
}

export default function ProcessView({ active, switcher, target, openPort }) {
  const [snapshot, setSnapshot] = useState(null);
  const [options, setOptions] = useState(DEFAULT);
  const [expanded, setExpanded] = useState(new Set());
  const [selectedKey, setSelectedKey] = useState(null);
  const [focus, setFocus] = useState(null);
  const [compact, setCompact] = useState(false);
  const [drawer, setDrawer] = useState(false);
  const screen = useRef(null);
  const pending = useRef(null);
  const accept = useCallback((data) => {
    if (!Array.isArray(data.processes) || data.processes.length !== data.total || !data.summary) {
      throw new Error('进程快照不完整');
    }
    setSnapshot(data);
    const alive = new Set(data.processes.map((r) => r.key));
    const hit = pending.current && data.processes.find((r) => r.pid === pending.current.pid);
    const parents = hit ? ancestors(hit, processIndex(data.processes).byPid) : EMPTY;
    setExpanded((prev) => {
      const next = new Set([...prev].filter((key) => alive.has(key)));
      for (const parent of parents) next.add(parent.key);
      return next;
    });
    if (pending.current) {
      if (hit) {
        setOptions(DEFAULT);
        setFocus({ key: hit.key });
      }
      setSelectedKey(hit?.key || null);
      setDrawer(!!hit);
      pending.current = null;
    } else {
      setSelectedKey((prev) => alive.has(prev) ? prev : null);
    }
  }, []);

  const poll = useSnapshotPoll(active, '/api/processes?view=tree&force=1', accept, 20);
  useEffect(() => {
    if (!target) return;
    pending.current = target;
    setOptions({ ...DEFAULT, query: 'pid:' + target.pid });
    setSelectedKey(null);
    setFocus(null);
    poll.refresh();
  }, [target, poll.refresh]);
  const rows = snapshot?.processes || EMPTY;
  const summary = snapshot?.summary;
  const index = useMemo(() => processIndex(rows), [rows]);
  const selected = rows.find((r) => r.key === selectedKey);
  const tree = isTreeView(options);
  const list = useMemo(() => processRows(rows, options, expanded), [rows, options, expanded]);
  const { ref, loaded, visible, before, after } = useScrollRows(list, {
    height: 48, resetKey: JSON.stringify([options, focus]), target: focus?.key, active,
  });
  const icons = useIcons(visible, active, selected);
  const { query, sort, filter } = options;
  const allOpen = index.children.size > 0 && list.length === rows.length;

  useEffect(() => {
    if (!active) return undefined;
    const observer = new ResizeObserver(([entry]) => setCompact(entry.contentRect.width < 820));
    observer.observe(screen.current);
    return () => observer.disconnect();
  }, [active]);

  function change(update) {
    pending.current = null;
    setOptions((prev) => ({ ...prev, ...update }));
    setFocus(null);
    setSelectedKey(null);
    setDrawer(false);
  }

  function toggle(key) {
    setExpanded((prev) => {
      const next = new Set(prev);
      if (!next.delete(key)) next.add(key);
      return next;
    });
  }

  function locate(row, showChildren = false) {
    setExpanded((prev) => {
      const next = new Set(prev);
      for (const r of ancestors(row, index.byPid)) next.add(r.key);
      if (showChildren) next.add(row.key);
      return next;
    });
    setOptions(DEFAULT);
    setSelectedKey(row.key);
    setDrawer(false);
    setFocus((prev) => ({ key: row.key, count: (prev?.count || 0) + 1 }));
  }

  function toggleAll() {
    setExpanded(allOpen ? new Set() : new Set(rows.filter((r) => index.children.has(r.pid)).map((r) => r.key)));
  }

  function select(row) {
    setSelectedKey(row.key);
    setDrawer(true);
  }

  function sortBy(field) {
    const firstDesc = field !== 'name' && field !== 'pid';
    const next = sort?.field !== field ? { field, desc: firstDesc }
      : sort.desc === firstDesc ? { field, desc: !firstDesc } : null;
    change({ sort: next });
  }

  const metrics = [
    [<ClusterOutlined />, '全部进程', summary?.count, tree, DEFAULT],
    [<DashboardOutlined />, 'CPU 占用', summary?.cpu_pct + '%', sort?.field === 'cpu_pct',
      { ...DEFAULT, sort: { field: 'cpu_pct', desc: true } }],
    [<DatabaseOutlined />, '内存合计', fmtMemory(summary?.mem_mb), sort?.field === 'mem_mb',
      { ...DEFAULT, sort: { field: 'mem_mb', desc: true } }],
    [<ApiOutlined />, '监听进程', summary?.listening, filter === 'listen', { ...DEFAULT, filter: 'listen' }],
  ];
  const details = selected && active ? (
    <ProcessDetails row={selected} index={index} icon={icons.get(selected.key)} compact={compact}
      locate={locate} openPort={(number, pid) => { setDrawer(false); openPort(number, pid); }}
      poll={poll} selfPid={snapshot.selfPid} />
  ) : null;

  return (
    <div ref={screen} className="page pm-screen" hidden={!active}>
      <PageHead icon={<ApiOutlined />} title="端口监听"
        sub={<span className={'ep-status' + (poll.error ? ' is-error' : poll.paused || !snapshot ? ' is-idle' : '')}>
          {poll.error ? '刷新失败' : poll.paused ? '已暂停' : snapshot ? '自动刷新' : '正在读取'}
          {snapshot && ' · ' + clock(snapshot.at)}
        </span>}
        acts={(
          <>
            <Select aria-label="进程刷新间隔" value={poll.interval} options={INTERVALS}
              onChange={poll.setIntervalSeconds} popupMatchSelectWidth={false} />
            <Button icon={poll.paused ? <CaretRightOutlined /> : <PauseOutlined />}
              onClick={() => poll.setPaused(!poll.paused)}>{poll.paused ? '继续' : '暂停'}</Button>
            <Button icon={<ReloadOutlined spin={poll.busy} />} disabled={poll.busy} onClick={poll.refresh}>刷新</Button>
          </>
        )}
        stats={switcher}
        tools={tree ? (
          <Button icon={<DoubleRightOutlined rotate={allOpen ? -90 : 90} />} onClick={toggleAll}
            disabled={!index.children.size}>{allOpen ? '全部折叠' : '全部展开'}</Button>
        ) : <Button icon={<ClusterOutlined />} onClick={() => change(DEFAULT)}>返回树形</Button>}
      />
      {poll.error && <Alert type="warning" showIcon message={poll.error + (snapshot ? '，保留上次成功结果' : '')} />}
      <div className="ep-metrics">
        {metrics.map(([icon, label, value, on, update]) => (
          <button type="button" key={label} aria-pressed={on} onClick={() => change(update)}>
            {icon}<span>{label}</span><b>{snapshot ? value : '—'}</b>
          </button>
        ))}
      </div>
      <div className="pm-body">
        <section className="pm-list card" aria-label="进程列表">
          <div className="ep-filters pm-search">
            <SearchInput placeholder="进程名、PID 或 port:8080" aria-label="搜索进程" maxLength={128}
              value={query} onChange={(e) => change({ query: e.target.value })} />
            <Select aria-label="进程类型" options={FILTERS} value={filter} onChange={(value) => change({ filter: value })} />
            <Button type="text" disabled={tree} onClick={() => change(DEFAULT)}>重置</Button>
          </div>
          <div className="pm-col-head">
            {COLUMNS.map(([field, title]) => (
              <button type="button" key={field} className={sort?.field === field ? 'active' : ''}
                onClick={() => sortBy(field)}>
                {title}{sort?.field === field && (sort.desc ? <ArrowDownOutlined /> : <ArrowUpOutlined />)}
              </button>
            ))}
          </div>
          <div className="pm-rows" ref={ref} aria-label={tree ? '进程树' : '匹配进程'}>
            <div style={{ height: before }} />
            {visible.map((r) => {
              const count = tree ? index.children.get(r.pid)?.length : 0;
              const open = expanded.has(r.key);
              const ports = r.listen_ports.join(', ');
              return (
                <div key={r.key} className={'pm-row' + (r.key === selectedKey ? ' active' : '')}
                  onClick={() => select(r)}>
                  <div className="pm-name" style={{ '--depth': tree ? Math.min(6, r.depth) : 0 }}>
                    {!!count && <button type="button" className="pm-twisty" aria-expanded={open}
                      aria-label={(open ? '折叠 ' : '展开 ') + r.name}
                      onClick={(e) => { e.stopPropagation(); toggle(r.key); }}>
                      {open ? <DownOutlined /> : <RightOutlined />}
                    </button>}
                    {tree && !count && <span className={'pm-elbow' + (r.depth ? ' nested' : '')} />}
                    <ProcessIcon row={r} src={icons.get(r.key)} />
                    <button className="ep-cut pm-name-button" type="button" title={r.name} aria-pressed={selectedKey === r.key}>
                      {r.name}
                    </button>
                    {!!count && <small title="直接子进程数">{count}</small>}
                  </div>
                  <span>{r.pid}</span>
                  <Resource value={r.cpu_pct + '%'} ratio={r.cpu_pct} />
                  <Resource value={fmtMemory(r.mem_mb)} ratio={100 * r.mem_mb / (summary.mem_mb || 1)} />
                  <span className={'ep-cut pm-net' + (ports ? ' listening' : '')} title={ports ? '监听 ' + ports : ''}>
                    {ports ? ':' + r.listen_ports.join('  :') : r.conns ? r.conns + ' 条' : '—'}
                  </span>
                </div>
              );
            })}
            <div style={{ height: after }} />
            {!list.length && (!snapshot && !poll.error ? <div className="ep-quiet"><Spin /></div>
              : <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description={poll.error ? '读取失败' : '没有匹配的进程'} />)}
          </div>
          <footer>
            <span>{tree ? '树形' : '匹配'} · {loaded < list.length
              ? '已加载 ' + loaded + ' / ' + list.length + ' · 下滑加载更多' : list.length + ' 个进程'}
              {tree && rows.length > list.length ? ' · 已折叠 ' + (rows.length - list.length) + ' 个' : ''}</span>
            <Button type="text" size="small" onClick={() => ref.current.scrollTo({ top: 0 })}>返回顶部</Button>
          </footer>
        </section>
        {compact
          ? <Drawer title="进程详情" width={360} open={active && !!selected && drawer}
            styles={{ body: { padding: 0 } }} onClose={() => setDrawer(false)}>{details}</Drawer>
          : details || <Ranking rows={rows} locate={locate} />}
      </div>
    </div>
  );
}
