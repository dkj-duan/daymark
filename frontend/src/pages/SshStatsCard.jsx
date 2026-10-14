import React, { useEffect, useRef, useState } from 'react';
import { api } from '../lib/api.js';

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

/* 连接统计卡：时长/收发字节/延迟自轮询（5s），延迟曲线。
   端口转发入口已独立成「转发」页签。 */
export default function SshStatsCard({ live, sessionId }) {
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

  const lastLatency = stats?.latency?.length
    ? stats.latency[stats.latency.length - 1].ms : null;

  return (
    <div className="ssh-pcard">
      <div className="card-head"><b>连接统计</b></div>
      <div className="kv-rows">
        <div className="kv"><span>已连接时长</span><b>{live ? fmtDur(uptime) : '—'}</b></div>
        <div className="kv"><span>上传</span><b>{stats ? fmtBytes(stats.bytes_out) : '—'}</b></div>
        <div className="kv"><span>下载</span><b>{stats ? fmtBytes(stats.bytes_in) : '—'}</b></div>
        <div className="kv"><span>延迟</span><b>{lastLatency != null ? `${lastLatency} ms` : '—'}</b></div>
      </div>
      {live && <LatencySpark points={stats?.latency || []} />}
    </div>
  );
}
