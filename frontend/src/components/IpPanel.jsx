import React, { useCallback, useEffect, useState } from 'react';
import { usePagePending } from './PagePreparation.jsx';
import { App as AntApp, Button, Tooltip } from 'antd';
import { CopyOutlined, ReloadOutlined } from '@ant-design/icons';
import { api } from '../lib/api.js';

const msClass = (ms) => {
  if (ms == null) return 'bad';
  if (ms < 80) return 'good';
  if (ms < 200) return 'mid';
  if (ms < 500) return 'slow';
  return 'bad';
};

/** IP 工具主面板：页面（#/ip）与快捷小窗（/ip-quick）共用，自包含加载与刷新。 */
export default function IpPanel({ popup = false }) {
  const { message } = AntApp.useApp();
  const [domestic, setDomestic] = useState(null);
  const [foreign, setForeign] = useState(null);
  const [local, setLocal] = useState([]);
  const [dns, setDns] = useState([]);
  const [lat, setLat] = useState(null);
  const [domesticBusy, setDomesticBusy] = useState(true);
  const [foreignBusy, setForeignBusy] = useState(true);
  const [localBusy, setLocalBusy] = useState(true);
  const [dnsBusy, setDnsBusy] = useState(true);
  const [domesticError, setDomesticError] = useState('');
  const [foreignError, setForeignError] = useState('');
  const [localError, setLocalError] = useState('');
  const [dnsError, setDnsError] = useState('');
  const [latBusy, setLatBusy] = useState(true);
  const [reloadKey, setReloadKey] = useState(0);
  usePagePending(domesticBusy || foreignBusy || localBusy || dnsBusy || latBusy);

  useEffect(() => {
    if (!popup) return;
    const refresh = () => setReloadKey(k => k + 1);
    const onKey = e => {
      if (e.key !== 'F5' || e.ctrlKey || e.shiftKey || e.altKey) return;
      e.preventDefault();
      if (!e.repeat) refresh();
    };
    window.addEventListener('keydown', onKey);
    window.addEventListener('vigil-reshow', refresh);
    return () => {
      window.removeEventListener('keydown', onKey);
      window.removeEventListener('vigil-reshow', refresh);
    };
  }, [popup]);

  useEffect(() => {
    let alive = true;
    setDomestic(null);
    setForeign(null);
    setLocal([]);
    setDns([]);
    setDomesticBusy(true);
    setForeignBusy(true);
    setLocalBusy(true);
    setDnsBusy(true);
    setDomesticError('');
    setForeignError('');
    setLocalError('');
    setDnsError('');
    setLatBusy(true);
    setLat(null);

    const load = (path, apply, fail, finish) => api('GET', path)
      .then((data) => { if (alive) apply(data); })
      .catch((error) => { if (alive) fail(error.message || '获取失败'); })
      .finally(() => { if (alive) finish(false); });

    load('/api/ip/local', (d) => setLocal(d.local || []), setLocalError, setLocalBusy);
    load('/api/ip/domestic', (d) => setDomestic(d.domestic), setDomesticError, setDomesticBusy);
    load('/api/ip/foreign', (d) => setForeign(d.foreign), setForeignError, setForeignBusy);
    load('/api/ip/dns', (d) => setDns(d.dns || []), setDnsError, setDnsBusy);
    load('/api/ip/latency', (d) => setLat(d.targets || []),
      () => setLat([]), setLatBusy);
    return () => { alive = false; };
  }, [reloadKey]);

  const copy = useCallback(async (text) => {
    if (!text) return;
    try {
      await navigator.clipboard.writeText(text);
      message.success(`已复制 ${text}`);
    } catch {
      message.error('复制失败');
    }
  }, [message]);

  const address = (ip, className) => popup && ip
    ? <button className={`${className} ipq-address`} type="button" title="复制地址" onClick={() => copy(ip)}>{ip}</button>
    : <span className={className}>{ip || '未返回'}</span>;

  const dom = domestic;
  const forx = foreign;
  const pub = {
    success: !!(dom || forx),
    error: [domesticError, foreignError].filter(Boolean).join('；'),
  };
  const publicBusy = domesticBusy || foreignBusy;
  const dual = !!dom && !!forx && dom.ip !== forx.ip;
  const placeOf = (o) => (o
    ? [...new Set([o.country, o.region, o.city, o.place].filter(Boolean))].join(' · ')
    : '');
  const main = forx || (dom ? { ip: dom.ip } : null);
  const onlyOneOutlet = !publicBusy && !!(dom || forx) && !(dom && forx);

  return (
    <div className="ip-panel">
      {/* 公网出口：分流时国内/国外两条，否则单条 */}
      <section className="card ip-hero">
        <div className="ip-hero-head">
          <span className="ip-hero-label">公网出口</span>
          <Tooltip title={popup ? "重新探测 · F5" : "重新探测"}>
            <Button
              type="text" size="small" icon={<ReloadOutlined />}
              loading={publicBusy} onClick={() => setReloadKey((k) => k + 1)}
              aria-label="重新探测"
            >{popup ? "刷新 · F5" : null}</Button>
          </Tooltip>
        </div>
        {publicBusy && !pub.success && <div className="ip-lat-loading">正在探测国内/国外出口…</div>}
        {!publicBusy && !pub.success && (
          <div className="ip-hero-error">
            <span>{pub.error || '公网出口查询失败'}</span>
            <Button size="small" onClick={() => setReloadKey((k) => k + 1)}>重试</Button>
          </div>
        )}
        {pub.success && dual && (
          <div className="ip-dual">
            <div className="ip-out">
              <div className="ip-out-head">
                <span className="ip-out-tag local">国内</span>
                {address(dom.ip, 'ip-out-ip')}
                <Button size="small" type="text" icon={<CopyOutlined />}
                        onClick={() => copy(dom.ip)}>复制</Button>
              </div>
              {dom.place && <div className="ip-out-meta">{dom.place}</div>}
            </div>
            <div className="ip-out alt">
              <div className="ip-out-head">
                <span className="ip-out-tag foreign">国外</span>
                {address(forx.ip, 'ip-out-ip')}
                <Button size="small" type="text" icon={<CopyOutlined />}
                        onClick={() => copy(forx.ip)}>复制</Button>
              </div>
              <div className="ip-out-meta">
                {[placeOf(forx), forx.isp,
                  forx.asn ? `AS${String(forx.asn).replace(/^AS/i, '')}` : '']
                  .filter(Boolean).join(' · ')}
              </div>
            </div>
            <div className="ip-out-note">两个探测站点返回了不同的出口地址</div>
          </div>
        )}
        {pub.success && !dual && main && (
          <>
            <div className="ip-big-row">
              {address(main.ip, 'ip-big')}
              <Tooltip title="复制 IP">
                <Button
                  type="primary" size="small" icon={<CopyOutlined />}
                  onClick={() => copy(main.ip)}
                >
                  复制
                </Button>
              </Tooltip>
            </div>
            <div className="ip-meta">
              {forx ? (
                <>
                  {placeOf(forx) && <span>{placeOf(forx)}</span>}
                  {forx.isp && <span className="dim"> · {forx.isp}</span>}
                  {forx.asn && (
                    <span className="dim"> · AS{String(forx.asn).replace(/^AS/i, '')}</span>
                  )}
                  {forx.lat != null && (
                    <span className="dim">
                      · {Number(forx.lat).toFixed(2)}, {Number(forx.lon).toFixed(2)}
                    </span>
                  )}
                </>
              ) : (
                dom.place && <span>{dom.place}</span>
              )}
            </div>
          </>
        )}
        {publicBusy && pub.success && <div className="ip-lat-loading">正在继续查询另一个出口…</div>}
        {onlyOneOutlet && pub.error && <div className="ip-out-meta">另一个出口查询失败：{pub.error}</div>}
      </section>

      {/* 内网 */}
      <section className="card ip-card">
        <div className="ip-card-head">
          <span className="ip-card-title">内网 IP</span>
          <span className="ip-card-sub">点击右侧按钮复制</span>
        </div>
        {localBusy && local.length === 0 && <div className="ip-lat-loading">正在读取本机网卡地址…</div>}
        {!localBusy && local.length === 0 && (
          <div className="ip-lat-loading">{localError || '未检测到内网地址'}</div>
        )}
        {local.map((x) => (
          <div className="ip-row" key={x.ip}>
            <span className="ip-row-tag">{x.via}</span>
            {address(x.ip, 'ip-row-ip')}
            <Button size="small" type="text" icon={<CopyOutlined />}
                    onClick={() => copy(x.ip)}>复制</Button>
          </div>
        ))}
      </section>

      {/* 站点延迟 */}
      <section className="card ip-card">
        <div className="ip-card-head">
          <span className="ip-card-title">站点延迟</span>
          <span className="ip-card-sub">TCP 握手{lat?.length ? ` · ${lat.filter(t => t.ms != null).length}/${lat.length} 可达` : ''}</span>
        </div>
        {latBusy && <div className="ip-lat-loading">正在并发探测 8 个站点…</div>}
        {!latBusy && (
          <div className="ip-lat-grid">
            {(lat || []).map((t) => (
              <div className="ip-lat" key={t.host}>
                <span className="ip-lat-name">
                  <b>{t.name}</b>
                  <span className="ip-lat-cat">{t.cat}</span>
                </span>
                <span className={`ip-lat-ms ${msClass(t.ms)}`}>
                  {t.ms == null ? '超时' : `${t.ms}ms`}
                </span>
              </div>
            ))}
            {(!lat || lat.length === 0) && (
              <div className="ip-lat-loading">延迟探测失败，稍后刷新重试</div>
            )}
          </div>
        )}
      </section>

      {/* DNS 出口 */}
      <section className="card ip-card">
        <div className="ip-card-head">
          <span className="ip-card-title">DNS 出口</span>
          <span className="ip-card-sub">各公共 DNS 观测到的出口地址</span>
        </div>
        {dnsBusy && dns.length === 0 && <div className="ip-lat-loading">正在查询公共 DNS…</div>}
        {!dnsBusy && dns.length === 0 && (
          <div className="ip-lat-loading">{dnsError || '未获取到 DNS 探测结果'}</div>
        )}
        {dns.map((d) => (
          <div className="ip-row" key={d.server}>
            <span className="ip-row-tag">{d.label.split(' ')[0]}</span>
            {address(d.ip, 'ip-row-ip')}
            <span className="ip-row-meta">{d.server}</span>
            {d.ip && (
              <Button size="small" type="text" icon={<CopyOutlined />}
                      onClick={() => copy(d.ip)}>复制</Button>
            )}
          </div>
        ))}
      </section>
    </div>
  );
}
