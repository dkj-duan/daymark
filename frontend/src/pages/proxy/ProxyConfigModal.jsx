import React, { useEffect, useMemo, useRef, useState } from 'react';
import {
  Button, Drawer, Input, InputNumber, Segmented, Space, Switch, Tag, message,
} from 'antd';
import {
  CheckCircleOutlined, PlusOutlined, SafetyCertificateOutlined, WarningOutlined,
} from '@ant-design/icons';
import { api } from '../../lib/api.js';

const COMMON_BYPASS_TEMPLATES = [
  '*.apple.com',
  '*.icloud.com',
  '*.mzstatic.com',
  '*.bank*.com',
];

function buildPresets(tunDetected) {
  const bestUpstream = tunDetected ? 'direct' : 'auto';
  return [
    {
      id: 'daily_safe',
      title: '日常零干扰',
      badge: '推荐',
      desc: '仅解密白名单域名，平时上网不受影响',
      apply: {
        decryptMode: 'allowlist',
        autoSysproxy: true,
        captureLan: false,
        listenHost: '0.0.0.0',
        upstreamMode: bestUpstream,
        sslInsecure: true,
        throttlePreset: 'none',
      },
    },
    {
      id: 'lan_http',
      title: '内网 HTTP 联调',
      badge: '局域网',
      desc: '抓 172.16 / 192.168 / 10.* 内网，不碰 HTTPS',
      apply: {
        decryptMode: 'off',
        autoSysproxy: true,
        captureLan: true,
        listenHost: '0.0.0.0',
        upstreamMode: 'direct',
        sslInsecure: true,
        throttlePreset: 'none',
      },
    },
    {
      id: 'mobile_wifi',
      title: '手机 Wi-Fi 抓包',
      badge: '移动端',
      desc: '允许手机连入，不接管本机电脑代理',
      apply: {
        decryptMode: 'all',
        autoSysproxy: false,
        captureLan: false,
        listenHost: '0.0.0.0',
        upstreamMode: bestUpstream,
        sslInsecure: true,
        throttlePreset: 'none',
      },
    },
    {
      id: 'full_debug',
      title: '全量 HTTPS 排查',
      badge: '短时',
      desc: '解密全部 HTTPS 流量，适合快速定位问题',
      apply: {
        decryptMode: 'all',
        autoSysproxy: true,
        captureLan: false,
        listenHost: '0.0.0.0',
        upstreamMode: bestUpstream,
        sslInsecure: true,
        throttlePreset: 'none',
      },
    },
  ];
}

export default function ProxyConfigModal({ open, onClose, status, onSaved, onOpenCert }) {
  const [listenHost, setListenHost] = useState('0.0.0.0');
  const [port, setPort] = useState(8888);
  const [decryptMode, setDecryptMode] = useState('all');
  const [autoSysproxy, setAutoSysproxy] = useState(true);
  const [captureLan, setCaptureLan] = useState(false);
  const [upstreamMode, setUpstreamMode] = useState('auto');
  const [upstreamUrl, setUpstreamUrl] = useState('');
  const [sslInsecure, setSslInsecure] = useState(true);
  const [maxFlows, setMaxFlows] = useState(5000);
  const [throttlePreset, setThrottlePreset] = useState('none');
  const [ignoreHosts, setIgnoreHosts] = useState([]);
  const [allowHosts, setAllowHosts] = useState([]);
  const [hostDraft, setHostDraft] = useState('');
  const [allowDraft, setAllowDraft] = useState('');
  const [saving, setSaving] = useState(false);
  const initializedRef = useRef(false);

  const initialCfg = useMemo(() => status?.saved_config || status?.config || {}, [status]);

  // 仅在抽屉从关闭→打开时初始化一次表单；避免主页面 600ms 轮询刷新 status 时把用户刚改好的内容覆写回去
  useEffect(() => {
    if (!open) {
      initializedRef.current = false;
      return;
    }
    if (!status || initializedRef.current) return;
    initializedRef.current = true;
    const cfg = status.saved_config || status.config || {};
    setListenHost(cfg.listen_host || '0.0.0.0');
    setPort(Number(cfg.port || 8888));
    const dm = cfg.decrypt_mode || (cfg.https_decrypt === false ? 'off' : 'all');
    setDecryptMode(dm);
    setAutoSysproxy(cfg.auto_sysproxy !== false);
    setCaptureLan(!!cfg.capture_lan);
    setUpstreamMode(cfg.upstream_mode || 'auto');
    setUpstreamUrl(cfg.upstream_url || '');
    setSslInsecure(cfg.ssl_insecure !== false);
    setMaxFlows(Number(cfg.max_flows || 5000));
    setThrottlePreset(status.config?.throttle_preset || 'none');
    setIgnoreHosts(Array.isArray(cfg.ignore_hosts) ? [...cfg.ignore_hosts] : []);
    setAllowHosts(Array.isArray(cfg.allow_hosts) ? [...cfg.allow_hosts] : []);
    setHostDraft('');
    setAllowDraft('');
  }, [open, status]);

  // 自动判断本次改动是否需要重启代理（解密模式、白名单/透传域名、弱网、条数上限均支持热更新）
  const needsRestart = useMemo(() => {
    if (!status?.running) return false;
    return (
      listenHost !== (initialCfg.listen_host || '0.0.0.0')
      || Number(port || 8888) !== Number(initialCfg.port || 8888)
      || upstreamMode !== (initialCfg.upstream_mode || 'auto')
      || upstreamUrl.trim() !== String(initialCfg.upstream_url || '').trim()
      || sslInsecure !== (initialCfg.ssl_insecure !== false)
    );
  }, [status?.running, listenHost, port, upstreamMode, upstreamUrl, sslInsecure, initialCfg]);

  const addBypassHost = (raw) => {
    const val = String(raw ?? hostDraft).trim();
    if (!val) return;
    const parts = val.split(/[\s,;\n]+/).map((s) => s.trim()).filter(Boolean);
    if (!parts.length) return;
    setIgnoreHosts((prev) => {
      const next = [...prev];
      for (const p of parts) {
        if (!next.includes(p)) next.push(p);
      }
      return next;
    });
    if (raw === undefined) setHostDraft('');
  };

  const removeBypassHost = (item) => {
    setIgnoreHosts((prev) => prev.filter((x) => x !== item));
  };

  const addAllowHost = (raw) => {
    const val = String(raw ?? allowDraft).trim();
    if (!val) return;
    const parts = val.split(/[\s,;\n]+/).map((s) => s.trim()).filter(Boolean);
    if (!parts.length) return;
    setAllowHosts((prev) => {
      const next = [...prev];
      for (const p of parts) {
        if (!next.includes(p)) next.push(p);
      }
      return next;
    });
    if (raw === undefined) setAllowDraft('');
  };

  const removeAllowHost = (item) => {
    setAllowHosts((prev) => prev.filter((x) => x !== item));
  };

  const handleSave = async (restartAfter = false) => {
    setSaving(true);
    try {
      const mergedHosts = [...ignoreHosts];
      const pending = hostDraft.trim();
      if (pending && !mergedHosts.includes(pending)) {
        mergedHosts.push(pending);
      }
      const mergedAllow = [...allowHosts];
      const pendingAllow = allowDraft.trim();
      if (pendingAllow && !mergedAllow.includes(pendingAllow)) {
        mergedAllow.push(pendingAllow);
      }
      const payload = {
        listen_host: listenHost,
        port: Number(port || 8888),
        decrypt_mode: decryptMode,
        https_decrypt: decryptMode !== 'off',
        auto_sysproxy: autoSysproxy,
        capture_lan: captureLan,
        upstream_mode: upstreamMode,
        upstream_url: upstreamUrl.trim(),
        ssl_insecure: sslInsecure,
        max_flows: Number(maxFlows || 5000),
        throttle_preset: throttlePreset,
        ignore_hosts: mergedHosts,
        allow_hosts: mergedAllow,
      };
      await api('POST', '/api/proxy/config', payload);
      if (restartAfter && status?.running) {
        await api('POST', '/api/proxy/stop');
        await api('POST', '/api/proxy/start', payload);
        message.success('配置已保存并自动重启抓包代理');
      } else {
        message.success('配置已保存并即时生效');
      }
      onSaved?.();
      onClose?.();
    } catch (e) {
      message.error(e.message || '保存配置失败');
    } finally {
      setSaving(false);
    }
  };

  const certTrusted = !!status?.cert?.trusted;
  const throttlePresets = status?.throttle_presets || { none: { label: '不限速' } };
  const presets = useMemo(() => buildPresets(!!status?.tun_detected), [status?.tun_detected]);

  const activePresetId = useMemo(() => {
    const hit = presets.find((p) => {
      const a = p.apply;
      return (
        decryptMode === a.decryptMode
        && autoSysproxy === a.autoSysproxy
        && captureLan === a.captureLan
        && listenHost === a.listenHost
        && upstreamMode === a.upstreamMode
        && sslInsecure === a.sslInsecure
        && throttlePreset === a.throttlePreset
      );
    });
    return hit ? hit.id : '';
  }, [presets, decryptMode, autoSysproxy, captureLan, listenHost, upstreamMode, sslInsecure, throttlePreset]);

  const applyPreset = (preset) => {
    const a = preset.apply;
    setDecryptMode(a.decryptMode);
    setAutoSysproxy(a.autoSysproxy);
    setCaptureLan(a.captureLan);
    setListenHost(a.listenHost);
    setUpstreamMode(a.upstreamMode);
    setSslInsecure(a.sslInsecure);
    setThrottlePreset(a.throttlePreset);
    message.success(`已填入「${preset.title}」模板，确认后点击右下角保存即可`);
  };

  return (
    <Drawer
      open={open}
      onClose={onClose}
      title="抓包代理配置"
      width={520}
      styles={{ body: { padding: '14px 16px', display: 'flex', flexDirection: 'column', gap: 12 } }}
      footer={
        <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 8 }}>
          <span style={{ fontSize: 11.5, color: 'var(--text3)' }}>
            {needsRestart
              ? '端口 / 上游代理已变更，保存后需重启代理生效'
              : '弱网、透传域名、条数上限均支持热更新'}
          </span>
          <Space>
            <Button onClick={onClose}>取消</Button>
            {needsRestart ? (
              <>
                <Button loading={saving} onClick={() => handleSave(false)}>仅保存</Button>
                <Button type="primary" loading={saving} onClick={() => handleSave(true)}>
                  保存并重启生效
                </Button>
              </>
            ) : (
              <Button type="primary" loading={saving} onClick={() => handleSave(false)}>
                保存并生效
              </Button>
            )}
          </Space>
        </div>
      }
    >
      {/* 0. 常用场景模板（一键填入，新手直选） */}
      <div className="px-cfg-section">
        <div className="px-cfg-title">
          <span>常用场景模板</span>
          <span style={{ fontSize: 11, fontWeight: 400, color: 'var(--text3)' }}>
            点击一键套用（保留端口与域名名单）
          </span>
        </div>
        <div className="px-mode-grid two">
          {presets.map((p) => (
            <button
              key={p.id}
              type="button"
              className={`px-mode-card ${activePresetId === p.id ? 'active' : ''}`}
              onClick={() => applyPreset(p)}
            >
              <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 6 }}>
                <span className="px-mode-card-title">{p.title}</span>
                <Tag
                  color={activePresetId === p.id ? 'blue' : 'default'}
                  style={{ margin: 0, fontSize: 10, lineHeight: '16px', padding: '0 5px' }}
                >
                  {p.badge}
                </Tag>
              </div>
              <div className="px-mode-card-desc" style={{ marginTop: 4 }}>{p.desc}</div>
            </button>
          ))}
        </div>
      </div>

      {/* 1. 核心开关 */}
      <div className="px-cfg-section">
        <div className="px-cfg-title">
          <span>核心抓包选项</span>
          {onOpenCert && (
            <Button
              size="small"
              type="link"
              icon={certTrusted ? <CheckCircleOutlined /> : <WarningOutlined />}
              style={{ padding: 0, height: 'auto', color: certTrusted ? 'var(--green)' : 'var(--orange)' }}
              onClick={onOpenCert}
            >
              {certTrusted ? 'HTTPS 证书已信任 · 手机向导' : '配置 HTTPS 证书'}
            </Button>
          )}
        </div>

        <div>
          <div style={{ fontSize: 12, fontWeight: 500, color: 'var(--text2)', marginBottom: 6 }}>
            HTTPS 解密策略（即改即生效，无需重启）
          </div>
          <div className="px-mode-grid">
            {[
              { k: 'all', t: '全部解密', d: '解密所有 HTTPS（排除透传名单）' },
              { k: 'allowlist', t: '白名单解密', d: '仅解密指定域名，日常上网零干扰' },
              { k: 'off', t: '暂不解密', d: '全部原样透传，仅看明文 HTTP' },
            ].map((m) => (
              <button
                key={m.k}
                type="button"
                className={`px-mode-card ${decryptMode === m.k ? 'active' : ''}`}
                onClick={() => setDecryptMode(m.k)}
              >
                <div className="px-mode-card-title">{m.t}</div>
                <div className="px-mode-card-desc">{m.d}</div>
              </button>
            ))}
          </div>
        </div>

        <div className="px-cfg-row">
          <div className="px-cfg-row-info">
            <div className="px-cfg-row-label">启动时自动接管系统代理</div>
            <div className="px-cfg-row-desc">停止抓包或关闭日迹时自动无损还原原代理设置</div>
          </div>
          <Switch checked={autoSysproxy} onChange={setAutoSysproxy} />
        </div>

        <div className="px-cfg-row">
          <div className="px-cfg-row-info">
            <div className="px-cfg-row-label">抓取局域网地址（内网 IP）</div>
            <div className="px-cfg-row-desc">
              开启后移除 Windows 对 <code>10.* / 172.16-31.* / 192.168.*</code> 的绕过（如 <code>http://172.16.16.6</code>）；停止抓包时自动还原。建议配合「直连网络」使用
            </div>
          </div>
          <Switch checked={captureLan} onChange={setCaptureLan} />
        </div>

        <div className="px-cfg-row">
          <div className="px-cfg-row-info">
            <div className="px-cfg-row-label">允许目标自签名 / 过期证书</div>
            <div className="px-cfg-row-desc">开发测试环境、内网 IP 接口联调建议保持开启</div>
          </div>
          <Switch checked={sslInsecure} onChange={setSslInsecure} />
        </div>
      </div>

      {/* 2. 监听与上游代理 */}
      <div className="px-cfg-section">
        <div className="px-cfg-title">
          <span>监听端口与上游网络</span>
          {status?.effective_upstream && (
            <Tag color="blue" style={{ margin: 0, fontFamily: 'monospace', fontSize: 11 }}>
              当前上游 {status.effective_upstream}
            </Tag>
          )}
        </div>

        <div className="px-mode-grid two">
          <button
            type="button"
            className={`px-mode-card ${listenHost === '0.0.0.0' ? 'active' : ''}`}
            onClick={() => setListenHost('0.0.0.0')}
          >
            <div className="px-mode-card-title">局域网 + 本机</div>
            <div className="px-mode-card-desc">0.0.0.0 · 允许手机 Wi-Fi 连入</div>
          </button>
          <button
            type="button"
            className={`px-mode-card ${listenHost === '127.0.0.1' ? 'active' : ''}`}
            onClick={() => setListenHost('127.0.0.1')}
          >
            <div className="px-mode-card-title">仅本机访问</div>
            <div className="px-mode-card-desc">127.0.0.1 · 仅拦截当前电脑流量</div>
          </button>
        </div>

        <div className="px-cfg-row">
          <div className="px-cfg-row-info">
            <div className="px-cfg-row-label">监听端口</div>
            <div className="px-cfg-row-desc">
              默认 8888，若与其他工具冲突可直接修改
              {status?.suggested_port && status.suggested_port !== port && !status?.running && (
                <Button
                  size="small"
                  type="link"
                  style={{ padding: '0 6px', height: 'auto', fontSize: 11.5 }}
                  onClick={() => setPort(Number(status.suggested_port))}
                >
                  当前端口已占用 → 改用 :{status.suggested_port}
                </Button>
              )}
            </div>
          </div>
          <InputNumber
            min={1}
            max={65535}
            value={port}
            onChange={(v) => setPort(v || 8888)}
            style={{ width: 112 }}
          />
        </div>

        <div>
          <div style={{ fontSize: 12, fontWeight: 500, color: 'var(--text2)', marginBottom: 6 }}>
            上游代理串接（兼容 Clash / V2Ray）
          </div>
          <div className="px-mode-grid">
            {[
              { k: 'auto', t: '自动串接', d: '自动继承原系统代理' },
              { k: 'direct', t: '直连网络', d: status?.tun_detected ? '直接走 Clash TUN 分流' : '不经过上游代理' },
              { k: 'custom', t: '自定义', d: '手动指定代理地址' },
            ].map((m) => (
              <button
                key={m.k}
                type="button"
                className={`px-mode-card ${upstreamMode === m.k ? 'active' : ''}`}
                onClick={() => setUpstreamMode(m.k)}
              >
                <div className="px-mode-card-title">{m.t}</div>
                <div className="px-mode-card-desc">{m.d}</div>
              </button>
            ))}
          </div>
          {status?.tun_detected && (
            <div style={{ fontSize: 11.5, color: 'var(--text3)', marginTop: 6, lineHeight: 1.5 }}>
              检测到本机已开启 Clash TUN 模式：若「自动串接」访问海外 HTTPS 偏慢或偶发断开，可切换为「直连网络」（直接经 TUN 网卡分流，通常更稳更快）。
            </div>
          )}
          {upstreamMode === 'custom' && (
            <Input
              style={{ marginTop: 8 }}
              value={upstreamUrl}
              onChange={(e) => setUpstreamUrl(e.target.value)}
              placeholder="例如：http://127.0.0.1:7890"
            />
          )}
        </div>
      </div>

      {/* 3. 弱网模拟与内存上限 */}
      <div className="px-cfg-section">
        <div className="px-cfg-title">
          <span>弱网模拟与列表容量</span>
        </div>

        <div>
          <div style={{ fontSize: 12, color: 'var(--text3)', marginBottom: 6 }}>网速预设（即时生效）</div>
          <div className="px-tag-list">
            {Object.entries(throttlePresets).map(([k, v]) => (
              <button
                key={k}
                type="button"
                className={`px-tool-chip ${throttlePreset === k ? 'active' : ''}`}
                style={{ height: 28 }}
                onClick={() => setThrottlePreset(k)}
              >
                {v.label}
              </button>
            ))}
          </div>
        </div>

        <div className="px-cfg-row">
          <div className="px-cfg-row-info">
            <div className="px-cfg-row-label">最大保留条数</div>
            <div className="px-cfg-row-desc">超出时自动淘汰最早记录，长时间挂机不涨内存</div>
          </div>
          <Segmented
            size="small"
            value={[1000, 3000, 5000, 10000].includes(maxFlows) ? maxFlows : 5000}
            onChange={(v) => setMaxFlows(Number(v))}
            options={[
              { value: 1000, label: '1千' },
              { value: 3000, label: '3千' },
              { value: 5000, label: '5千' },
              { value: 10000, label: '1万' },
            ]}
          />
        </div>
      </div>

      {/* 4. HTTPS 解密白名单 / 透传域名管理 */}
      {decryptMode === 'allowlist' && (
        <div className="px-cfg-section">
          <div className="px-cfg-title">
            <span>
              <SafetyCertificateOutlined style={{ marginRight: 6 }} />
              仅解密以下域名（白名单）
            </span>
            <span style={{ fontSize: 11, fontWeight: 400, color: 'var(--text3)' }}>即改即生效</span>
          </div>
          <div className="px-cfg-row-desc" style={{ marginTop: -6 }}>
            只有匹配此列表的 HTTPS 域名会被解密抓包，其他所有网站均原样直通、绝不影响正常上网。也可以在抓包列表里对透传域名右键「解密此域名」。
          </div>

          <Space.Compact style={{ width: '100%' }}>
            <Input
              size="small"
              value={allowDraft}
              onChange={(e) => setAllowDraft(e.target.value)}
              onPressEnter={() => addAllowHost()}
              placeholder="输入要抓包的域名回车添加，如 api.example.com 或 *.mycorp.com"
            />
            <Button size="small" type="primary" icon={<PlusOutlined />} onClick={() => addAllowHost()}>
              添加
            </Button>
          </Space.Compact>

          <div className="px-tag-list">
            {allowHosts.length > 0 ? allowHosts.map((h) => (
              <Tag
                key={h}
                color="blue"
                closable
                onClose={() => removeAllowHost(h)}
                style={{ margin: 0, fontFamily: 'monospace', fontSize: 12, padding: '2px 8px' }}
              >
                {h}
              </Tag>
            )) : (
              <span style={{ fontSize: 12, color: 'var(--text3)' }}>暂未添加白名单域名（当前全部 HTTPS 均原样透传）</span>
            )}
          </div>
        </div>
      )}

      <div className="px-cfg-section">
        <div className="px-cfg-title">
          <span>
            <SafetyCertificateOutlined style={{ marginRight: 6 }} />
            HTTPS 透传域名（不解密直通）
          </span>
          <span style={{ fontSize: 11, fontWeight: 400, color: 'var(--text3)' }}>即改即生效</span>
        </div>
        <div className="px-cfg-row-desc" style={{ marginTop: -6 }}>
          遇到证书锁定 App、银行网站或特殊 TLS 站点报错时，直接输入域名（支持 <code>*</code> 通配符，如 <code>*.apple.com</code>）回车添加即可。
        </div>

        <Space.Compact style={{ width: '100%' }}>
          <Input
            size="small"
            value={hostDraft}
            onChange={(e) => setHostDraft(e.target.value)}
            onPressEnter={() => addBypassHost()}
            placeholder="输入域名回车添加，如 ltyj-ai3d.com 或 *.apple.com"
          />
          <Button size="small" type="primary" icon={<PlusOutlined />} onClick={() => addBypassHost()}>
            添加
          </Button>
        </Space.Compact>

        <div className="px-tag-list">
          {ignoreHosts.length > 0 ? ignoreHosts.map((h) => (
            <Tag
              key={h}
              closable
              onClose={() => removeBypassHost(h)}
              style={{ margin: 0, fontFamily: 'monospace', fontSize: 12, padding: '2px 8px' }}
            >
              {h}
            </Tag>
          )) : (
            <span style={{ fontSize: 12, color: 'var(--text3)' }}>暂无透传域名</span>
          )}
        </div>

        <div style={{ display: 'flex', alignItems: 'center', gap: 6, flexWrap: 'wrap' }}>
          <span style={{ fontSize: 11, color: 'var(--text3)' }}>常用一键添加：</span>
          {COMMON_BYPASS_TEMPLATES.map((tpl) => (
            <button
              key={tpl}
              type="button"
              className="px-pill"
              style={{ fontSize: 11, height: 22, padding: '0 7px', border: '1px dashed var(--border)' }}
              onClick={() => addBypassHost(tpl)}
            >
              + {tpl}
            </button>
          ))}
        </div>
      </div>
    </Drawer>
  );
}
