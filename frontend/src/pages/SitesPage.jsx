import React, { useCallback, useEffect, useState } from 'react';
import { App as AntApp, Button, Empty, Popconfirm, Tooltip } from 'antd';
import {
  GlobalOutlined, PauseCircleOutlined, PlayCircleOutlined, PlusOutlined,
} from '@ant-design/icons';
import { api } from '../api.js';
import { fmtLatency, fmtAgo, STATE_TEXT } from '../util.js';
import MonitorDrawer from '../MonitorDrawer.jsx';
import MonitorFormModal from '../MonitorFormModal.jsx';

const SITE_HUES = [230, 20, 160, 260, 190, 320, 45, 110];
const STATE_COLOR = { up: 'var(--green)', degraded: 'var(--orange)', down: 'var(--red)', paused: 'var(--text3)', pending: 'var(--primary)' };

/* 网站监听：状态瓷片 + 站点行列表 + 详情抽屉/编辑 */
export default function SitesPage({ monitorId, go }) {
  const { message } = AntApp.useApp();
  const [monitors, setMonitors] = useState(null);
  const [detailId, setDetailId] = useState(monitorId ?? null);
  const [formOpen, setFormOpen] = useState(false);
  const [editing, setEditing] = useState(null);

  const load = useCallback(async () => {
    try {
      const d = await api('GET', '/api/overview');
      setMonitors(d.monitors);
    } catch (e) { message.error(e.message); }
  }, [message]);

  useEffect(() => {
    load();
    const t = setInterval(() => { if (!document.hidden) load(); }, 5000);
    return () => clearInterval(t);
  }, [load]);

  useEffect(() => {
    if (monitorId) setDetailId(monitorId);
  }, [monitorId]);

  const closeDetail = () => {
    setDetailId(null);
    if (location.hash.startsWith('#/m/')) location.hash = '#/sites';
  };

  const del = async (m) => {
    try {
      await api('DELETE', `/api/monitors/${m.id}`);
      message.success('已删除');
      if (detailId === m.id) closeDetail();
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

  const counts = { up: 0, down: 0, paused: 0 };
  (monitors ?? []).forEach((m) => {
    if (!m.active || m.state === 'paused') counts.paused += 1;
    else if (m.state === 'down') counts.down += 1;
    else counts.up += 1;
  });

  return (
    <div className="page-screen">
      <div className="fit-none" style={{ display: 'flex', alignItems: 'center', gap: 12, margin: '10px 0 14px' }}>
        <span className="page-title" style={{ margin: 0 }}>网站监听<span className="sub">监控网站状态与异常</span></span>
        <span style={{ flex: 1 }} />
        <Button type="primary" icon={<PlusOutlined />} onClick={() => { setEditing(null); setFormOpen(true); }}>添加网站</Button>
      </div>

      <div className="stat-row fit-none">
        <div className="card stat-cell">
          <span className="sc-ico ico-green"><GlobalOutlined /></span>
          <div><b>{counts.up}</b><span>正常</span></div>
        </div>
        <div className="card stat-cell">
          <span className="sc-ico ico-red"><GlobalOutlined /></span>
          <div><b>{counts.down}</b><span>异常</span></div>
        </div>
        <div className="card stat-cell">
          <span className="sc-ico" style={{ background: '#f2f4f7', color: 'var(--text3)' }}><GlobalOutlined /></span>
          <div><b>{counts.paused}</b><span>离线</span></div>
        </div>
      </div>

      <div className="card site-big-list">
        {monitors === null ? (
          <div style={{ padding: 60, textAlign: 'center', color: '#8fa0b8' }}>加载中…</div>
        ) : monitors.length === 0 ? (
          <Empty style={{ padding: '70px 0' }} description="还没有监听的网站，点右上角「添加网站」开始" />
        ) : monitors.map((m) => {
          const hue = SITE_HUES[m.id % SITE_HUES.length];
          return (
            <div key={m.id} className="site-big-row" onClick={() => setDetailId(m.id)}>
              <span className="s-logo" style={{ background: `hsl(${hue} 70% 52%)` }}>
                {(m.name || '?')[0].toUpperCase()}
              </span>
              <div className="s-info">
                <div className="s-name">
                  {m.name}
                  <span className="m-type">{m.type.toUpperCase()}</span>
                </div>
                <div className="s-url" title={m.target}>{m.target}</div>
              </div>
              <span className="s-state" style={{ color: STATE_COLOR[m.state] }}>
                <span className={`dot ${m.state}`} />
                {STATE_TEXT[m.state] || m.state}
              </span>
              <span className="s-lat">
                {m.state === 'down' ? '—' : fmtLatency(m.latency)}
              </span>
              <span className="s-check">{m.last_check ? fmtAgo(m.last_check) : '未检查'}</span>
              <span className="row-actions" onClick={(e) => e.stopPropagation()}>
                <Button type="text" size="small" onClick={() => setDetailId(m.id)}>详情</Button>
                <Tooltip title={m.active ? '暂停' : '恢复'}>
                  <Button type="text" size="small"
                    icon={m.active ? <PauseCircleOutlined /> : <PlayCircleOutlined />}
                    onClick={() => togglePause(m)} />
                </Tooltip>
                <Button type="text" size="small" onClick={() => { setEditing(m); setFormOpen(true); }}>编辑</Button>
                <Popconfirm title={`删除「${m.name}」？`} onConfirm={() => del(m)}>
                  <Button type="text" size="small" danger>删除</Button>
                </Popconfirm>
              </span>
            </div>
          );
        })}
      </div>

      <MonitorDrawer
        monitorId={detailId}
        monitor={(monitors ?? []).find((m) => m.id === detailId) ?? null}
        onClose={closeDetail}
        onEdit={(m) => { setEditing(m); setFormOpen(true); }}
        onDelete={del}
        onPause={togglePause}
      />

      <MonitorFormModal
        open={formOpen}
        editing={editing}
        onClose={() => setFormOpen(false)}
        onSaved={() => { setFormOpen(false); load(); }}
      />
    </div>
  );
}
