import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { App as AntApp, Button, Input, Popconfirm, Segmented, Tooltip } from 'antd';
import SearchInput from '../components/SearchInput.jsx';
import {
  DeleteOutlined, EditOutlined, GlobalOutlined, InfoCircleOutlined, PauseCircleOutlined,
  PlayCircleOutlined, PlusOutlined, SearchOutlined,
} from '@ant-design/icons';
import { api } from '../lib/api.js';
import { fmtLatency, fmtAgo, fmtDay, STATE_TEXT } from '../lib/util.js';
import { PageLoadingDeferred, PageEmpty, PageError, FreshAt, BackToTop } from '../lib/ui.jsx';
import PageHead from '../components/PageHead.jsx';
import MonitorFormModal from '../components/MonitorFormModal.jsx';

const SITE_HUES = [230, 20, 160, 260, 190, 320, 45, 110];
const STATE_COLOR = { up: 'var(--green)', degraded: 'var(--orange)', down: 'var(--red)', paused: 'var(--text3)', pending: 'var(--primary)' };

export default function SitesPage({ go }) {
  const { message } = AntApp.useApp();
  const [monitors, setMonitors] = useState(null);
  const [formOpen, setFormOpen] = useState(false);
  const [editing, setEditing] = useState(null);
  const [freshAt, setFreshAt] = useState(null);
  const [loadError, setLoadError] = useState(false);
  const [filter, setFilter] = useState('all');
  const [search, setSearch] = useState('');
  const listRef = useRef(null);

  const load = useCallback(async () => {
    try {
      const d = await api('GET', '/api/overview');
      setMonitors(d.monitors);
      setFreshAt(Date.now());
      setLoadError(false);
    } catch {
      setLoadError(true);
    }
  }, []);

  useEffect(() => {
    load();
    const t = setInterval(() => { if (!document.hidden) load(); }, 5000);
    return () => clearInterval(t);
  }, [load]);

  const openDetail = (id) => { go(`#/m/${id}`); };

  const del = async (m) => {
    try {
      await api('DELETE', `/api/monitors/${m.id}`);
      message.success('已删除');
      load();
    } catch (e) { message.error(e.message); }
  };

  const togglePause = async (m) => {
    try {
      await api('POST', `/api/monitors/${m.id}/${m.active ? 'pause' : 'resume'}`);
      message.success(m.active ? '已暂停' : '已恢复');
      load();
    } catch (e) { message.error(e.message); }
  };

  const counts = useMemo(() => {
    const c = { up: 0, down: 0, degraded: 0, paused: 0 };
    (monitors ?? []).forEach((m) => {
      if (!m.active || m.state === 'paused') c.paused += 1;
      else if (m.state === 'down') c.down += 1;
      else if (m.state === 'degraded') c.degraded += 1;
      else c.up += 1;
    });
    return c;
  }, [monitors]);

  const overall = counts.down > 0
    ? { key: 'down', label: `${counts.down} 个故障`, color: 'var(--red)', bg: 'var(--red-bg)' }
    : counts.degraded > 0
      ? { key: 'degraded', label: `${counts.degraded} 个缓慢`, color: 'var(--orange)', bg: 'var(--orange-bg)' }
      : counts.up + counts.paused > 0
        ? { key: 'up', label: '全部正常', color: 'var(--green)', bg: 'var(--green-bg)' }
        : { key: 'pending', label: '暂无监控', color: 'var(--text3)', bg: 'var(--surface-3)' };

  const filtered = (monitors ?? []).filter((m) => {
    const st = (!m.active || m.state === 'paused') ? 'paused' : m.state;
    if (filter !== 'all' && st !== filter) return false;
    if (search.trim()) {
      const s = search.trim().toLowerCase();
      if (!m.name.toLowerCase().includes(s) && !m.target.toLowerCase().includes(s)) return false;
    }
    return true;
  });

  return (
    <div className="page-screen sites-screen">
      <PageHead
        className="fit-none"
        icon={<GlobalOutlined />}
        title="网站监听"
        sub="全部展示 · 区域滚动"
        acts={(
          <>
            <FreshAt time={freshAt} />
            <span className="overall-pill" style={{ color: overall.color, background: overall.bg }}>
              <span className={`dot ${overall.key}`} />
              {overall.label}
            </span>
            <Button type="primary" icon={<PlusOutlined />} onClick={() => { setEditing(null); setFormOpen(true); }}>
              添加网站
            </Button>
          </>
        )}
        tools={(
          <>
            <Segmented
              value={filter}
              onChange={setFilter}
              options={[
                { value: 'all', label: `全部 ${monitors ? monitors.length : 0}` },
                { value: 'up', label: `正常 ${counts.up}` },
                { value: 'degraded', label: `缓慢 ${counts.degraded}` },
                { value: 'down', label: `异常 ${counts.down}` },
                { value: 'paused', label: `离线 ${counts.paused}` },
              ]}
            />
            <SearchInput
              placeholder="搜索站点名称或地址"
              style={{ width: 240, maxWidth: '100%' }}
              value={search}
              onChange={(e) => setSearch(e.target.value)}
            />
            <span style={{ marginLeft: 'auto', fontSize: 12, color: 'var(--text3)' }}>
              显示 {filtered.length} / {monitors?.length ?? 0}
            </span>
          </>
        )}
      />

      <div className="sites-scroll" ref={listRef}>
        <div className="sites-grid">
          {monitors === null ? (
            loadError ? <PageError onRetry={load} /> : <PageLoadingDeferred minHeight={160} />
          ) : filtered.length === 0 ? (
            <div className="card" style={{ gridColumn: '1 / -1' }}>
              <PageEmpty
                description={
                  monitors.length === 0
                    ? '还没有监听的网站，点右上角「添加网站」开始'
                    : '没有符合筛选条件的站点'
                }
                minHeight={48}
              />
            </div>
          ) : filtered.map((m, idx) => {
            const hue = SITE_HUES[m.id % SITE_HUES.length];
            const paused = !m.active || m.state === 'paused';
            const st = paused ? 'paused' : m.state;
            /* 域名监控没有"延迟"概念，卡片上换成到期倒计时 */
            const isDomain = m.type === 'domain';
            const dom = m.domain;
            const warnDays = m.config?.warn_days ?? 30;
            const expiryText = isDomain && dom?.days != null
              ? (dom.days < 0 ? '已过期' : dom.days <= warnDays ? '临期' : null)
              : null;
            return (
              <div
                key={m.id}
                className="site-card card"
                onClick={() => openDetail(m.id)}
                role="button"
                tabIndex={0}
                onKeyDown={(e) => { if (e.key === 'Enter') openDetail(m.id); }}
              >
                <div className="site-card-top">
                  <span className="s-logo" style={{ background: `hsl(${hue} 70% 52%)` }}>
                    {(m.name || '?')[0].toUpperCase()}
                  </span>
                  <div className="site-card-info">
                    <div className="site-card-name">
                      {m.name}
                      <span className="m-type">{m.type.toUpperCase()}</span>
                    </div>
                    <div className="site-card-url" title={m.target}>{m.target}</div>
                  </div>
                  <span className="site-card-state" style={{ color: STATE_COLOR[st] }}>
                    <span className={`dot ${st}`} />
                    {expiryText || STATE_TEXT[st] || m.state}
                  </span>
                </div>

                <div className="site-card-metrics">
                  <div className="metric">
                    <span className="metric-k">{isDomain ? '到期' : '延迟'}</span>
                    <span
                      className="metric-v"
                      style={isDomain && dom?.days != null && dom.days <= 7 ? { color: 'var(--red)' } : undefined}
                    >
                      {isDomain
                        ? (dom?.days != null
                          ? (dom.days < 0 ? `过期 ${Math.abs(Math.round(dom.days))} 天` : `${Math.round(dom.days)} 天`)
                          : '—')
                        : (paused || m.state === 'down' ? '—' : fmtLatency(m.latency))}
                    </span>
                  </div>
                  <div className="metric">
                    <span className="metric-k">{isDomain ? '到期日' : '24h'}</span>
                    <span className="metric-v">
                      {isDomain
                        ? (dom?.expire_at ? fmtDay(dom.expire_at) : '—')
                        : (m.uptime?.['24h'] != null
                          ? `${(Math.round(m.uptime['24h'] * 100) / 100).toFixed(2)}%`
                          : '—')}
                    </span>
                  </div>
                  <div className="metric">
                    <span className="metric-k">检查</span>
                    <span className="metric-v">{m.last_check ? fmtAgo(m.last_check) : '未检查'}</span>
                  </div>
                </div>

                <div className="site-card-actions" onClick={(e) => e.stopPropagation()}>
                  <Tooltip title="详情">
                    <Button
                      type="text"
                      size="small"
                      icon={<InfoCircleOutlined />}
                      aria-label="详情"
                      onClick={() => openDetail(m.id)}
                    />
                  </Tooltip>
                  <Tooltip title={m.active ? '暂停' : '恢复'}>
                    <Button
                      type="text"
                      size="small"
                      icon={m.active ? <PauseCircleOutlined /> : <PlayCircleOutlined />}
                      onClick={() => togglePause(m)}
                    />
                  </Tooltip>
                  <Tooltip title="编辑">
                    <Button
                      type="text"
                      size="small"
                      icon={<EditOutlined />}
                      aria-label="编辑"
                      onClick={() => { setEditing(m); setFormOpen(true); }}
                    />
                  </Tooltip>
                  <Popconfirm title={`删除「${m.name}」？`} okText="删除" cancelText="取消"
                    okButtonProps={{ danger: true }} onConfirm={() => del(m)}>
                    <Tooltip title="删除">
                      <Button type="text" size="small" danger icon={<DeleteOutlined />}
                        aria-label="删除" />
                    </Tooltip>
                  </Popconfirm>
                </div>
              </div>
            );
          })}
        </div>
      </div>
      <BackToTop containerRef={listRef} />

      <MonitorFormModal
        open={formOpen}
        editing={editing}
        onClose={() => setFormOpen(false)}
        onSaved={() => { setFormOpen(false); load(); }}
      />
    </div>
  );
}
