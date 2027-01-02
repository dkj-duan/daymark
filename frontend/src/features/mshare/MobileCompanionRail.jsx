import React, { useCallback, useEffect, useState } from 'react';
import { App as AntApp, Button, Input, Popconfirm, Switch, Tooltip } from 'antd';
import {
  AndroidOutlined, CheckOutlined, CloseOutlined, ControlOutlined,
  DeleteOutlined, FolderOpenOutlined, KeyOutlined, LinkOutlined,
  PlusOutlined, QrcodeOutlined, ReloadOutlined, RobotOutlined, ThunderboltOutlined,
} from '@ant-design/icons';
import { api } from '../../lib/api.js';
import { usePageInitialLoads } from '../../components/PagePreparation.jsx';

const fmtShortTime = (ts) => {
  if (!ts) return '尚未连接';
  const d = new Date(Number(ts));
  const p = (x) => String(x).padStart(2, '0');
  return `${p(d.getMonth() + 1)}-${p(d.getDate())} ${p(d.getHours())}:${p(d.getMinutes())}`;
};

const fmtRemain = (sec) => {
  const s = Math.max(0, Math.round(sec));
  const p = (x) => String(x).padStart(2, '0');
  return `${p(Math.floor(s / 60))}:${p(s % 60)}`;
};

/** 手机伴侣（原生 Android App）永久配对与设备权限管理面板。 */
export default function MobileCompanionRail({ activeIp }) {
  const { message } = AntApp.useApp();
  const [st, setSt] = useState(null);
  const [busy, setBusy] = useState(false);
  const [pairBusy, setPairBusy] = useState(false);
  const [rootInput, setRootInput] = useState('');
  const [rootBusy, setRootBusy] = useState(false);
  const [now, setNow] = useState(Date.now());

  const load = useCallback(async () => {
    try {
      const d = await api('GET', '/api/mobile/status');
      setSt(d);
    } catch { /* 服务未就绪 */ }
  }, []);

  usePageInitialLoads(load);

  useEffect(() => {
    if (!st?.pairing) return undefined;
    const poll = setInterval(load, 2500);
    const tick = setInterval(() => setNow(Date.now()), 1000);
    return () => {
      clearInterval(poll);
      clearInterval(tick);
    };
  }, [st?.pairing, load]);

  const toggleService = async (enabled) => {
    setBusy(true);
    try {
      const d = await api('POST', '/api/mobile/service', {
        enabled,
        ...(activeIp ? { ip: activeIp } : {}),
      });
      setSt(d);
      message.success(enabled ? `伴侣服务已启动（端口 ${d.port}）` : '伴侣服务已关闭');
    } catch (e) {
      message.error(e.message || '切换伴侣服务失败');
    } finally {
      setBusy(false);
    }
  };

  const startPair = async () => {
    setPairBusy(true);
    try {
      await api('POST', '/api/mobile/pair/start', {
        ...(activeIp ? { ip: activeIp } : {}),
      });
      await load();
      message.success('配对码已生成，3 分钟内有效');
    } catch (e) {
      message.error(e.message || '生成配对码失败');
    } finally {
      setPairBusy(false);
    }
  };

  const cancelPair = async () => {
    try {
      await api('POST', '/api/mobile/pair/cancel', {});
      await load();
    } catch (e) {
      message.error(e.message || '取消配对失败');
    }
  };

  const togglePerm = async (dev, key, allow, label) => {
    try {
      await api('POST', `/api/mobile/devices/${encodeURIComponent(dev.device_id)}/permissions`, {
        [key]: allow,
      });
      await load();
      message.success(allow ? `已允许「${dev.name}」使用${label}` : `已关闭「${dev.name}」的${label}权限`);
    } catch (e) {
      message.error(e.message || '更新权限失败');
    }
  };

  const revokeDevice = async (dev) => {
    try {
      await api('DELETE', `/api/mobile/devices/${encodeURIComponent(dev.device_id)}`);
      await load();
      message.success(`已撤销设备「${dev.name}」`);
    } catch (e) {
      message.error(e.message || '撤销失败');
    }
  };

  const addBrowseRoot = async (path, name = '') => {
    const clean = String(path || '').trim();
    if (!clean) return;
    setRootBusy(true);
    try {
      const d = await api('POST', '/api/mobile/browse-roots', { action: 'add', path: clean, name });
      setSt(d);
      setRootInput('');
      message.success(`已授权只读目录：${name || clean}`);
    } catch (e) {
      message.error(e.message || '添加授权目录失败');
    } finally {
      setRootBusy(false);
    }
  };

  const removeBrowseRoot = async (path) => {
    setRootBusy(true);
    try {
      const d = await api('POST', '/api/mobile/browse-roots', { action: 'remove', path });
      setSt(d);
      message.success('已移除授权目录');
    } catch (e) {
      message.error(e.message || '移除失败');
    } finally {
      setRootBusy(false);
    }
  };

  const pairing = st?.pairing || null;
  const remainSec = pairing ? Math.max(0, Math.round((pairing.expires_at * 1000 - now) / 1000)) : 0;
  const devices = st?.devices || [];
  const browseRoots = st?.browse_roots || [];
  const suggestedRoots = (st?.suggested_roots || []).filter(
    (cand) => !browseRoots.some((r) => r.path.toLowerCase() === cand.path.toLowerCase()),
  );

  return (
    <div className="ms-app-rail ms-scroll">
      <div className="ms-app-svc">
        <div className="ms-app-svc-info">
          <div className="ms-app-svc-t">
            <AndroidOutlined />
            <span>伴侣常驻服务</span>
          </div>
          <div className="ms-app-svc-sub">
            {st?.running
              ? `端口 ${st.port} · UDP ${st.discovery_port} 自动发现`
              : '开启后支持原生 App 免扫码自动重连'}
          </div>
        </div>
        <Switch
          size="small"
          loading={busy}
          checked={!!st?.running}
          onChange={toggleService}
        />
      </div>

      {pairing && remainSec > 0 ? (
        <div className="ms-pair-active">
          <div className="ms-qr-stage">
            <div className="ms-qr-plate compact">
              {pairing.qr ? (
                <img className="ms-qr-img" src={`data:image/png;base64,${pairing.qr}`} alt="日迹伴侣 App 配对二维码" />
              ) : (
                <div className="ms-qr-fallback">
                  <QrcodeOutlined />
                  <span>请使用下方 6 位配对码</span>
                </div>
              )}
            </div>
            <div className="ms-code-badge" title="可在 App 手动输入此 6 位配对码">
              <span className="k">配对码</span>
              <b>{pairing.code.slice(0, 3)} {pairing.code.slice(3)}</b>
              <span className="t">{fmtRemain(remainSec)}</span>
            </div>
            <div className="ms-qr-caption">
              在「日迹伴侣」App 中扫码，或输入 {pairing.host}:{pairing.port}
            </div>
          </div>
          <div className="ms-pair-actions">
            <Button size="small" icon={<ReloadOutlined />} loading={pairBusy} onClick={startPair}>
              刷新配对码
            </Button>
            <Button size="small" type="text" icon={<CloseOutlined />} onClick={cancelPair}>
              取消
            </Button>
          </div>
        </div>
      ) : (
        <div className="ms-app-cta">
          <Button
            type="primary"
            block
            icon={<QrcodeOutlined />}
            loading={pairBusy}
            onClick={startPair}
          >
            添加手机设备（永久配对）
          </Button>
          <div className="ms-app-hint">
            支持系统分享直达、双向文件、拍照 OCR、待办收件箱与离线补同步
          </div>
        </div>
      )}

      <div className="ms-dev-section">
        <div className="ms-dev-head">
          <span>已配对设备（{devices.length}）</span>
          <Button size="small" type="text" icon={<ReloadOutlined />} onClick={load} />
        </div>
        {devices.length > 0 ? (
          <div className="ms-dev-list">
            {devices.map((dev) => (
              <div key={dev.device_id} className="ms-dev-card">
                <div className="ms-dev-top">
                  <div className="ms-dev-name">
                    <LinkOutlined />
                    <span title={dev.model || dev.name}>{dev.name}</span>
                  </div>
                  <Popconfirm
                    title={`撤销「${dev.name}」的访问权限？`}
                    description="撤销后该手机需重新扫码配对"
                    okText="撤销"
                    cancelText="取消"
                    okButtonProps={{ danger: true }}
                    onConfirm={() => revokeDevice(dev)}
                  >
                    <Button size="small" type="text" danger icon={<DeleteOutlined />} />
                  </Popconfirm>
                </div>
                <div className="ms-dev-meta">
                  <span>{dev.last_ip || '等待连接'}</span>
                  <span>·</span>
                  <span>{fmtShortTime(dev.last_seen_at)}</span>
                </div>
                <div className="ms-dev-perm">
                  <Tooltip title="允许该手机执行锁屏、熄屏、音量、快捷键、画面预览与媒体播放控制">
                    <span className="ms-dev-perm-k">
                      <ControlOutlined />
                      <span>允许电脑遥控</span>
                    </span>
                  </Tooltip>
                  <Switch
                    size="small"
                    checked={!!dev.permissions?.remote}
                    onChange={(v) => togglePerm(dev, 'remote', v, '电脑遥控')}
                  />
                </div>
                <div className="ms-dev-perm">
                  <Tooltip title="允许该手机复用电脑端 AI 模型与本地 12 源知识库进行问答">
                    <span className="ms-dev-perm-k">
                      <RobotOutlined />
                      <span>允许 AI 知识库问答</span>
                    </span>
                  </Tooltip>
                  <Switch
                    size="small"
                    checked={dev.permissions?.ai !== false}
                    onChange={(v) => togglePerm(dev, 'ai', v, 'AI 知识库问答')}
                  />
                </div>
                <div className="ms-dev-perm">
                  <Tooltip title="允许该手机查看并手动触发电脑端自动化编排任务">
                    <span className="ms-dev-perm-k">
                      <ThunderboltOutlined />
                      <span>允许自动化遥控</span>
                    </span>
                  </Tooltip>
                  <Switch
                    size="small"
                    checked={!!dev.permissions?.auto}
                    onChange={(v) => togglePerm(dev, 'auto', v, '自动化任务遥控')}
                  />
                </div>
                <div className="ms-dev-perm">
                  <Tooltip title="允许该手机只读浏览下方白名单目录并按需拉取单文件（绝不暴露系统或私钥目录）">
                    <span className="ms-dev-perm-k">
                      <FolderOpenOutlined />
                      <span>允许目录只读浏览</span>
                    </span>
                  </Tooltip>
                  <Switch
                    size="small"
                    checked={!!dev.permissions?.browse}
                    onChange={(v) => togglePerm(dev, 'browse', v, '授权目录只读浏览')}
                  />
                </div>
                <div className="ms-dev-perm">
                  <Tooltip title="双闸门保护：需同时满足电脑密码库已解锁 + 手机指纹验证通过，仅返回 6 位动态码且不露密码明文">
                    <span className="ms-dev-perm-k">
                      <KeyOutlined />
                      <span>允许指纹查 2FA</span>
                    </span>
                  </Tooltip>
                  <Switch
                    size="small"
                    checked={!!dev.permissions?.totp}
                    onChange={(v) => togglePerm(dev, 'totp', v, '指纹查 2FA 动态码')}
                  />
                </div>
              </div>
            ))}
          </div>
        ) : (
          <div className="ms-dev-empty">
            <CheckOutlined />
            <span>暂无已配对手机，点击上方按钮生成配对码</span>
          </div>
        )}
      </div>

      {/* M19：授权手机只读浏览的白名单目录 */}
      <div className="ms-dev-section" style={{ marginTop: 12 }}>
        <div className="ms-dev-head">
          <span>只读浏览白名单目录（{browseRoots.length}）</span>
        </div>
        {browseRoots.length > 0 && (
          <div className="ms-dev-list" style={{ marginBottom: 8 }}>
            {browseRoots.map((r) => (
              <div key={r.path} className="ms-dev-card" style={{ padding: '8px 10px' }}>
                <div className="ms-dev-top">
                  <div className="ms-dev-name" title={r.path}>
                    <FolderOpenOutlined />
                    <span>{r.name}</span>
                  </div>
                  <Button
                    size="small"
                    type="text"
                    danger
                    loading={rootBusy}
                    icon={<DeleteOutlined />}
                    onClick={() => removeBrowseRoot(r.path)}
                  />
                </div>
                <div className="ms-dev-meta" style={{ fontSize: 11, opacity: 0.72 }}>
                  <span>{r.path}</span>
                </div>
              </div>
            ))}
          </div>
        )}
        {suggestedRoots.length > 0 && (
          <div style={{ display: 'flex', flexWrap: 'wrap', gap: 6, marginBottom: 8 }}>
            {suggestedRoots.map((cand) => (
              <Button
                key={cand.path}
                size="small"
                icon={<PlusOutlined />}
                loading={rootBusy}
                onClick={() => addBrowseRoot(cand.path, cand.name)}
              >
                授权「{cand.name}」
              </Button>
            ))}
          </div>
        )}
        <div style={{ display: 'flex', gap: 6 }}>
          <Input
            size="small"
            placeholder="输入本机文件夹路径，如 D:\Docs"
            value={rootInput}
            onChange={(e) => setRootInput(e.target.value)}
            onPressEnter={() => addBrowseRoot(rootInput)}
          />
          <Button
            size="small"
            type="primary"
            loading={rootBusy}
            disabled={!rootInput.trim()}
            onClick={() => addBrowseRoot(rootInput)}
          >
            添加
          </Button>
        </div>
      </div>
    </div>
  );
}
