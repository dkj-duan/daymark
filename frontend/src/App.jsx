import React, { useEffect, useState, useCallback } from 'react';
import { App as AntApp, Button, Tag, Tooltip, Typography, Space, Empty } from 'antd';
import { PlusOutlined } from '@ant-design/icons';
import { api, setUnauthorizedHandler } from './api.js';
import Dashboard from './Dashboard.jsx';
import MonitorDrawer from './MonitorDrawer.jsx';
import MonitorFormModal from './MonitorFormModal.jsx';
import SettingsModal from './SettingsModal.jsx';
import Login from './Login.jsx';

function Logo() {
  return (
    <svg className="brand-logo" viewBox="0 0 32 32">
      <defs>
        <linearGradient id="lg-brand" x1="0" y1="0" x2="1" y2="1">
          <stop offset="0" stopColor="#38bdf8" />
          <stop offset="1" stopColor="#818cf8" />
        </linearGradient>
      </defs>
      <rect width="32" height="32" rx="9" fill="url(#lg-brand)" />
      <polyline
        points="4,17 10,17 13,9 17,24 20,17 28,17"
        fill="none" stroke="#071022" strokeWidth="2.8"
        strokeLinecap="round" strokeLinejoin="round"
      />
    </svg>
  );
}

function parseHash() {
  const m = location.hash.match(/^#\/m\/(\d+)/);
  return m ? Number(m[1]) : null;
}

export default function App() {
  const { message } = AntApp.useApp();
  const [authed, setAuthed] = useState(false);
  const [needLogin, setNeedLogin] = useState(false);
  const [overview, setOverview] = useState(null);
  const [detailId, setDetailId] = useState(parseHash());
  const [formOpen, setFormOpen] = useState(false);
  const [editing, setEditing] = useState(null);
  const [settingsOpen, setSettingsOpen] = useState(false);

  setUnauthorizedHandler(() => setNeedLogin(true));

  const refresh = useCallback(async () => {
    try {
      const d = await api('GET', '/api/overview');
      setOverview(d);
    } catch { /* 静默，下轮轮询再试 */ }
  }, []);

  /* 启动：探测是否需要登录 */
  useEffect(() => {
    (async () => {
      try {
        const s = await api('GET', '/api/session');
        if (s.auth_required && !s.authed) setNeedLogin(true);
        else setAuthed(true);
      } catch { /* 服务器未就绪 */ }
    })();
  }, []);

  /* 轮询仪表盘 */
  useEffect(() => {
    if (!authed) return;
    refresh();
    const t = setInterval(() => { if (!document.hidden) refresh(); }, 5000);
    return () => clearInterval(t);
  }, [authed, refresh]);

  /* hash 路由：#/m/<id> 打开详情抽屉 */
  useEffect(() => {
    const onHash = () => setDetailId(parseHash());
    window.addEventListener('hashchange', onHash);
    return () => window.removeEventListener('hashchange', onHash);
  }, []);

  const openDetail = useCallback((id) => { location.hash = `#/m/${id}`; }, []);
  const closeDetail = useCallback(() => { location.hash = '#/'; }, []);
  const openCreate = useCallback(() => { setEditing(null); setFormOpen(true); }, []);
  const openEdit = useCallback((m) => { setEditing(m); setFormOpen(true); }, []);

  const seedSamples = useCallback(async () => {
    try {
      await api('POST', '/api/seed', {});
      message.success('已添加示例监控');
      refresh();
    } catch (e) { message.error(e.message); }
  }, [message, refresh]);

  const deleteMonitor = useCallback(async (m) => {
    try {
      await api('DELETE', `/api/monitors/${m.id}`);
      message.success('已删除');
      if (detailId === m.id) closeDetail();
      refresh();
    } catch (e) { message.error(e.message); }
  }, [message, refresh, detailId, closeDetail]);

  const togglePause = useCallback(async (m) => {
    try {
      await api('POST', `/api/monitors/${m.id}/${m.active ? 'pause' : 'resume'}`);
      message.success(m.active ? '已暂停' : '已恢复');
      refresh();
    } catch (e) { message.error(e.message); }
  }, [message, refresh]);

  if (needLogin) {
    return <Login onOk={() => { setNeedLogin(false); setAuthed(true); }} />;
  }

  const monitors = overview?.monitors ?? [];
  const detailMonitor = monitors.find((m) => m.id === detailId) ?? null;

  return (
    <div style={{ minHeight: '100vh' }}>
      {/* 顶栏 */}
      <div
        className="topbar"
        style={{
          position: 'sticky', top: 0, zIndex: 50, display: 'flex', alignItems: 'center', gap: 14,
          padding: '12px 24px', background: 'rgba(255, 255, 255, .88)', backdropFilter: 'blur(12px)',
          borderBottom: '1px solid #e7ebf1',
        }}
      >
        <Space size={10}>
          <Logo />
          <span className="brand-name">Vigil</span>
          <Typography.Text type="secondary" style={{ fontSize: 12 }}>哨兵监控</Typography.Text>
        </Space>
        <OverallTag overview={overview} />
        <div style={{ flex: 1 }} />
        <Space>
          <Button type="primary" icon={<PlusOutlined />} onClick={openCreate}>添加监控</Button>
          <Button onClick={() => window.open('/status', '_blank')}>状态页</Button>
          <Button onClick={() => setSettingsOpen(true)}>设置</Button>
        </Space>
      </div>

      {/* 内容 */}
      <div style={{ maxWidth: 1320, margin: '0 auto', padding: '20px 24px 48px' }}>
        {!overview ? (
          <div style={{ padding: 120, textAlign: 'center', color: '#8fa0b8' }}>加载中…</div>
        ) : monitors.length === 0 ? (
          <Empty
            style={{ padding: '110px 0' }}
            description={
              <>
                <Typography.Title level={4} style={{ color: '#e2e8f0' }}>还没有监控目标</Typography.Title>
                <Typography.Text type="secondary">
                  支持 HTTP 接口、TCP 端口、Ping；挂了弹 Windows 通知、发 Webhook
                </Typography.Text>
              </>
            }
          >
            <Space>
              <Button type="primary" icon={<PlusOutlined />} onClick={openCreate}>添加监控</Button>
              <Button onClick={seedSamples}>帮我加几个示例</Button>
            </Space>
          </Empty>
        ) : (
          <Dashboard overview={overview} onOpenDetail={openDetail} onEdit={openEdit}
            onDelete={deleteMonitor} onPause={togglePause} onCheck={refresh} />
        )}
      </div>

      {/* 详情抽屉 */}
      <MonitorDrawer
        monitorId={detailId}
        monitor={detailMonitor}
        onClose={closeDetail}
        onEdit={openEdit}
        onDelete={deleteMonitor}
        onPause={togglePause}
      />

      {/* 添加 / 编辑监控 */}
      <MonitorFormModal
        open={formOpen}
        editing={editing}
        onClose={() => setFormOpen(false)}
        onSaved={() => { setFormOpen(false); refresh(); }}
      />

      {/* 设置 */}
      <SettingsModal open={settingsOpen} onClose={() => setSettingsOpen(false)} />
    </div>
  );
}

function OverallTag({ overview }) {
  if (!overview || !overview.monitors.length) return null;
  const { overall, down_count: down, degraded_count: deg, active_count: active } = overview;
  if (overall === 'down') {
    return <Tooltip title={`${down} 个监控故障`}><Tag color="error" style={{ marginInlineStart: 4 }}>● {down} 个故障</Tag></Tooltip>;
  }
  if (overall === 'degraded') {
    return <Tag color="warning" style={{ marginInlineStart: 4 }}>● {deg} 个缓慢</Tag>;
  }
  return <Tag color="success" style={{ marginInlineStart: 4 }}>● 全部正常 · {active} 个监控</Tag>;
}
