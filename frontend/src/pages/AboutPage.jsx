import React, { useEffect, useRef, useState } from 'react';
import { App as AntApp, Button, Progress, Space, Typography } from 'antd';
import { CheckCircleOutlined, ReloadOutlined, SyncOutlined } from '@ant-design/icons';
import { api } from '../api.js';

function BrandMark({ size = 56 }) {
  return (
    <span className="brand-mark" style={{ width: size, height: size }}>
      <svg viewBox="0 0 24 24">
        <path d="M12 20h9M16.5 3.5a2.1 2.1 0 0 1 3 3L7 19l-4 1 1-4Z" />
      </svg>
    </span>
  );
}

/* 关于：版本信息 + 检查更新 + 一键升级（下载 → 静默安装 → 自动重启） */
export default function AboutPage({ version }) {
  const { message } = AntApp.useApp();
  const [phase, setPhase] = useState('idle'); // idle/checking/latest/available/downloading/ready/installing
  const [info, setInfo] = useState(null);
  const [progress, setProgress] = useState(0);
  const pollRef = useRef(null);

  useEffect(() => () => clearInterval(pollRef.current), []);

  const check = async () => {
    setPhase('checking');
    try {
      const r = await api('GET', '/api/update/check');
      setInfo(r);
      setPhase(r.has_update ? 'available' : 'latest');
    } catch (e) {
      setInfo({ error: e.message });
      setPhase('error');
    }
  };

  const download = async () => {
    setPhase('downloading');
    setProgress(0);
    try {
      await api('POST', '/api/update/download',
        { url: info.url, sha256: info.sha256 || undefined });
      pollRef.current = setInterval(async () => {
        try {
          const p = await api('GET', '/api/update/progress');
          setProgress(p.percent || 0);
          if (p.status === 'done') {
            clearInterval(pollRef.current);
            setPhase('ready');
          }
          if (p.status === 'error') {
            clearInterval(pollRef.current);
            setPhase('error');
            setInfo((i) => ({ ...i, error: p.error }));
          }
        } catch { /* 下轮再试 */ }
      }, 800);
    } catch (e) {
      setPhase('error');
      setInfo((i) => ({ ...i, error: e.message }));
    }
  };

  const install = async () => {
    setPhase('installing');
    try {
      await api('POST', '/api/update/install', {});
      message.success('升级包已启动，应用即将退出并自动完成升级…');
    } catch (e) {
      setPhase('ready');
      message.error(e.message);
    }
  };

  return (
    <div style={{ maxWidth: 620, margin: '0 auto' }}>
      <div className="card">
        <div className="about-hero">
          <BrandMark />
          <Typography.Title level={3} style={{ margin: 0 }}>日报助手</Typography.Title>
          <Typography.Text type="secondary">记录每一天的成长</Typography.Text>
        </div>
        <div className="kv-row">
          <span className="k">当前版本</span>
          <span>v{info?.current || version || '…'}</span>
        </div>
        <div className="kv-row">
          <span className="k">检查更新</span>
          <Space size={10}>
            {phase === 'checking' && <SyncOutlined spin style={{ color: 'var(--primary)' }} />}
            {phase !== 'checking' && (
              <Button icon={<ReloadOutlined />} onClick={check}>检查更新</Button>
            )}
            {phase === 'latest' && (
              <span className="e-tag" style={{ padding: '2px 10px', background: 'var(--green-bg)', borderRadius: 99 }}>
                <CheckCircleOutlined /> 已是最新版本
              </span>
            )}
            {phase === 'error' && (
              <Typography.Text type="danger" style={{ fontSize: 12 }}>{info?.error}</Typography.Text>
            )}
          </Space>
        </div>
        {phase === 'available' && (
          <div className="kv-row" style={{ display: 'block' }}>
            <div style={{ marginBottom: 8 }}>
              发现新版本 <b style={{ color: 'var(--primary)' }}>v{info.latest}</b>
            </div>
            {info.notes && (
              <div style={{ fontSize: 12.5, color: 'var(--text2)', marginBottom: 10, whiteSpace: 'pre-wrap' }}>
                {info.notes}
              </div>
            )}
            <Button type="primary" icon={<SyncOutlined />} onClick={download}>一键更新</Button>
          </div>
        )}
        {phase === 'downloading' && (
          <div className="kv-row" style={{ display: 'block' }}>
            <div style={{ marginBottom: 6, fontSize: 12.5 }}>正在下载升级包… {progress}%</div>
            <Progress percent={progress} size="small" />
          </div>
        )}
        {phase === 'ready' && (
          <div className="kv-row" style={{ display: 'block' }}>
            <Button type="primary" icon={<SyncOutlined />} onClick={install}>
              立即安装并重启
            </Button>
            <div style={{ fontSize: 12, color: 'var(--text3)', marginTop: 8 }}>
              点击后应用将自动退出，完成升级并重新启动，数据不受影响。
            </div>
          </div>
        )}
        {phase === 'installing' && (
          <div className="kv-row" style={{ display: 'block' }}>
            <SyncOutlined spin style={{ color: 'var(--primary)', marginRight: 8 }} />
            正在升级，应用将自动重启…
          </div>
        )}
        <div className="kv-row"><span className="k">定位</span><span>本地优先的日报记录 + Git 提交收集 + 网站监听一体化工具</span></div>
        <div className="kv-row"><span className="k">数据存储</span><span>全部数据保存在本机（SQLite），不上传任何服务器</span></div>
        <div className="kv-row"><span className="k">日报随手记</span><span>全局热键（默认 Ctrl+Alt+D）随时随地速记，支持主题与标签</span></div>
        <div className="kv-row"><span className="k">周边自动生成</span><span>基于记录自动汇总日报/周报，可选 LLM 润色、邮件推送</span></div>
        <div className="kv-row"><span className="k">Git 项目记录</span><span>添加本地仓库路径，每 5 分钟自动收集新提交</span></div>
        <div className="kv-row"><span className="k">网站监听</span><span>HTTP / TCP / Ping 探测，异常弹系统通知、Webhook、邮件</span></div>
      </div>
    </div>
  );
}
