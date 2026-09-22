import React, { useEffect, useRef, useState } from 'react';
import { App as AntApp, Button, Collapse, Progress, Space, Typography } from 'antd';
import {
  CheckCircleOutlined, CloudDownloadOutlined, LinkOutlined, ReloadOutlined, SyncOutlined,
} from '@ant-design/icons';
import { api } from '../api.js';
import BrandMark from '../BrandMark.jsx';

const REPO_URL = 'https://gitee.com/duan_kangjia/vigil';
const RELEASES_URL = `${REPO_URL}/releases`;
const REPO_LABEL = REPO_URL.replace(/^https?:\/\//, '');

const FEATURES = [
  ['日报随手记', '全局热键（默认 Ctrl+Alt+D）随时速记，支持主题与标签'],
  ['待办事项', '优先级 / 标签 / 子任务 / 截止提醒，支持每天、每周等重复任务'],
  ['定时生成', '基于当日记录汇总日报、本周记录汇总周报，可选 LLM 润色与邮件推送'],
  ['剪贴板历史', '默认 Ctrl+Alt+V 呼出小窗，文字 / 图片 / 文件路径点击即用'],
  ['Git 项目记录', '添加本地仓库路径，每 5 分钟自动收集新提交并归入当日日报'],
  ['网站与端口监听', 'HTTP / TCP / Ping 探测，端口占用可视，异常自动告警'],
  ['全局热键小窗', '主面板 Ctrl+Alt+H · 速记 Ctrl+Alt+D · 剪贴板 Ctrl+Alt+V · 待办 Ctrl+Alt+T'],
  ['通知渠道', '桌面右上角提醒弹窗、钉钉/飞书/企业微信/Discord/Slack Webhook、SMTP 邮件'],
];

/* 关于：版本与更新 / 项目信息 / 功能说明，三块分开展示 */
export default function AboutPage({ version }) {
  const { message } = AntApp.useApp();
  const [phase, setPhase] = useState('idle');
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
    clearInterval(pollRef.current);   // 重复点下载会再起一个轮询，先掐掉旧的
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
      message.success('应用即将退出，随后弹出安装向导，请按提示完成升级…');
    } catch (e) {
      setPhase('ready');
      message.error(e.message);
    }
  };

  const currentVer = info?.current || version || '…';

  return (
    <div className="about-page page-enter">
      <div className="card">
        <div className="about-hero">
          <BrandMark size={56} />
          <Typography.Title level={3} style={{ margin: 0 }}>日迹 Daymark</Typography.Title>
          <Typography.Text type="secondary">留下每天的轨迹 · 本地日报与效率工具</Typography.Text>
        </div>
        <div className="kv-row">
          <span className="k">当前版本</span>
          <span>v{currentVer}</span>
        </div>
        <div className="kv-row">
          <span className="k">检查更新</span>
          <Space size={10} wrap>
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
          <div className="kv-row stack">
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
          <div className="kv-row stack">
            <div style={{ marginBottom: 6, fontSize: 12.5 }}>正在下载升级包… {progress}%</div>
            <Progress percent={progress} size="small" />
          </div>
        )}
        {phase === 'ready' && (
          <div className="kv-row stack">
            <Button type="primary" icon={<SyncOutlined />} onClick={install}>
              立即安装
            </Button>
            <div className="about-sub">
              点击后应用将自动退出并弹出新版安装向导，按提示完成后应用自动启动，数据不受影响。
            </div>
          </div>
        )}
        {phase === 'installing' && (
          <div className="kv-row">
            <SyncOutlined spin style={{ color: 'var(--primary)', marginRight: 8 }} />
            应用即将退出，请留意弹出的安装向导…
          </div>
        )}
        <div className="kv-row stack">
          <div className="about-sub">
            更新清单托管在 Gitee，检查与下载仅访问下方仓库地址；不采集任何使用数据。
          </div>
        </div>
      </div>

      <div className="card">
        <div className="kv-row"><span className="k">定位</span><span>本地优先的日报记录 + Git 提交收集 + 网站监听一体化工具</span></div>
        <div className="kv-row"><span className="k">数据存储</span><span>全部数据保存在本机（SQLite），不上传任何服务器</span></div>
        <div className="kv-row">
          <span className="k">开源仓库</span>
          <a className="about-link" href={REPO_URL} target="_blank" rel="noreferrer">
            <LinkOutlined />
            <span>{REPO_LABEL}</span>
          </a>
        </div>
        <div className="kv-row">
          <span className="k">历史版本</span>
          <a className="about-link" href={RELEASES_URL} target="_blank" rel="noreferrer">
            <CloudDownloadOutlined />
            <span>Releases 下载页</span>
          </a>
        </div>
        <div className="kv-row stack">
          <div className="about-sub">问题反馈与新特性建议，欢迎在仓库 Issue 中提出。</div>
        </div>
      </div>

      <div className="card">
        <Collapse
          ghost
          items={[{
            key: 'features',
            label: <span style={{ fontSize: 13, color: 'var(--text2)', padding: '0 4px' }}>功能说明</span>,
            children: (
              <div style={{ fontSize: 12.5, color: 'var(--text2)', lineHeight: 1.9, padding: '0 4px 8px' }}>
                {FEATURES.map(([k, v]) => (
                  <div key={k}>
                    <b style={{ color: 'var(--text)' }}>{k}</b>
                    <span style={{ color: 'var(--text3)' }}> · </span>
                    {v}
                  </div>
                ))}
              </div>
            ),
          }]}
        />
      </div>
    </div>
  );
}
