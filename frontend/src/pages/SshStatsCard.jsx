import React, { useEffect, useRef, useState } from 'react';
import { api } from '../lib/api.js';
import { fmtBytes } from '../lib/util.js';
const fmtDur = (ms) => {
  const s = Math.max(0, Math.floor(ms / 1000));
  const h = String(Math.floor(s / 3600)).padStart(2, '0');
  const m = String(Math.floor((s % 3600) / 60)).padStart(2, '0');
  return `${h}:${m}:${String(s % 60).padStart(2, '0')}`;
};

/* 连接统计迷你曲线：latency=[{t,ms}]，null 断点跳过 */
function LatencySpark({ points }) {
  const valid = points.filter((p) => p.ms != null);
  if (valid.length < 2) return <div className="stats-spark empty">延迟采样中…（每 5 秒一次）</div>;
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
    <svg className="stats-spark" viewBox="0 0 240 48" width="100%" height="48"
      role="img" aria-label={`延迟曲线，最近 ${valid.length} 个采样点`}>
      <path d={d} fill="none" stroke="var(--green, #16a34a)" strokeWidth="1.6" />
    </svg>
  );
}

/* 连接统计卡：时长/收发字节/延迟自轮询（5s），延迟曲线。
   端口转发入口已独立成「转发」页签。
   卡片头显示「N 秒前更新」——这个卡是 5 秒一次的后台采样，
   不写出来用户会以为数字是死的。 */
export default function SshStatsCard({ live, sessionId }) {
  const [stats, setStats] = useState(null);
  const [uptime, setUptime] = useState(0);
  const baseRef = useRef({ at: 0, ms: 0 });
  const [at, setAt] = useState(0);
  const [now, setNow] = useState(Date.now());

  useEffect(() => {
    if (!live || !sessionId) { setStats(null); setUptime(0); setAt(0); return undefined; }
    let stop = false;
    const pull = async () => {
      try {
        const d = await api('GET', `/api/ssh/stats?session_id=${encodeURIComponent(sessionId)}`);
        if (stop) return;
        setStats(d);
        setAt(Date.now());
        baseRef.current = { at: Date.now(), ms: d.uptime_ms };
      } catch { /* 探测失败静默：下一轮 5s 后自愈 */ }
    };
    pull();
    const timer = setInterval(() => {
      if (!document.hidden) pull();
    }, 5000);
    const onVis = () => { if (!document.hidden) pull(); };
    document.addEventListener('visibilitychange', onVis);
    return () => {
      stop = true;
      clearInterval(timer);
      document.removeEventListener('visibilitychange', onVis);
    };
  }, [live, sessionId]);

  useEffect(() => {
    if (!live) return undefined;
    const t = setInterval(() => {
      setNow(Date.now());
      const { at: baseAt, ms } = baseRef.current;
      if (baseAt) setUptime(ms + (Date.now() - baseAt));
    }, 1000);
    return () => clearInterval(t);
  }, [live]);

  const lastLatency = stats?.latency?.length
    ? stats.latency[stats.latency.length - 1].ms : null;
  const ago = at ? Math.max(0, Math.floor((now - at) / 1000)) : 0;

  return (
    <div className="ssh-pcard">
      <div className="card-head">
        <b>连接统计</b>
        {live && at ? (
          <span className="upd" title="每 5 秒自动采样">
            <i className={ago < 8 ? 'live' : ''} />
            {ago < 2 ? '刚刚更新' : `${ago} 秒前`}
          </span>
        ) : null}
      </div>

      <div className="kv-grid">
        <div className="kv"><span>已连接时长</span><b>{live ? fmtDur(uptime) : '—'}</b></div>
        <div className="kv"><span>延迟</span><b>{lastLatency != null ? `${lastLatency} ms` : '—'}</b></div>
        <div className="kv"><span>上传</span><b>{stats ? fmtBytes(stats.bytes_out) : '—'}</b></div>
        <div className="kv"><span>下载</span><b>{stats ? fmtBytes(stats.bytes_in) : '—'}</b></div>
      </div>

      {live && <LatencySpark points={stats?.latency || []} />}
    </div>
  );
}
