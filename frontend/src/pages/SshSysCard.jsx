import React, { useEffect, useState } from 'react';
import { Button, Tooltip } from 'antd';
import { ReloadOutlined } from '@ant-design/icons';

const fmtMB = (mb) => (mb >= 1024 ? `${(mb / 1024).toFixed(1)}G` : `${mb}M`);
const fmtRate = (bs) => {
  if (bs == null) return '—';
  if (bs < 1024) return `${bs} B/s`;
  if (bs < 1024 * 1024) return `${(bs / 1024).toFixed(1)} KB/s`;
  return `${(bs / 1024 / 1024).toFixed(2)} MB/s`;
};
/* "1 week 18 hours, 40 min" → "12 天"（不足一天退回小时/分钟） */
const fmtUptimeDays = (s) => {
  const str = String(s || '');
  const w = str.match(/(\d+)\s*week/), d = str.match(/(\d+)\s*day/);
  const h = str.match(/(\d+)\s*hour/), m = str.match(/(\d+)\s*min/);
  if (w || d) return `${(w ? +w[1] * 7 : 0) + (d ? +d[1] : 0)} 天`;
  if (h) return `${h[1]} 小时`;
  if (m) return `${m[1]} 分钟`;
  return '—';
};

/* 可视化仪表条：挂载/数值变化时宽度动画，阈值变色（绿→琥珀→红） */
function Meter({ label, pct, detail }) {
  const p = Math.max(0, Math.min(100, Math.round(pct || 0)));
  const [w, setW] = useState(0);
  useEffect(() => {
    const t = setTimeout(() => setW(p), 60);
    return () => clearTimeout(t);
  }, [p]);
  const level = p >= 85 ? 'hot' : p >= 60 ? 'warm' : 'cool';
  return (
    <div className="meter">
      <div className="meter-top">
        <span>{label}</span>
        <b>{detail != null ? detail : `${p}%`}</b>
      </div>
      <div className="meter-bar">
        <i className={level} style={{ width: `${w}%` }} />
      </div>
    </div>
  );
}

const parseFrac = (s) => {          // "8177/7701"（MB 或 GB）
  const m = String(s || '').match(/^([\d.]+)\/([\d.]+)\s*(%?)/);
  if (!m) return null;
  const used = parseFloat(m[1]), total = parseFloat(m[2]);
  if (!total) return null;
  return { used, total, pct: m[3] === '%' ? used : (used / total) * 100, unit: m[3] === '%' ? '' : 'M' };
};

/* 服务器系统信息卡：CPU/内存/交换/磁盘 仪表 + 负载/运行天数 + 网络流量。
   数据来自 /api/ssh/info（后端一次 exec 采集，60s 缓存，可强制刷新）。 */
export default function SshSysCard({ live, info, infoLoading, onRefreshInfo }) {
  const mem = parseFrac(info?.mem);
  const swap = parseFrac(info?.swap);
  const diskM = String(info?.disk || '').match(/^(\S+)\s+(\d+)%$/);
  const loads = String(info?.load || '').split(/\s+/).filter(Boolean);
  const cpu = info?.cpu ? Math.round(parseFloat(info.cpu)) : null;

  return (
    <div className="ssh-pcard">
      <div className="card-head">
        <b>系统信息</b>
        <Tooltip title={info ? '强制重新采集' : '采集中…'}>
          <Button size="small" type="text" icon={<ReloadOutlined />}
            loading={infoLoading} disabled={!live || infoLoading}
            onClick={onRefreshInfo} />
        </Tooltip>
      </div>

      {!live || !info ? (
        <div className="sys-loading">{live ? '正在采集服务器信息…' : '连接后展示系统仪表'}</div>
      ) : (
        <>
          <div className="meters">
            {cpu != null && <Meter label="CPU" pct={cpu} detail={`${cpu}%`} />}
            {mem && (
              <Meter label="内存" pct={mem.pct}
                detail={`${fmtMB(mem.used)} / ${fmtMB(mem.total)}`} />
            )}
            {swap && swap.total > 0 && (
              <Meter label="交换" pct={swap.pct}
                detail={`${fmtMB(swap.used)} / ${fmtMB(swap.total)}`} />
            )}
            {diskM && (
              <Meter label="磁盘 /" pct={+diskM[2]} detail={diskM[1]} />
            )}
          </div>

          <div className="sys-chips">
            {loads.length > 0 && (
              <span className="chip grp" title="1/5/15 分钟平均负载">
                负载 {loads.map((l, i) => <b key={i}>{l}</b>)}
              </span>
            )}
            <span className="chip" title={info.uptime}>运行 {fmtUptimeDays(info.uptime)}</span>
            {info.cores && <span className="chip">{info.cores} 核心</span>}
          </div>

          <div className="sys-grid">
            <div className="sys-kv"><span>主机名</span><b title={info.hostname}>{info.hostname || '—'}</b></div>
            <div className="sys-kv"><span>系统</span><b title={info.os}>{info.os || '—'}</b></div>
            <div className="sys-kv"><span>内核</span><b title={info.kernel}>{info.kernel || '—'}</b></div>
            <div className="sys-kv">
              <span>网络流量</span>
              <b>
                {info.net_rx_s != null
                  ? `↑${fmtRate(info.net_tx_s)} ↓${fmtRate(info.net_rx_s)}`
                  : '—'}
              </b>
            </div>
          </div>
        </>
      )}
    </div>
  );
}
