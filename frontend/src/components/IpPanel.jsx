import React, { useCallback, useEffect, useState } from 'react';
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
export default function IpPanel() {
  const { message } = AntApp.useApp();
  const [info, setInfo] = useState(null);
  const [lat, setLat] = useState(null);
  const [loading, setLoading] = useState(true);
  const [latBusy, setLatBusy] = useState(true);
  const [reloadKey, setReloadKey] = useState(0);

  useEffect(() => {
    let alive = true;
    setLoading(true);
    setLatBusy(true);
    setLat(null);
    api('GET', '/api/ip/info')
      .then((d) => { if (alive) setInfo(d); })
      .catch((e) => { if (alive) setInfo({ ok: false, error: e.message || '获取失败' }); })
      .finally(() => { if (alive) setLoading(false); });
    api('GET', '/api/ip/latency')
      .then((d) => { if (alive) setLat(d.targets || []); })
      .catch(() => { if (alive) setLat([]); })
      .finally(() => { if (alive) setLatBusy(false); });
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

  const pub = info?.public || {};
  const dom = pub.domestic;
  const forx = pub.foreign;
  const dual = !!pub.dual && !!dom && !!forx;
  const placeOf = (o) => (o
    ? [...new Set([o.country, o.region, o.city, o.place].filter(Boolean))].join(' · ')
    : '');
  const local = info?.local || [];
  const dns = info?.dns || [];
  const main = forx || (dom ? { ip: dom.ip } : null);
  // 整个 /api/ip/info 失败（如 502）时也要有失败态：pub 是空对象，
  // 只判 pub.success === false 会让公网卡片整个空白、看不出发生了什么
  const apiError = info && info.ok === false ? (info.error || '获取失败') : null;

  return (
    <div className="ip-panel">
      {/* 公网出口：分流时国内/国外两条，否则单条 */}
      <section className="card ip-hero">
        <div className="ip-hero-head">
          <span className="ip-hero-label">公网出口</span>
          <Tooltip title="重新探测">
            <Button
              type="text" size="small" icon={<ReloadOutlined />}
              loading={loading} onClick={() => setReloadKey((k) => k + 1)}
              aria-label="重新探测"
            />
          </Tooltip>
        </div>
        {loading && <div className="ip-lat-loading">正在探测国内/国外出口与 DNS…</div>}
        {!loading && (pub.success === false || apiError) && (
          <div className="ip-hero-error">
            <span>{pub.error || apiError || '公网出口查询失败'}</span>
            <Button size="small" onClick={() => setReloadKey((k) => k + 1)}>重试</Button>
          </div>
        )}
        {!loading && pub.success && dual && (
          <div className="ip-dual">
            <div className="ip-out">
              <div className="ip-out-head">
                <span className="ip-out-tag local">国内</span>
                <span className="ip-out-ip">{dom.ip}</span>
                <Button size="small" type="text" icon={<CopyOutlined />}
                        onClick={() => copy(dom.ip)}>复制</Button>
              </div>
              {dom.place && <div className="ip-out-meta">{dom.place}</div>}
            </div>
            <div className="ip-out alt">
              <div className="ip-out-head">
                <span className="ip-out-tag foreign">国外</span>
                <span className="ip-out-ip">{forx.ip}</span>
                <Button size="small" type="text" icon={<CopyOutlined />}
                        onClick={() => copy(forx.ip)}>复制</Button>
              </div>
              <div className="ip-out-meta">
                {[placeOf(forx), forx.isp,
                  forx.asn ? `AS${String(forx.asn).replace(/^AS/i, '')}` : '']
                  .filter(Boolean).join(' · ')}
              </div>
            </div>
            <div className="ip-out-note">两源出口不同：境内直连 + 境外代理（分流）</div>
          </div>
        )}
        {!loading && pub.success && !dual && main && (
          <>
            <div className="ip-big-row">
              <span className="ip-big">{main.ip}</span>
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
      </section>

      {/* 内网 */}
      <section className="card ip-card">
        <div className="ip-card-head">
          <span className="ip-card-title">内网 IP</span>
          <span className="ip-card-sub">点击右侧按钮复制</span>
        </div>
        {local.length === 0 && <div className="ip-lat-loading">未检测到内网地址</div>}
        {local.map((x) => (
          <div className="ip-row" key={x.ip}>
            <span className="ip-row-tag">{x.via}</span>
            <span className="ip-row-ip">{x.ip}</span>
            <Button size="small" type="text" icon={<CopyOutlined />}
                    onClick={() => copy(x.ip)}>复制</Button>
          </div>
        ))}
      </section>

      {/* 站点延迟 */}
      <section className="card ip-card">
        <div className="ip-card-head">
          <span className="ip-card-title">站点延迟</span>
          <span className="ip-card-sub">TCP 握手计时 · 境内 / 境外</span>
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
          <span className="ip-card-sub">各公共 DNS 看到的你的出口 · 不同即存在分流</span>
        </div>
        {dns.length === 0 && <div className="ip-lat-loading">未获取到 DNS 探测结果</div>}
        {dns.map((d) => (
          <div className="ip-row" key={d.server}>
            <span className="ip-row-tag">{d.label.split(' ')[0]}</span>
            <span className="ip-row-ip">{d.ip || '未返回'}</span>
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
