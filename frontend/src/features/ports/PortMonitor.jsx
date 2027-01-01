import React, { useEffect, useMemo, useRef, useState } from 'react';
import { usePagePending } from '../../components/PagePreparation.jsx';
import { Alert, Button, Drawer, Empty, Select, Spin, Tooltip } from 'antd';
import {
  ApiOutlined, ArrowDownOutlined, ArrowUpOutlined, CloudServerOutlined, DownloadOutlined,
  HistoryOutlined, InfoCircleOutlined, PauseOutlined, CaretRightOutlined, ReloadOutlined,
  StarOutlined, SwapOutlined, UnorderedListOutlined,
} from '@ant-design/icons';
import PageHead from '../../components/PageHead.jsx';
import SearchInput from '../../components/SearchInput.jsx';
import { matchesQuery, scopes, sortRows, watchKey } from './model.js';
import { clock, Details, PortDrawer, WatchButton } from './PortPanels.jsx';
import usePortMonitor from './usePortMonitor.js';
import useScrollRows from './useScrollRows.js';
import './monitor.css';

const GROUPS = [
  ['all', '全部端点', <UnorderedListOutlined />],
  ['tcp', 'TCP 监听', <CloudServerOutlined />],
  ['udp', 'UDP 绑定', <SwapOutlined />],
  ['star', '已关注端点', <StarOutlined />],
];
const COLUMNS = [['port', '端口'], ['proto', '协议'], ['addr', '本地地址'], ['name', '进程'], ['pid', 'PID']];
const SCOPE_OPTIONS = [{ value: '', label: '全部范围' },
  ...Object.entries(scopes).map(([value, label]) => ({ value, label }))];
const FAMILY_OPTIONS = [{ value: 0, label: '全部 IP' }, { value: 4, label: 'IPv4' }, { value: 6, label: 'IPv6' }];
const INTERVALS = [2, 5, 10, 30].map((value) => ({ value, label: value + ' 秒' }));
const EMPTY = [];

function exportSnapshot(ports, at) {
  const data = JSON.stringify({ at, count: ports.length, ports }, null, 2);
  const url = URL.createObjectURL(new Blob([data], { type: 'application/json' }));
  const link = document.createElement('a');
  link.download = 'ports-' + at + '.json';
  link.href = url;
  link.click();
  setTimeout(() => URL.revokeObjectURL(url), 30000);
}

function PortTable({ monitor, rows, selected, onSelect, sort, onSort, reset, resetKey, active, target }) {
  const { ref, before, after, visible, loaded } = useScrollRows(rows, {
    height: 52, resetKey, target, active,
  });
  return (
    <>
      <div className="ep-scroll" ref={ref}>
        <table className="ep-table" aria-label="本机端口">
          <thead>
            <tr>
              <th aria-label="关注" />
              {COLUMNS.map(([field, label]) => (
                <th key={field} aria-sort={sort.field !== field ? 'none' : sort.desc ? 'descending' : 'ascending'}>
                  <button type="button" onClick={() => onSort({ field, desc: field === sort.field && !sort.desc })}>
                    {label}
                    {field === sort.field && (sort.desc ? <ArrowDownOutlined /> : <ArrowUpOutlined />)}
                  </button>
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {before > 0 && <tr aria-hidden="true" style={{ height: before }} />}
            {visible.map((r) => (
              <tr key={r.key} className={selected?.key === r.key ? 'is-selected' : ''}
                onClick={() => onSelect(r.key)}>
                <td><WatchButton row={r} monitor={monitor} /></td>
                <td><button type="button" className="ep-port" aria-pressed={selected?.key === r.key}
                  title="查看端口详情">{r.port}</button></td>
                <td><span className={'ep-proto ' + r.proto}>{r.proto.toUpperCase()}</span></td>
                <td title={r.addr}>
                  <span className="ep-cut">{r.addr}</span>
                  <small>{scopes[r.scope]}{r.family ? ' · IPv' + r.family : ''}</small>
                </td>
                <td title={r.name}>
                  <span className="ep-cut">{r.name}</span>
                  {monitor.added.has(r.key) && <small className="ep-new">刚刚新增</small>}
                </td>
                <td>{r.pid || '—'}</td>
              </tr>
            ))}
            {after > 0 && <tr aria-hidden="true" style={{ height: after }} />}
          </tbody>
        </table>
        {!rows.length && (!monitor.snapshot && !monitor.error ? <div className="ep-quiet"><Spin /></div> : (
          <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description={monitor.snapshot ? '没有匹配的端点' : '暂时无法获取端口'}>
            {monitor.snapshot ? <Button onClick={reset}>清除筛选</Button> : <Button onClick={monitor.refresh}>重试</Button>}
          </Empty>
        ))}
      </div>
      <footer>
        <span>{loaded < rows.length ? '已加载 ' + loaded + ' / ' + rows.length + ' · 下滑加载更多' : '共 ' + rows.length + ' 个端点'}</span>
        <Button type="text" size="small" onClick={() => ref.current.scrollTo({ top: 0 })}>返回顶部</Button>
      </footer>
    </>
  );
}

export default function PortMonitor({ active, initialQ, selectedPid, switcher, openProcess, jump }) {
  const monitor = usePortMonitor(active);
  usePagePending(active && !monitor.snapshot && !monitor.error);
  const { snapshot, watched, paused, error, busy } = monitor;
  const rows = snapshot?.ports || EMPTY;
  const [panel, setPanel] = useState(null);
  const [query, setQuery] = useState(initialQ);
  const [group, setGroup] = useState('all');
  const [scope, setScope] = useState('');
  const [family, setFamily] = useState(0);
  const [sort, setSort] = useState({ field: 'port', desc: false });
  const [selection, setSelection] = useState({ pid: selectedPid });
  const [compact, setCompact] = useState(false);
  const screen = useRef(null);
  useEffect(() => {
    if (!active) return undefined;
    const observer = new ResizeObserver(([entry]) => {
      const narrow = entry.contentRect.width < 796;
      setCompact(narrow);
      if (!narrow) setPanel((prev) => prev === 'detail' ? null : prev);
    });
    observer.observe(screen.current);
    return () => observer.disconnect();
  }, [active]);

  const counts = useMemo(() => {
    const result = { all: rows.length, tcp: 0, udp: 0, star: 0 };
    for (const r of rows) {
      result[r.proto] += 1;
      if (watched.has(watchKey(r))) result.star += 1;
    }
    return result;
  }, [rows, watched]);

  const filtered = useMemo(() => sortRows(rows.filter((r) => (
    (!family || family === r.family) && (!scope || r.scope === scope)
    && (group === 'star' ? watched.has(watchKey(r)) : group === 'all' || group === r.proto)
    && matchesQuery(r, query)
  )), sort.field, sort.desc), [rows, family, scope, group, watched, query, sort]);
  const selected = filtered.find((r) => selection.key ? r.key === selection.key : r.pid === selection.pid)
    || filtered[0];
  function selectRow(key) {
    setSelection({ key });
    if (compact) setPanel('detail');
  }

  function changeFilter(setter, value) {
    setter(value);
    setSelection({});
  }

  function locate(key = '', pid = null) {
    setPanel(null);
    setQuery(key.replace(':', ' '));
    setSelection({ pid });
    setScope('');
    setFamily(0);
    setGroup('all');
  }

  useEffect(() => {
    if (jump) {
      locate('tcp:' + jump.number, jump.pid);
      monitor.refresh();
    }
  }, [jump, monitor.refresh]);

  const details = (
    <Details row={selected} monitor={monitor} compact={compact} onLocate={locate}
      openProcess={(pid) => { setPanel(null); openProcess(pid); }}
      onHistory={() => setPanel('history')} />
  );
  return (
    <div className="page ep-screen" ref={screen} hidden={!active}>
      <PageHead icon={<ApiOutlined />} title="端口监听"
        sub={(
          <span className={'ep-status' + (error ? ' is-error' : paused || !snapshot ? ' is-idle' : '')} role="status">
            {error ? '刷新失败' : paused ? '已暂停' : snapshot ? '自动刷新' : '正在读取'}
            {snapshot && ' · ' + clock(snapshot.at)}
          </span>
        )}
        acts={(
          <>
            <Select aria-label="自动刷新间隔" value={monitor.interval} options={INTERVALS}
              onChange={monitor.setIntervalSeconds} popupMatchSelectWidth={false} />
            <Button icon={paused ? <CaretRightOutlined /> : <PauseOutlined />}
              onClick={() => monitor.setPaused(!paused)}>{paused ? '继续' : '暂停'}</Button>
            <Button icon={<ReloadOutlined spin={busy} />} disabled={busy} onClick={monitor.refresh}>刷新</Button>
            <Tooltip title="将全部筛选结果导出为 JSON">
              <Button icon={<DownloadOutlined />} disabled={!filtered.length}
                onClick={() => exportSnapshot(filtered, snapshot.at)}>导出快照</Button>
            </Tooltip>
          </>
        )}
        stats={switcher}
        tools={(
          <>
            <Button type="text" icon={<HistoryOutlined />} onClick={() => setPanel('history')}>
              变化记录{monitor.events.length ? ' (' + monitor.events.length + ')' : ''}
            </Button>
            <Button icon={<StarOutlined />} onClick={() => setPanel('watch')}>关注管理</Button>
          </>
        )}
      />
      {error && <Alert showIcon type="warning" message={error + (snapshot ? '，保留上次成功结果' : '')} />}
      <div className="ep-metrics">
        {GROUPS.map(([key, label, icon]) => (
          <button key={key} type="button" aria-pressed={group === key} onClick={() => changeFilter(setGroup, key)}>
            {icon}<span>{label}</span><b>{snapshot ? counts[key] : '—'}</b>
          </button>
        ))}
      </div>
      <div className="ep-work">
        <section className="ep-list card" aria-label="端口列表">
          <div className="ep-filters">
            <SearchInput value={query} onChange={(e) => changeFilter(setQuery, e.target.value)} maxLength={128}
              placeholder="端口、进程、地址或 pid:1234" aria-label="搜索端口"
              suffix={<Tooltip title="数字精确查端口，支持范围 3000-3999。空格可组合条件，如 tcp pid:1234。"><InfoCircleOutlined /></Tooltip>} />
            <Select aria-label="绑定范围" value={scope} options={SCOPE_OPTIONS} onChange={(v) => changeFilter(setScope, v)} />
            <Select aria-label="IP 版本" value={family} options={FAMILY_OPTIONS} onChange={(v) => changeFilter(setFamily, v)} />
            <Button type="text" onClick={() => locate()} disabled={!(query || family || scope || group !== 'all')}>重置</Button>
          </div>
          <PortTable resetKey={JSON.stringify([group, scope, family, query, sort])} rows={filtered} monitor={monitor}
            active={active} target={selection.pid ? selected?.key : undefined}
            selected={selected} onSelect={selectRow} sort={sort} onSort={setSort}
            reset={() => locate()} />
        </section>
        {compact ? (
          <Drawer title="端口详情" width={360} open={active && panel === 'detail'} onClose={() => setPanel(null)}
            styles={{ body: { padding: 0 } }}>
            {details}
          </Drawer>
        ) : details}
      </div>
      <PortDrawer panel={!active || panel === 'detail' ? null : panel} close={() => setPanel(null)}
        monitor={monitor} onLocate={locate} />
    </div>
  );
}
