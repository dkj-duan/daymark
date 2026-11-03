import React, { useEffect, useRef, useState } from 'react';
import { Button, Tooltip } from 'antd';
import { ReloadOutlined } from '@ant-design/icons';
import {
  Meter, fmtMB, fmtRate, fmtUptimeDays, parseFrac, parseDisk,
} from '../features/ssh/sysMetrics.jsx';

/* 自动刷新节奏：15 秒。
   为什么不是 60：卡头上明写着「N 秒前更新」，60 秒的间隔里这个数字会
   一路爬到「1 分前」，用户看到的是「一份越来越旧的数据」，观感就是
   「根本不更新」。15 秒能把 CPU/内存/流量的变化真实反映出来，而每次
   采集只是一条 exec（vmstat 1 2，约 1 秒），对远端负载可忽略。 */
const REFRESH_MS = 15000;

/** 相对时间：<5s → 「刚刚」，<60 → 「N 秒前」，<3600 → 「N 分前」 */
const fmtAgo = (sec) => {
  if (sec < 5) return '刚刚';
  if (sec < 60) return `${sec} 秒前`;
  if (sec < 3600) return `${Math.floor(sec / 60)} 分前`;
  return `${Math.floor(sec / 3600)} 小时前`;
};

/* 服务器系统信息卡：CPU/内存/交换/磁盘 仪表 + 负载/运行天数 + 网络流量。
   数据来自 /api/ssh/info（后端一次 exec 采集，force=1 跳过 60s 缓存）。
   卡头「N 秒前更新」每秒跳动，下面一条细进度线走到头就重采一次——让
   「它在自动更新」这件事本身可见，而不用等数值发生变化才敢相信。 */
export default function SshSysCard({ live, info, infoLoading, onRefreshInfo }) {
  const mem = parseFrac(info?.mem);
  const swap = parseFrac(info?.swap);
  const disk = parseDisk(info?.disk);
  const loads = String(info?.load || '').split(/\s+/).filter(Boolean);
  const cpu = info?.cpu ? Math.round(parseFloat(info.cpu)) : null;

  const [at, setAt] = useState(0);          // 数据落地时间
  const [now, setNow] = useState(Date.now());
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    if (!info) return;
    setAt(Date.now());
    setFailed(false);      // 拿到新数据 = 上一轮失败已恢复
  }, [info]);
  useEffect(() => {
    const t = setInterval(() => setNow(Date.now()), 1000);
    return () => clearInterval(t);
  }, []);
  const ago = at ? Math.max(0, Math.floor((now - at) / 1000)) : 0;

  /* 自动刷新：回调存 ref（父组件每次渲染都会换新函数，直接进依赖会
     把定时器重置成「永远不触发」）；loading 也走 ref，慢链路下不叠请求。 */
  const refreshRef = useRef(onRefreshInfo);
  refreshRef.current = onRefreshInfo;
  const loadingRef = useRef(false);
  loadingRef.current = infoLoading;

  useEffect(() => {
    if (!live) return undefined;
    const pull = async () => {
      if (loadingRef.current) return;
      const ok = await refreshRef.current?.();
      if (ok === false) setFailed(true);
    };
    // 首次挂载（含从别的页签切回来）立刻采一次：组件重挂后 at 归零，
    // 不能拿一份「可能已经放了好几分钟」的旧数据冒充刚刚更新。
    if (!at) pull();
    const timer = setInterval(() => {
      if (!document.hidden) pull();          // 窗口在后台就别敲远端了
    }, REFRESH_MS);
    // 切回前台时，超过一个周期没采过就立刻补一次（别等下一个 15s）
    const onVis = () => {
      if (document.hidden) return;
      setNow(Date.now());
      if (Date.now() - (at || 0) >= REFRESH_MS) pull();
    };
    document.addEventListener('visibilitychange', onVis);
    return () => {
      clearInterval(timer);
      document.removeEventListener('visibilitychange', onVis);
    };
  }, [live, at]);

  /* 细进度线：走满一个刷新周期就归零重来 */
  const pct = at ? Math.min(100, Math.round(((now - at) / REFRESH_MS) * 100)) : 0;

  return (
    <div className="ssh-pcard">
      <div className="card-head">
        <b>系统信息</b>
        {live && info ? (
          <span className={`upd${failed ? ' bad' : ''}`}
            title={`每 ${REFRESH_MS / 1000} 秒自动刷新，点右侧按钮立即重采`}>
            <i className={failed ? 'bad' : (ago < REFRESH_MS / 1000 + 5 ? 'live' : '')} />
            {failed ? '刷新失败，重试中' : `${fmtAgo(ago)}更新`}
          </span>
        ) : null}
        <Tooltip title={info ? '立即重新采集' : '采集中…'}>
          <Button size="small" type="text" icon={<ReloadOutlined />}
            loading={infoLoading} disabled={!live || infoLoading}
            onClick={onRefreshInfo} />
        </Tooltip>
        {live && info ? (
          <span className={`upd-bar${failed ? ' bad' : ''}`} aria-hidden="true">
            <i style={{ width: `${failed ? 100 : pct}%` }} />
          </span>
        ) : null}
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
            {disk && (
              <Meter label={`磁盘 ${disk.mount}`} pct={disk.pct} detail={`${disk.pct}%`} />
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
