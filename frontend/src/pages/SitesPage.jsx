import React, { useCallback, useEffect, useState } from 'react';
import { App as AntApp, Button, Popconfirm, Table, Tag, Tooltip } from 'antd';
import { GlobalOutlined, PlusOutlined } from '@ant-design/icons';
import { api } from '../api.js';
import { fmtLatency, fmtAgo, STATE_TEXT } from '../util.js';
import MonitorDrawer from '../MonitorDrawer.jsx';
import MonitorFormModal from '../MonitorFormModal.jsx';

const SITE_HUES = [230, 20, 160, 260, 190, 320, 45, 110];
const STATE_COLOR = { up: 'var(--green)', degraded: 'var(--orange)', down: 'var(--red)', paused: 'var(--text3)', pending: 'var(--primary)' };

/* 网站监听：状态瓷片 + 站点表格 + 详情抽屉/编辑 */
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

  /* hash #/m/<id> 打开详情抽屉 */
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
    <div>
      <div style={{ display: 'flex', alignItems: 'center', gap: 12, margin: '10px 0 16px' }}>
        <span className="page-title" style={{ margin: 0 }}>网站监听<span className="sub">监控网站状态与异常</span></span>
        <span style={{ flex: 1 }} />
        <Button type="primary" icon={<PlusOutlined />} onClick={() => { setEditing(null); setFormOpen(true); }}>添加网站</Button>
      </div>

      <div className="stat-row">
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

      <div className="card">
        <Table
          rowKey="id" size="middle"
          loading={monitors === null}
          dataSource={monitors ?? []}
          pagination={monitors?.length > 10 ? { pageSize: 10 } : false}
          onRow={(m) => ({ onClick: () => setDetailId(m.id), style: { cursor: 'pointer' } })}
          columns={[
            {
              title: '网站名称', dataIndex: 'name',
              render: (name, m) => (
                <span style={{ display: 'inline-flex', alignItems: 'center', gap: 10 }}>
                  <span className="s-logo" style={{
                    width: 30, height: 30, borderRadius: 8, display: 'grid', placeItems: 'center',
                    color: '#fff', fontWeight: 700, fontSize: 12,
                    background: `hsl(${SITE_HUES[m.id % SITE_HUES.length]} 70% 52%)`,
                  }}>{(name || '?')[0].toUpperCase()}</span>
                  <b style={{ fontWeight: 600 }}>{name}</b>
                  {!m.active && <Tag>已暂停</Tag>}
                </span>
              ),
            },
            {
              title: '地址', dataIndex: 'target', ellipsis: true,
              render: (t) => <span style={{ color: 'var(--text3)', fontSize: 12.5 }}>{t}</span>,
            },
            {
              title: '状态', dataIndex: 'state', width: 110,
              render: (s) => <span className="state-cell" style={{ color: STATE_COLOR[s] }}>
                <span className={`dot ${s}`} />{STATE_TEXT[s] || s}
              </span>,
            },
            {
              title: '响应时间', dataIndex: 'latency', width: 100, align: 'right',
              render: (l, m) => <span style={{ fontVariantNumeric: 'tabular-nums', color: 'var(--text2)' }}>
                {m.state === 'down' ? '-' : fmtLatency(l)}
              </span>,
            },
            {
              title: '最近检查', dataIndex: 'last_check', width: 110, align: 'right',
              render: (ms) => <span style={{ color: 'var(--text3)', fontSize: 12 }}>{ms ? fmtAgo(ms) : '未检查'}</span>,
            },
            {
              title: '操作', width: 170,
              render: (_, m) => (
                <span onClick={(e) => e.stopPropagation()}>
                  <Button type="link" size="small" onClick={() => setDetailId(m.id)}>详情</Button>
                  <Button type="link" size="small" onClick={() => { setEditing(m); setFormOpen(true); }}>编辑</Button>
                  <Button type="link" size="small" onClick={() => togglePause(m)}>{m.active ? '暂停' : '恢复'}</Button>
                  <Popconfirm title={`删除「${m.name}」？`} onConfirm={() => del(m)}>
                    <Button type="link" size="small" danger>删除</Button>
                  </Popconfirm>
                </span>
              ),
            },
          ]}
        />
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
