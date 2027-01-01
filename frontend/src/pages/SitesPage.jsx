import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { usePageInitialLoads, usePagePending } from '../components/PagePreparation.jsx';
import { App, AutoComplete, Button, Select, Tooltip } from 'antd';
import {
  AlertOutlined, CheckCircleOutlined, CloudDownloadOutlined, DownOutlined, GlobalOutlined,
  HistoryOutlined, PauseCircleOutlined, PlayCircleOutlined, PlusOutlined,
  ReloadOutlined, SafetyCertificateOutlined, SyncOutlined, ThunderboltOutlined,
} from '@ant-design/icons';
import SearchInput from '../components/SearchInput.jsx';
import SegTabs from '../components/SegTabs.jsx';
import PageHead from '../components/PageHead.jsx';
import MonitorFormModal from '../components/MonitorFormModal.jsx';
import { api } from '../lib/api.js';
import { PageLoadingDeferred, PageEmpty, PageError, FreshAt, BackToTop } from '../lib/ui.jsx';
import { fmtDay } from '../lib/util.js';
import { describe, visibleRows } from '../features/sites/model.js';
import { HealthRows, ExpiryRows, IncidentRows } from '../features/sites/SiteRows.jsx';
import RenewalGuide from '../features/sites/RenewalGuide.jsx';
import SshImportModal from '../features/sites/SshImportModal.jsx';
import '../styles/sites.css';

const tabs = [
  { value: 'health', label: '站点概览', icon: <GlobalOutlined /> },
  { value: 'expiry', label: '证书与域名', icon: <SafetyCertificateOutlined /> },
  { value: 'incidents', label: '故障记录', icon: <HistoryOutlined /> },
];
const filters = {
  health: { all: '全部状态', up: '正常', problem: '需关注', down: '故障', degraded: '降级', retrying: '待确认', stale: '探测延迟', pending: '待检查', paused: '已暂停' },
  expiry: { all: '全部资产', due: '临期或过期', unknown: '待核实', tls: 'TLS 证书', domain: '域名' },
  incidents: { all: '全部故障', open: '未恢复', closed: '已恢复' },
};
const empty = {
  health: '还没有监控，添加站点、端口、Ping 或域名开始检查',
  expiry: '添加 HTTPS 网址或域名监控，即可跟踪到期时间',
  incidents: '暂无故障记录',
};

function Summary({ rows, choose, view, filter }) {
  const count = (state) => rows.filter((r) => r.state === state).length;
  const probCount = rows.filter((r) => r.problem).length;
  const dueCount = rows.filter((r) => r.due).length;
  const stats = [
    ['health', 'all', '全部监控', rows.length, <GlobalOutlined />, `${count('paused')} 已暂停 · ${count('pending')} 待检查`, 'tone-blue'],
    ['health', 'up', '运行正常', count('up'), <CheckCircleOutlined />, '最近一次检查正常', 'tone-green'],
    ['health', 'problem', '需关注', probCount, <AlertOutlined />,
      `${count('down')} 故障 · ${count('degraded')} 降级 · ${count('retrying') + count('stale')} 待核实`,
      probCount > 0 ? 'tone-red' : 'tone-muted'],
    ['expiry', 'due', '临期或过期', dueCount, <SafetyCertificateOutlined />,
      `${rows.filter((r) => r.tls && r.due).length} 张证书 · ${rows.filter((r) => r.domain && r.due).length} 个域名`,
      dueCount > 0 ? 'tone-orange' : 'tone-muted'],
  ];
  return (
    <div className="sm-summary">
      {stats.map(([tab, key, label, value, icon, hint, tone], idx) => (
        <button
          type="button"
          key={key}
          className={`sm-stat-card ${tone}`}
          style={{ '--card-i': idx }}
          aria-pressed={tab === view && key === filter}
          onClick={() => choose(tab, key)}
        >
          <span>{icon}{label}</span><strong>{value}</strong><small>{hint}</small>
        </button>
      ))}
    </div>
  );
}

function ExpiryTimeline({ rows, open }) {
  const items = rows.filter((r) => r.info?.expire_at && Number.isFinite(r.info?.days));
  if (!items.length) return null;
  const maxDays = 120;
  return (
    <div className="sm-timeline" aria-label="未来 120 天到期分布">
      <div className="sm-timeline-head">
        <strong>到期时间轴（未来 120 天）</strong>
        <span>0d · 30d 提醒线 · 120d+</span>
      </div>
      <div className="sm-timeline-track">
        <i className="sm-tl-line" style={{ left: `${(30 / maxDays) * 100}%` }} title="30 天提醒线" />
        {items.map((r) => {
          const days = Math.max(0, Math.min(maxDays, r.info.days));
          const left = `${(days / maxDays) * 100}%`;
          const tone = r.info.days <= 7 ? 'is-err' : r.info.days <= r.warn ? 'is-warn' : 'is-ok';
          return (
            <Tooltip key={r.m.id} title={`${r.m.name} · ${fmtDay(r.info.expire_at)}（剩余 ${Math.max(0, Math.floor(r.info.days))} 天）`}>
              <button type="button" className={`sm-tl-dot ${tone}`} style={{ left }} onClick={() => open(r.m.id)} aria-label={r.m.name} />
            </Tooltip>
          );
        })}
      </div>
    </div>
  );
}

export default function SitesPage({ go }) {
  const { message, modal } = App.useApp();
  const [data, setData] = useState(null);
  const [editing, setEditing] = useState(undefined);
  const [guideId, setGuideId] = useState(null);
  const [importOpen, setImportOpen] = useState(false);
  const [loadError, setLoadError] = useState(false);
  usePagePending(!data && !loadError);
  const [view, setView] = useState('health');
  const [filter, setFilter] = useState('all');
  const [groupFilter, setGroupFilter] = useState('all');
  const [projectFilter, setProjectFilter] = useState('all');
  const [projectMeta, setProjectMeta] = useState({ projects: [], map: {} });
  const [range, setRange] = useState('24h');
  const [search, setSearch] = useState('');
  const [selected, setSelected] = useState([]);
  const [bulkBusy, setBulkBusy] = useState('');
  const listRef = useRef(null);
  const sequence = useRef(0);
  const loading = useRef(false);
  const recheck = useRef(null);

  const load = useCallback(async () => {
    const request = ++sequence.current;
    loading.current = true;
    try {
      const result = await api('GET', '/api/overview');
      if (request !== sequence.current) return;
      setData({ ...result, time: Date.now() });
      setLoadError(false);
    } catch {
      if (request === sequence.current) setLoadError(true);
    } finally {
      if (request === sequence.current) loading.current = false;
    }
  }, []);

  const loadProjectLinks = useCallback(() => {
    return api('GET', '/api/projects/links-map?kind=monitor')
      .then((d) => setProjectMeta({ projects: d.projects || [], map: d.map || {} }))
      .catch(() => {});
  }, []);
  usePageInitialLoads(loadProjectLinks);

  useEffect(() => {
    load();
    const timer = setInterval(() => { if (!document.hidden && !loading.current) load(); }, 5000);
    return () => { clearInterval(timer); clearTimeout(recheck.current); sequence.current++; };
  }, [load]);

  const choose = (tab, value = 'all') => {
    setView(tab);
    setFilter(value);
    setSearch('');
    setSelected([]);
    if (listRef.current) listRef.current.scrollTop = 0;
  };
  const open = (id) => go(`#/m/${id}`);
  const act = async (action, m) => {
    if (action === 'edit') return setEditing(m);
    if (action === 'guide') return setGuideId(m.id);
    const path = '/api/monitors/' + m.id;
    if (action === 'clone') {
      try {
        await api('POST', `${path}/clone`, {});
        message.success('已克隆监控，点击编辑即可改路径');
        load();
      } catch (e) { message.error(e.message); }
      return;
    }
    if (action === 'mute' || action === 'unmute') {
      try {
        await api('POST', `${path}/mute`, { minutes: action === 'mute' ? 60 : 0 });
        message.success(action === 'mute' ? '已静默告警 1 小时（仍正常探测记录）' : '已恢复告警通知');
        load();
      } catch (e) { message.error(e.message); }
      return;
    }
    if (action === 'delete') {
      modal.confirm({
        title: `删除「${m.name}」？`, content: '对应的探测历史与故障记录也会被删除。',
        okText: '删除', cancelText: '取消', okButtonProps: { danger: true },
        async onOk() {
          try {
            await api('DELETE', path);
            message.success('已删除监控');
            setSelected((prev) => prev.filter((id) => id !== m.id));
            load();
          } catch (e) { message.error(e.message); }
        },
      });
      return;
    }
    try {
      const result = await api('POST', path + '/' + action);
      if (action === 'check') {
        message.info(result.started ? '已发起检查，结果将自动刷新' : '检查已在进行或正在加载监控');
        clearTimeout(recheck.current);
        recheck.current = setTimeout(load, 1200);
      } else {
        message.success(action === 'pause' ? '已暂停监控' : '已恢复监控');
        load();
      }
    } catch (e) { message.error(e.message); }
  };

  const runBatch = async (action, extra = {}) => {
    if (!selected.length) return;
    setBulkBusy(action);
    try {
      const res = await api('POST', '/api/monitors/batch', { ids: selected, action, ...extra });
      message.success(`已批量处理 ${res.count || selected.length} 项`);
      setSelected([]);
      load();
    } catch (e) {
      message.error(e.message || '批量操作失败');
    } finally {
      setBulkBusy('');
    }
  };

  const promptSetGroup = () => {
    let draft = '';
    const opts = groups.map((g) => ({ value: g, label: g }));
    modal.confirm({
      title: `为所选 ${selected.length} 项设置分组`,
      content: (
        <AutoComplete
          autoFocus
          allowClear
          style={{ width: '100%' }}
          placeholder="选择已有或输入分组名（留空清除）"
          suffixIcon={<DownOutlined style={{ fontSize: 11, color: 'var(--text3)' }} />}
          options={opts}
          filterOption={(input, option) => {
            const q = String(input || '').trim().toLowerCase();
            if (!q || opts.some((o) => o.value.toLowerCase() === q)) return true;
            return String(option?.value || '').toLowerCase().includes(q);
          }}
          onChange={(v) => { draft = v || ''; }}
        />
      ),
      okText: '保存分组',
      cancelText: '取消',
      onOk: () => runBatch('set_group', { group: draft.trim() }),
    });
  };

  const checkAll = async () => {
    setBulkBusy('check_all');
    try {
      const res = await api('POST', '/api/monitors/check-all', {});
      message.success(`已发起 ${res.started || 0} 个站点的检查`);
      clearTimeout(recheck.current);
      recheck.current = setTimeout(load, 1200);
    } catch (e) { message.error(e.message); }
    finally { setBulkBusy(''); }
  };

  const syncAllCerts = async () => {
    setBulkBusy('sync_all');
    try {
      const res = await api('POST', '/api/monitors/ssl-sync-all', {});
      if (res.errors?.length) message.warning(`同步 ${res.synced || 0} 项，部分失败：${res.errors[0]}`);
      else message.success(res.message || `已同步 ${res.synced || 0} 个站点的源站证书`);
      load();
    } catch (e) { message.error(e.message); }
    finally { setBulkBusy(''); }
  };

  const rows = useMemo(() => (data?.monitors || []).map(describe), [data]);
  const groups = useMemo(() => {
    const s = new Set();
    rows.forEach((r) => { if (r.m.config?.group) s.add(r.m.config.group); });
    return [...s].sort();
  }, [rows]);

  // 统计共用同一张证书/域名的站点数，便于「证书与域名」页签直观提醒
  const certShareCount = useMemo(() => {
    const map = {};
    rows.forEach((r) => {
      const key = r.info?.host || (r.domain ? r.m.target : '');
      if (key) map[key] = (map[key] || 0) + 1;
    });
    return map;
  }, [rows]);

  const groupFiltered = useMemo(() => rows.filter((r) => {
    if (groupFilter !== 'all' && (r.m.config?.group || '') !== groupFilter) return false;
    if (projectFilter !== 'all') {
      const pids = projectMeta.map[String(r.m.id)] || [];
      if (!pids.includes(Number(projectFilter))) return false;
    }
    return true;
  }), [rows, groupFilter, projectFilter, projectMeta.map]);
  const incidents = (data?.incidents || []).filter((i) => (
    (filter === 'all' || (i.end_time ? 'closed' : 'open') === filter)
    && [i.monitor_name, i.message].some((text) => text?.toLowerCase().includes(search.trim().toLowerCase()))
  ));
  const visible = visibleRows(groupFiltered, view, filter, search);
  const count = view === 'incidents' ? incidents.length : visible.length;
  const toggleSelect = (id, checked) => {
    setSelected((prev) => (checked ? [...new Set([...prev, id])] : prev.filter((x) => x !== id)));
  };
  const toggleAll = (checked) => {
    setSelected(checked ? visible.map((r) => r.m.id) : []);
  };
  const projectById = useMemo(
    () => new Map(projectMeta.projects.map((p) => [p.id, p])),
    [projectMeta.projects],
  );
  const projectsOf = useCallback(
    (mid) => (projectMeta.map[String(mid)] || []).map((pid) => projectById.get(pid)).filter(Boolean),
    [projectMeta.map, projectById],
  );
  const rowProps = {
    rows: visible, open, act, selected,
    onToggleSelect: toggleSelect, onToggleAll: toggleAll,
    certShareCount, projectsOf, go,
  };
  const guide = rows.find((row) => row.m.id === guideId)?.m;

  return (
    <div className="page-screen sites-screen">
      <PageHead className="fit-none" icon={<GlobalOutlined />} title="站点监控"
        acts={<>
          {loadError ? <span className="sm-due" role="alert">刷新失败，数据可能过时</span> : <FreshAt time={data?.time} />}
          <Button icon={<ReloadOutlined />} aria-label="刷新" onClick={load} />
          <Button icon={<ThunderboltOutlined />} loading={bulkBusy === 'check_all'} onClick={checkAll}>全部检查</Button>
          <Button icon={<SyncOutlined />} loading={bulkBusy === 'sync_all'} onClick={syncAllCerts}>同步证书</Button>
          <Button icon={<CloudDownloadOutlined />} onClick={() => setImportOpen(true)}>SSH 导入</Button>
          <Button icon={<SafetyCertificateOutlined />} onClick={() => setGuideId('general')}>自动续签</Button>
          <Button type="primary" icon={<PlusOutlined />} onClick={() => setEditing(null)}>添加监控</Button>
        </>} />
      <div className="sites-scroll" ref={listRef}>
        {!data ? (loadError ? <PageError onRetry={load} /> : <PageLoadingDeferred minHeight={160} />) : <>
          <Summary rows={rows} choose={choose} view={view} filter={filter} />
          <section className="sm-panel">
            <div className="sm-toolbar">
              <SegTabs items={tabs} value={view} onChange={choose} ariaLabel="监控视图" />
              <div className="sm-tools">
                {projectMeta.projects.length > 0 && view !== 'incidents' && (
                  <Select
                    aria-label="项目筛选"
                    value={projectFilter}
                    onChange={setProjectFilter}
                    options={[
                      { value: 'all', label: '全部项目' },
                      ...projectMeta.projects.map((p) => ({ value: String(p.id), label: p.name })),
                    ]}
                  />
                )}
                {groups.length > 0 && view !== 'incidents' && (
                  <Select
                    aria-label="分组筛选"
                    value={groupFilter}
                    onChange={setGroupFilter}
                    options={[{ value: 'all', label: '全部分组' }, ...groups.map((g) => ({ value: g, label: g }))]}
                  />
                )}
                {view === 'health' && <Select aria-label="可用率周期" value={range} onChange={setRange}
                  options={[{ value: '24h', label: '24 小时' }, { value: '7d', label: '7 天' }, { value: '30d', label: '30 天' }]} />}
                <Select aria-label="状态筛选" value={filter} onChange={setFilter}
                  options={Object.entries(filters[view]).map(([value, label]) => ({ value, label }))} />
                <SearchInput placeholder={view === 'incidents' ? '搜索站点或故障原因' : '搜索名称或地址'}
                  value={search} onChange={(e) => setSearch(e.target.value)} />
              </div>
            </div>
            {selected.length > 0 && view !== 'incidents' && (
              <div className="sm-bulkbar">
                <span>已选 <b>{selected.length}</b> 项</span>
                <Button size="small" loading={bulkBusy === 'check'} icon={<ThunderboltOutlined />} onClick={() => runBatch('check')}>检查</Button>
                <Button size="small" loading={bulkBusy === 'pause'} icon={<PauseCircleOutlined />} onClick={() => runBatch('pause')}>暂停</Button>
                <Button size="small" loading={bulkBusy === 'resume'} icon={<PlayCircleOutlined />} onClick={() => runBatch('resume')}>恢复</Button>
                <Button size="small" loading={bulkBusy === 'mute'} onClick={() => runBatch('mute', { minutes: 60 })}>静默 1h</Button>
                <Button size="small" loading={bulkBusy === 'unmute'} onClick={() => runBatch('unmute')}>取消静默</Button>
                <Button size="small" onClick={promptSetGroup}>设分组</Button>
                <Button size="small" type="text" onClick={() => setSelected([])}>清空选择</Button>
              </div>
            )}
            {!count ? <PageEmpty minHeight={170} description={search || filter !== 'all' || groupFilter !== 'all' ? '没有符合筛选条件的记录' : empty[view]} /> :
              <div className="sm-table">
                {view === 'health' && <HealthRows {...rowProps} range={range} />}
                {view === 'expiry' && <ExpiryRows {...rowProps} />}
                {view === 'incidents' && <IncidentRows incidents={incidents} open={open} />}
              </div>}
            <div className="sm-foot"><span>显示 {count} 项</span>
              {view === 'health' && '异常优先 · 每格代表一次探测，灰色为暂无数据'}
              {view === 'expiry' && '按到期日排序 · 自动标注共用证书与未来 120 天到期分布'}
              {view === 'incidents' && '最近 15 条故障 · 点击站点查看该站时间线'}
            </div>
          </section>
          {view === 'expiry' && <ExpiryTimeline rows={visible} open={open} />}
        </>}
      </div>
      <BackToTop containerRef={listRef} />
      <MonitorFormModal open={editing !== undefined} editing={editing} groups={groups} onClose={() => setEditing(undefined)}
        onSaved={() => { setEditing(undefined); load(); loadProjectLinks(); }} />
      <SshImportModal open={importOpen} groups={groups} onClose={() => setImportOpen(false)} onImported={load} />
      {guideId !== null && <RenewalGuide monitor={guide} onClose={() => setGuideId(null)} onCheck={(m) => act('check', m)} go={go} />}
    </div>
  );
}
