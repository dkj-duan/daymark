import React, { useEffect, useRef, useState } from 'react';
import { Button, Tooltip } from 'antd';
import {
  CloudServerOutlined, DeleteOutlined, DisconnectOutlined, EditOutlined,
  LinkOutlined, PlusOutlined,
} from '@ant-design/icons';
import { api } from '../api.js';

const fmtBytes = (n) => {
  if (n == null) return '—';
  if (n < 1024) return `${n} B`;
  if (n < 1024 * 1024) return `${(n / 1024).toFixed(1)} KB`;
  return `${(n / 1024 / 1024).toFixed(1)} MB`;
};
const fmtDur = (ms) => {
  const s = Math.max(0, Math.floor(ms / 1000));
  const h = String(Math.floor(s / 3600)).padStart(2, '0');
  const m = String(Math.floor((s % 3600) / 60)).padStart(2, '0');
  return `${h}:${m}:${String(s % 60).padStart(2, '0')}`;
};

/* 连接统计迷你曲线：latency=[{t,ms}]，null 断点跳过 */
function LatencySpark({ points }) {
  const valid = points.filter((p) => p.ms != null);
  if (valid.length < 2) return <div className="stats-spark empty">暂无延迟数据</div>;
  const xs = valid.map((p) => p.t);
  const ys = valid.map((p) => p.ms);
  const x0 = Math.min(...xs), x1 = Math.max(...xs) || 1;
  const y0 = Math.min(...ys), y1 = Math.max(...ys) || 1;
  const d = valid.map((p, i) => {
    const x = ((p.t - x0) / (x1 - x0 || 1)) * 240;
    const y = 44 - ((p.ms - y0) / (y1 - y0 || 1)) * 40;
    return `${i ? 'L' : 'M'}${x.toFixed(1)} ${y.toFixed(1)}`;
  }).join('');
  return (
    <svg className="stats-spark" viewBox="0 0 240 48" width="100%" height="48">
      <path d={d} fill="none" stroke="var(--green, #16a34a)" strokeWidth="1.6" />
    </svg>
  );
}

export default function SshSidePanel({
  host, sessionLabel, live, info, sessionId,
  snips, onSendSnip, onEditHost, onDisconnect,
  onEditSnip, onDeleteSnip, onNewSnip, onOpenForwards,
}) {
  const [stats, setStats] = useState(null);
  const [uptime, setUptime] = useState(0);
  const baseRef = useRef({ at: 0, ms: 0 });

  useEffect(() => {
    if (!live || !sessionId) { setStats(null); setUptime(0); return undefined; }
    let stop = false;
    const pull = async () => {
      try {
        const d = await api('GET', `/api/ssh/stats?session_id=${encodeURIComponent(sessionId)}`);
        if (stop) return;
        setStats(d);
        baseRef.current = { at: Date.now(), ms: d.uptime_ms };
      } catch { /* 探测失败静默 */ }
    };
    pull();
    const timer = setInterval(pull, 5000);
    return () => { stop = true; clearInterval(timer); };
  }, [live, sessionId]);

  useEffect(() => {
    if (!live) return undefined;
    const t = setInterval(() => {
      const { at, ms } = baseRef.current;
      if (at) setUptime(ms + (Date.now() - at));
    }, 1000);
    return () => clearInterval(t);
  }, [live]);

  return (
    <>
      {/* 主机信息卡 */}
      <div className="ssh-pcard">
        <div className="head">
          <span className="ico"><CloudServerOutlined /></span>
          <div className="t">
            <b>{host?.host || sessionLabel || '未连接'}</b>
            <span className={`st${live ? ' on' : ''}`}>
              <i />{live ? '已连接' : '未连接'}
            </span>
          </div>
          {host && (
            <Tooltip title="编辑主机">
              <Button size="small" type="text" icon={<EditOutlined />} onClick={onEditHost} />
            </Tooltip>
          )}
        </div>
        <div className="kv-rows">
          <div className="kv"><span>主机地址</span><b>{host?.host || '—'}</b></div>
          <div className="kv"><span>端口</span><b>{host?.port ?? '—'}</b></div>
          <div className="kv"><span>用户名</span><b>{host?.username || '—'}</b></div>
          <div className="kv"><span>连接方式</span><b>{host ? (host.auth_type === 'key' ? '私钥登录' : '密码登录') : '—'}</b></div>
        </div>
        {live && (
          <Button block danger icon={<DisconnectOutlined />} onClick={onDisconnect}>
            断开连接
          </Button>
        )}
      </div>

      {/* 快捷命令 */}
      <div className="ssh-pcard">
        <div className="card-head">
          <b>快捷命令</b>
          <Button size="small" type="text" icon={<PlusOutlined />} onClick={onNewSnip} title="新增片段" />
        </div>
        <div className="snip-list">
          {snips.map((s) => (
            <div key={s.id} className="snip-row">
              <button type="button" className="pick" disabled={!live}
                onClick={() => onSendSnip(s.command)} title={`发送：${s.command}`}>
                <b>{s.name}</b>
                <span>{s.command}</span>
              </button>
              {!s.builtin && (
                <span className="acts">
                  <Button size="small" type="text" icon={<EditOutlined />} onClick={() => onEditSnip(s)} />
                  <Button size="small" type="text" danger icon={<DeleteOutlined />} onClick={() => onDeleteSnip(s)} />
                </span>
              )}
            </div>
          ))}
        </div>
      </div>

      {/* 连接统计 */}
      <div className="ssh-pcard">
        <div className="card-head"><b>连接统计</b></div>
        <div className="kv-rows">
          <div className="kv"><span>已连接时长</span><b>{live ? fmtDur(uptime) : '—'}</b></div>
          <div className="kv"><span>上传</span><b>{stats ? fmtBytes(stats.bytes_out) : '—'}</b></div>
          <div className="kv"><span>下载</span><b>{stats ? fmtBytes(stats.bytes_in) : '—'}</b></div>
          <div className="kv"><span>延迟</span><b>
            {stats?.latency?.length
              ? (stats.latency[stats.latency.length - 1].ms != null
                ? `${stats.latency[stats.latency.length - 1].ms} ms` : '—')
              : '—'}
          </b></div>
        </div>
        {live && <LatencySpark points={stats?.latency || []} />}
        <Button size="small" block icon={<LinkOutlined />} disabled={!live}
          onClick={onOpenForwards}>端口转发</Button>
      </div>
    </>
  );
}
