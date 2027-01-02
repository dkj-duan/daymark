import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { usePageInitialLoads } from '../components/PagePreparation.jsx';
import { App as AntApp, Button, Input, Popconfirm, Select, Space, Tooltip } from 'antd';
import {
  AppstoreOutlined, CheckOutlined, ClearOutlined, CloseOutlined, CopyOutlined,
  DeleteOutlined, EyeOutlined, FileAddOutlined, FileImageOutlined, FileOutlined,
  FileTextOutlined, FolderOpenOutlined, InboxOutlined, LeftOutlined, MobileOutlined,
  PlusOutlined, QrcodeOutlined, ReloadOutlined, RightOutlined, SafetyOutlined,
  SendOutlined, UnorderedListOutlined, VideoCameraOutlined, WifiOutlined,
} from '@ant-design/icons';
import { api } from '../lib/api.js';
import PageHead from '../components/PageHead.jsx';
import MobileCompanionRail from '../features/mshare/MobileCompanionRail.jsx';
import '../styles/mshare.css';

const DURATIONS = [
  { minutes: 30, label: '30 分钟' },
  { minutes: 120, label: '2 小时' },
  { minutes: 360, label: '6 小时' },
];

const fmtSize = (n) => {
  if (n == null) return '';
  if (n < 1024) return `${n} B`;
  if (n < 1024 * 1024) return `${(n / 1024).toFixed(1)} KB`;
  if (n < 1024 * 1024 * 1024) return `${(n / 1024 / 1024).toFixed(1)} MB`;
  return `${(n / 1024 / 1024 / 1024).toFixed(2)} GB`;
};

const fmtTime = (ts) => {
  const d = new Date(Number(ts) || 0);
  const p = (x) => String(x).padStart(2, '0');
  return `${p(d.getMonth() + 1)}-${p(d.getDate())} ${p(d.getHours())}:${p(d.getMinutes())}`;
};

const fmtDur = (sec) => {
  const s = Math.max(0, Math.round(sec));
  const p = (x) => String(x).padStart(2, '0');
  const h = Math.floor(s / 3600);
  const m = Math.floor((s % 3600) / 60);
  return h > 0 ? `${p(h)}:${p(m)}:${p(s % 60)}` : `${p(m)}:${p(s % 60)}`;
};

const fileSrc = (path) => `/api/videos/file?path=${encodeURIComponent(path)}`;
const IMAGE_EXTS = ['.png', '.jpg', '.jpeg', '.webp', '.gif', '.bmp', '.avif', '.heic'];
const VIDEO_EXTS = ['.mp4', '.webm', '.mov', '.m4v', '.mkv'];
const fileKind = (name) => {
  const ext = String(name || '').toLowerCase().replace(/^.*(?=\.[^.]+$)/, '');
  if (IMAGE_EXTS.includes(ext)) return 'image';
  if (VIDEO_EXTS.includes(ext)) return 'video';
  return 'doc';
};

/** 工具箱 · 手机传文件（局域网伴侣）：
 *  左侧配对控制站（智能避开 Clash TUN / 多网卡切换 / 防火墙放行 / 续期）
 *  右侧全高三视图工作台（手机传来 / 发给手机 / 快发文字）+ 键盘可切预览灯箱。 */
export default function MSharePage() {
  const { message } = AntApp.useApp();
  const [st, setSt] = useState(null);
  const [qr, setQr] = useState('');
  const [durationMin, setDurationMin] = useState(120);
  const [selectedIp, setSelectedIp] = useState('');
  const [starting, setStarting] = useState(false);
  const [busy, setBusy] = useState(false);
  const [fwBusy, setFwBusy] = useState(false);
  const [copiedUrl, setCopiedUrl] = useState(false);
  const [sessionTotal, setSessionTotal] = useState(7200);
  const [now, setNow] = useState(Date.now());
  const [railMode, setRailMode] = useState('app'); // 'app' | 'web'

  // 右侧工作台状态
  const [tab, setTab] = useState('recv'); // 'recv' | 'share' | 'text'
  const [recvFilter, setRecvFilter] = useState('all'); // 'all' | 'image' | 'video' | 'doc'
  const [recvQuery, setRecvQuery] = useState('');
  const [viewMode, setViewMode] = useState('list'); // 'list' | 'grid'
  const [preview, setPreview] = useState(null);
  const [pushText, setPushText] = useState('');
  const [pushing, setPushing] = useState(false);
  const [sentTexts, setSentTexts] = useState([]);

  const timerRef = useRef(null);
  const copyTimerRef = useRef(null);

  const load = useCallback(async () => {
    try {
      const d = await api('GET', '/api/lan/status');
      setSt(d);
      setQr(d.qr || '');
      if (d.host_ip) {
        setSelectedIp((prev) => prev || d.host_ip);
      }
    } catch { /* 服务未就绪 */ }
  }, []);

  usePageInitialLoads(load);

  const stopTimer = () => {
    if (timerRef.current) {
      clearInterval(timerRef.current);
      timerRef.current = null;
    }
  };

  useEffect(() => {
    stopTimer();
    if (st?.running) timerRef.current = setInterval(load, 3000);
    return stopTimer;
  }, [st?.running, load]);

  useEffect(() => {
    if (!st?.running) return undefined;
    const t = setInterval(() => setNow(Date.now()), 1000);
    return () => clearInterval(t);
  }, [st?.running]);

  useEffect(() => () => {
    if (copyTimerRef.current) clearTimeout(copyTimerRef.current);
  }, []);

  const start = async () => {
    setStarting(true);
    try {
      const d = await api('POST', '/api/lan/start', {
        minutes: durationMin,
        ...(selectedIp ? { ip: selectedIp } : {}),
      });
      setSessionTotal(durationMin * 60);
      setQr(d.qr || '');
      if (d.host_ip) setSelectedIp(d.host_ip);
      message.success('会话已开启，手机扫码即可连接');
      await load();
    } catch (e) {
      message.error(e.message || '开启失败');
    } finally {
      setStarting(false);
    }
  };

  const stop = async () => {
    setBusy(true);
    try {
      await api('POST', '/api/lan/stop', {});
      setQr('');
      message.info('会话已关闭');
      await load();
    } catch (e) {
      message.error(e.message);
    } finally {
      setBusy(false);
    }
  };

  const extendSession = async () => {
    setBusy(true);
    try {
      const d = await api('POST', '/api/lan/extend', { minutes: 60 });
      setSessionTotal((prev) => Math.max(prev, d.remaining_sec || 3600));
      setSt((prev) => (prev ? { ...prev, expires_at: d.expires_at, remaining_sec: d.remaining_sec } : prev));
      message.success('已续期 1 小时，手机无需重新扫码');
    } catch (e) {
      message.error(e.message || '续期失败');
    } finally {
      setBusy(false);
    }
  };

  const switchHostIp = async (ip) => {
    setSelectedIp(ip);
    try {
      const d = await api('POST', '/api/lan/host', { ip });
      if (d.qr !== undefined && st?.running) setQr(d.qr || '');
      setSt((prev) => (prev ? {
        ...prev,
        host_ip: d.host_ip,
        url: d.url || prev.url,
        qr: d.qr || prev.qr,
      } : prev));
      if (st?.running) message.success(`已切换到 ${d.host_ip} 并更新二维码`);
    } catch (e) {
      message.error(e.message || '切换网卡 IP 失败');
    }
  };

  const allowFirewall = async () => {
    setFwBusy(true);
    try {
      const d = await api('POST', '/api/lan/firewall-allow', {});
      if (d.ok) {
        message.success('已请求添加 Windows 防火墙入站放行规则（无需修改公用网络）');
      } else {
        message.warning(d.error || '未完成防火墙放行');
      }
    } catch (e) {
      message.error(e.message || '请求防火墙放行失败');
    } finally {
      setFwBusy(false);
    }
  };

  const addShared = async () => {
    const bridge = window.pywebview?.api?.pick_any_files;
    if (!bridge) { message.info('选择本机文件需在桌面端使用'); return; }
    const picked = await bridge();
    if (!picked?.length) return;
    try {
      const d = await api('POST', '/api/lan/shared/add', { paths: picked });
      setSt((prev) => ({ ...(prev || {}), shared: d.shared }));
      setTab('share');
      message.success(`已添加 ${picked.length} 个文件到手机可下载清单`);
    } catch (e) {
      message.error(e.message);
    }
  };

  const removeShared = async (index) => {
    try {
      const d = await api('POST', '/api/lan/shared/remove', { index });
      setSt((prev) => ({ ...(prev || {}), shared: d.shared }));
    } catch (e) {
      message.error(e.message);
    }
  };

  const clearShared = async () => {
    try {
      const d = await api('POST', '/api/lan/shared/clear', {});
      setSt((prev) => ({ ...(prev || {}), shared: d.shared }));
      message.success('已清空共享清单');
    } catch (e) {
      message.error(e.message);
    }
  };

  const openPath = async (p) => {
    const apiObj = window.pywebview?.api;
    if (apiObj?.open_path) await apiObj.open_path(p);
    else message.info(p);
  };

  const deleteReceived = async (f) => {
    try {
      const d = await api('POST', '/api/lan/received/delete', { path: f.path });
      setSt((prev) => ({ ...(prev || {}), received: d.received }));
      setPreview((p) => (p && p.path === f.path ? null : p));
      message.success('已删除');
    } catch (e) {
      message.error(e.message || '删除失败');
    }
  };

  const saveToInbox = async (f) => {
    try {
      await api('POST', '/api/inbox', {
        source: 'mshare',
        title: `[手机传输] ${f.name}`.slice(0, 100),
        text: `文件名：${f.name}\n大小：${fmtSize(f.size)}\n路径：${f.path}`,
        source_ref: String(f.path || ''),
      });
      message.success('已存入统一收件箱');
    } catch (e) {
      message.error(e.message || '存入收件箱失败');
    }
  };

  const sendTextToPhone = async () => {
    const text = pushText.trim();
    if (!text) return;
    setPushing(true);
    try {
      await api('POST', '/api/lan/clipboard/push', { text });
      setPushText('');
      setSentTexts((prev) => [{ id: Date.now(), text, ts: Date.now() }, ...prev].slice(0, 12));
      message.success('已推送到剪贴板，手机端「文字剪贴板」即可一键复制');
    } catch (e) {
      message.error(e.message || '发送失败');
    } finally {
      setPushing(false);
    }
  };

  const copyUrl = async () => {
    if (!st?.url) return;
    try {
      await navigator.clipboard.writeText(st.url);
      setCopiedUrl(true);
      clearTimeout(copyTimerRef.current);
      copyTimerRef.current = setTimeout(() => setCopiedUrl(false), 1600);
      message.success('链接已复制');
    } catch {
      message.warning('复制失败，请手动选中');
    }
  };

  const running = !!st?.running;
  const remainSec = running
    ? Math.max(0, Math.round(((st?.expires_at || 0) * 1000 - now) / 1000))
    : 0;
  const frac = running
    ? Math.max(0, Math.min(1, remainSec / (sessionTotal || 7200)))
    : 0;
  const shared = useMemo(() => st?.shared || [], [st]);
  const received = useMemo(() => st?.received || [], [st]);
  const lanIps = useMemo(() => st?.lan_ips || [], [st]);
  const activeIp = st?.host_ip || selectedIp || st?.lan_ip || '';
  const activeAdapter = useMemo(
    () => lanIps.find((item) => item.ip === activeIp) || lanIps[0] || null,
    [lanIps, activeIp],
  );

  const filteredReceived = useMemo(() => {
    const q = recvQuery.trim().toLowerCase();
    return received.filter((f) => {
      if (recvFilter !== 'all' && fileKind(f.name) !== recvFilter) return false;
      if (q && !String(f.name || '').toLowerCase().includes(q)) return false;
      return true;
    });
  }, [received, recvFilter, recvQuery]);

  const previewableList = useMemo(
    () => filteredReceived.filter((f) => {
      const k = fileKind(f.name);
      return k === 'image' || k === 'video';
    }),
    [filteredReceived],
  );

  const openPreview = useCallback((f) => {
    const kind = fileKind(f.name);
    if (kind === 'doc') {
      openPath(f.path);
      return;
    }
    setPreview({ path: f.path, kind, name: f.name });
  }, []); // eslint-disable-line react-hooks/exhaustive-deps

  const stepPreview = useCallback((delta) => {
    if (!preview || previewableList.length <= 1) return;
    const idx = previewableList.findIndex((x) => x.path === preview.path);
    if (idx < 0) return;
    const next = previewableList[(idx + delta + previewableList.length) % previewableList.length];
    if (next) setPreview({ path: next.path, kind: fileKind(next.name), name: next.name });
  }, [preview, previewableList]);

  useEffect(() => {
    if (!preview) return undefined;
    const onKey = (e) => {
      if (e.key === 'Escape') setPreview(null);
      else if (e.key === 'ArrowLeft') stepPreview(-1);
      else if (e.key === 'ArrowRight') stepPreview(1);
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [preview, stepPreview]);

  const previewIdx = preview ? previewableList.findIndex((x) => x.path === preview.path) : -1;

  return (
    <div className="page ms-screen">
      <PageHead
        icon={<MobileOutlined />}
        title="手机传文件"
        sub="局域网扫码直连 · 文件与剪贴板双向同步，不经云端"
        stats={(
          <span className={`ms-pill${running ? ' on' : ''}`}>
            <i className="dot" />
            {running ? `在线 · ${fmtDur(remainSec)}` : '未开启'}
          </span>
        )}
        acts={running ? (
          <Space size={8}>
            <Button size="middle" icon={<PlusOutlined />} loading={busy} onClick={extendSession}>
              续期 1 小时
            </Button>
            <Button danger loading={busy} onClick={stop} icon={<CloseOutlined />}>
              关闭会话
            </Button>
          </Space>
        ) : (
          <Button type="primary" loading={starting} onClick={start} icon={<WifiOutlined />}>
            开启扫码会话
          </Button>
        )}
      />

      <div className="ms-workbench">
        {/* 左侧：配对与网络诊断台（支持原生 App 永久配对 & 临时网页扫码） */}
        <aside className="ms-rail">
          <div className="ms-rail-mode" role="tablist" aria-label="连接模式">
            <button
              type="button"
              role="tab"
              aria-selected={railMode === 'app'}
              className={`ms-mode-btn${railMode === 'app' ? ' on' : ''}`}
              onClick={() => setRailMode('app')}
            >
              App 永久配对
            </button>
            <button
              type="button"
              role="tab"
              aria-selected={railMode === 'web'}
              className={`ms-mode-btn${railMode === 'web' ? ' on' : ''}`}
              onClick={() => setRailMode('web')}
            >
              网页免装扫码
            </button>
          </div>

          {railMode === 'app' ? (
            <MobileCompanionRail activeIp={activeIp} />
          ) : running ? (
            <div className="ms-pair-active">
              <div className="ms-qr-stage">
                <div className="ms-qr-plate">
                  {qr ? (
                    <img className="ms-qr-img" src={`data:image/png;base64,${qr}`} alt="手机扫码连接二维码" />
                  ) : (
                    <div className="ms-qr-fallback">
                      <QrcodeOutlined />
                      <span>二维码组件未安装，请用下方链接</span>
                    </div>
                  )}
                </div>
                <div className="ms-qr-caption">用手机相机或浏览器扫码直达</div>
              </div>

              <div className="ms-url-box">
                <span className="ms-url-text" title={st?.url}>{st?.url}</span>
                <button
                  type="button"
                  className={`ms-copy-btn${copiedUrl ? ' ok' : ''}`}
                  onClick={copyUrl}
                >
                  {copiedUrl ? <CheckOutlined /> : <CopyOutlined />}
                  <span>{copiedUrl ? '已复制' : '复制'}</span>
                </button>
              </div>

              <div className="ms-life">
                <div className="ms-life-head">
                  <span>会话剩余时长</span>
                  <b>{fmtDur(remainSec)}</b>
                </div>
                <div className="ms-life-track">
                  <i style={{ width: `${Math.round(frac * 100)}%` }} />
                </div>
              </div>
            </div>
          ) : (
            <div className="ms-pair-idle">
              <div className="ms-idle-icon" aria-hidden="true">
                <QrcodeOutlined />
              </div>
              <div className="ms-idle-title">扫码建立局域网连接</div>
              <p className="ms-idle-desc">
                手机与电脑在同一路由器下即可互通，支持有线电脑配无线手机，原图与大文件直传不限大小。
              </p>
              <div className="ms-dur-group" role="radiogroup" aria-label="会话时长">
                {DURATIONS.map((opt) => (
                  <button
                    key={opt.minutes}
                    type="button"
                    className={`ms-dur-btn${durationMin === opt.minutes ? ' on' : ''}`}
                    onClick={() => setDurationMin(opt.minutes)}
                  >
                    {opt.label}
                  </button>
                ))}
              </div>
              <Button
                type="primary"
                block
                size="large"
                loading={starting}
                icon={<WifiOutlined />}
                onClick={start}
              >
                开启会话
              </Button>
            </div>
          )}

          {/* 网络与防火墙区 */}
          <div className="ms-net-box">
            <div className="ms-net-row">
              <span className="ms-net-k">访问地址</span>
              {lanIps.length > 1 ? (
                <Select
                  size="small"
                  className="ms-ip-select"
                  value={activeIp}
                  onChange={switchHostIp}
                  options={lanIps.map((item) => ({
                    value: item.ip,
                    label: `${item.name} · ${item.ip}${item.virtual ? ' (虚拟)' : ''}`,
                  }))}
                />
              ) : (
                <span className="ms-net-v">
                  {activeAdapter ? `${activeAdapter.name} · ` : ''}{activeIp || '检测中…'}
                </span>
              )}
            </div>

            {st?.tun_detected && (
              <div className="ms-tun-note">
                <CheckOutlined />
                <span>
                  已自动避开 {(st.tun_names || ['TUN']).join(' / ')} 虚拟网卡，开着代理也能直连
                </span>
              </div>
            )}

            <div className="ms-fw-row">
              <span className="ms-fw-tip">公用网络下扫码打不开？</span>
              <Tooltip title="弹出系统授权窗，为当前程序添加入站放行规则（无需把网络改为专用）">
                <Button
                  size="small"
                  icon={<SafetyOutlined />}
                  loading={fwBusy}
                  onClick={allowFirewall}
                >
                  放行防火墙
                </Button>
              </Tooltip>
            </div>
          </div>
        </aside>

        {/* 右侧：全高三视图传输工作台 */}
        <section className="ms-stage">
          <div className="ms-stage-head">
            <div className="ms-tabs" role="tablist" aria-label="传输视图">
              <button
                type="button"
                role="tab"
                aria-selected={tab === 'recv'}
                className={`ms-tab${tab === 'recv' ? ' on' : ''}`}
                onClick={() => setTab('recv')}
              >
                <span>手机传来</span>
                <span className="ms-tab-cnt">{received.length}</span>
              </button>
              <button
                type="button"
                role="tab"
                aria-selected={tab === 'share'}
                className={`ms-tab${tab === 'share' ? ' on' : ''}`}
                onClick={() => setTab('share')}
              >
                <span>发给手机</span>
                <span className="ms-tab-cnt">{shared.length}</span>
              </button>
              <button
                type="button"
                role="tab"
                aria-selected={tab === 'text'}
                className={`ms-tab${tab === 'text' ? ' on' : ''}`}
                onClick={() => setTab('text')}
              >
                <span>快发文字</span>
              </button>
            </div>

            <div className="ms-stage-acts">
              {tab === 'recv' && (
                <>
                  <Tooltip title={viewMode === 'list' ? '切换到缩略图网格' : '切换到列表视图'}>
                    <Button
                      size="small"
                      type="text"
                      icon={viewMode === 'list' ? <AppstoreOutlined /> : <UnorderedListOutlined />}
                      onClick={() => setViewMode((v) => (v === 'list' ? 'grid' : 'list'))}
                    />
                  </Tooltip>
                  <Tooltip title="立即刷新（会话中每 3 秒自动刷新）">
                    <Button size="small" type="text" icon={<ReloadOutlined />} onClick={load} />
                  </Tooltip>
                  <Tooltip title="打开电脑收件目录">
                    <Button
                      size="small"
                      type="text"
                      icon={<FolderOpenOutlined />}
                      disabled={!st?.inbox}
                      onClick={() => openPath(st?.inbox)}
                    >
                      收件目录
                    </Button>
                  </Tooltip>
                </>
              )}
              {tab === 'share' && (
                <>
                  {shared.length > 0 && (
                    <Popconfirm
                      title="清空发给手机的共享清单？"
                      description="不会删除本机原文件，仅停止手机端下载"
                      okText="清空"
                      cancelText="取消"
                      onConfirm={clearShared}
                    >
                      <Button size="small" type="text" danger icon={<ClearOutlined />}>
                        清空
                      </Button>
                    </Popconfirm>
                  )}
                  <Button size="small" type="primary" icon={<FileAddOutlined />} onClick={addShared}>
                    添加文件
                  </Button>
                </>
              )}
            </div>
          </div>

          {/* 视图 1：手机传来 */}
          {tab === 'recv' && (
            <div className="ms-pane">
              {received.length > 0 && (
                <div className="ms-filterbar">
                  <div className="ms-filter-pills">
                    {[
                      ['all', '全部'],
                      ['image', '图片'],
                      ['video', '视频'],
                      ['doc', '文档'],
                    ].map(([k, lbl]) => (
                      <button
                        key={k}
                        type="button"
                        className={`ms-fpill${recvFilter === k ? ' on' : ''}`}
                        onClick={() => setRecvFilter(k)}
                      >
                        {lbl}
                      </button>
                    ))}
                  </div>
                  {received.length > 4 && (
                    <Input
                      size="small"
                      allowClear
                      className="ms-search"
                      placeholder="筛选文件名…"
                      value={recvQuery}
                      onChange={(e) => setRecvQuery(e.target.value)}
                    />
                  )}
                </div>
              )}

              {filteredReceived.length > 0 ? (
                viewMode === 'grid' ? (
                  <div className="ms-grid ms-scroll">
                    {filteredReceived.map((f) => {
                      const kind = fileKind(f.name);
                      return (
                        <div key={f.path} className="ms-gcard">
                          <button
                            type="button"
                            className="ms-gthumb"
                            onClick={() => openPreview(f)}
                          >
                            {kind === 'image' ? (
                              <img src={fileSrc(f.path)} loading="lazy" alt={f.name} />
                            ) : (
                              <span className={`ms-gico${kind === 'video' ? ' video' : ''}`}>
                                {kind === 'video' ? <VideoCameraOutlined /> : <FileOutlined />}
                              </span>
                            )}
                          </button>
                          <div className="ms-gmeta">
                            <span className="ms-gname" title={f.name}>{f.name}</span>
                            <span className="ms-gsz">{fmtSize(f.size)}</span>
                          </div>
                          <div className="ms-gacts">
                            <Tooltip title="打开文件">
                              <Button size="small" type="text" icon={<FolderOpenOutlined />} onClick={() => openPath(f.path)} />
                            </Tooltip>
                            <Tooltip title="存入统一收件箱">
                              <Button size="small" type="text" icon={<InboxOutlined />} onClick={() => saveToInbox(f)} />
                            </Tooltip>
                            <Popconfirm
                              title="删除这个文件？"
                              description="将从收件目录中删除，不可恢复"
                              okText="删除"
                              cancelText="取消"
                              okButtonProps={{ danger: true }}
                              onConfirm={() => deleteReceived(f)}
                            >
                              <Button size="small" type="text" danger icon={<DeleteOutlined />} />
                            </Popconfirm>
                          </div>
                        </div>
                      );
                    })}
                  </div>
                ) : (
                  <div className="ms-list ms-scroll">
                    {filteredReceived.map((f) => {
                      const kind = fileKind(f.name);
                      const canPrev = kind === 'image' || kind === 'video';
                      return (
                        <div key={f.path} className="ms-row">
                          <button
                            type="button"
                            className="ms-row-main"
                            onClick={() => openPreview(f)}
                            title={canPrev ? '点击预览' : '点击打开文件'}
                          >
                            {kind === 'image' ? (
                              <img className="ms-thumb" src={fileSrc(f.path)} loading="lazy" alt="" />
                            ) : (
                              <span className={`ms-tile${kind === 'video' ? ' video' : ''}`}>
                                {kind === 'video' ? <VideoCameraOutlined /> : <FileOutlined />}
                              </span>
                            )}
                            <span className="ms-row-info">
                              <span className="nm">{f.name}</span>
                              <span className="sz">{fmtTime(f.ts)} · {fmtSize(f.size)}</span>
                            </span>
                          </button>
                          <div className="acts">
                            {canPrev && (
                              <Tooltip title="预览">
                                <Button size="small" type="text" icon={<EyeOutlined />} onClick={() => openPreview(f)} />
                              </Tooltip>
                            )}
                            <Tooltip title="打开文件">
                              <Button size="small" type="text" icon={<FolderOpenOutlined />} onClick={() => openPath(f.path)} />
                            </Tooltip>
                            <Tooltip title="存入统一收件箱">
                              <Button size="small" type="text" icon={<InboxOutlined />} onClick={() => saveToInbox(f)} />
                            </Tooltip>
                            <Popconfirm
                              title="删除这个文件？"
                              description="将从收件目录中删除，不可恢复"
                              okText="删除"
                              cancelText="取消"
                              okButtonProps={{ danger: true }}
                              onConfirm={() => deleteReceived(f)}
                            >
                              <Button size="small" type="text" danger icon={<DeleteOutlined />} />
                            </Popconfirm>
                          </div>
                        </div>
                      );
                    })}
                  </div>
                )
              ) : (
                <div className="ms-empty">
                  <FileImageOutlined className="icon" />
                  <div className="ms-empty-t">
                    {received.length > 0 ? '没有符合筛选条件的文件' : '等待手机发送文件'}
                  </div>
                  <div className="ms-empty-sub">
                    {received.length > 0
                      ? '切换上方分类或清空关键词即可查看全部'
                      : '手机扫码打开页面后，选中的照片、视频或文档会实时出现在这里'}
                  </div>
                </div>
              )}
            </div>
          )}

          {/* 视图 2：发给手机 */}
          {tab === 'share' && (
            <div className="ms-pane">
              {shared.length > 0 ? (
                <div className="ms-list ms-scroll">
                  {shared.map((f, i) => {
                    const kind = fileKind(f.name);
                    return (
                      <div key={`${f.i}-${f.n}`} className="ms-row">
                        <div className="ms-row-main static">
                          <span className={`ms-tile${kind === 'video' ? ' video' : kind === 'image' ? ' img' : ''}`}>
                            {kind === 'video' ? <VideoCameraOutlined />
                              : kind === 'image' ? <FileImageOutlined /> : <FileOutlined />}
                          </span>
                          <span className="ms-row-info">
                            <span className="nm" title={f.n}>{f.n}</span>
                            <span className="sz">{fmtSize(f.s)} · 手机端「收文件」可直接下载</span>
                          </span>
                        </div>
                        <div className="acts always">
                          <Tooltip title="从共享清单移除（不删原文件）">
                            <Button
                              size="small"
                              type="text"
                              danger
                              icon={<CloseOutlined />}
                              onClick={() => removeShared(i)}
                            />
                          </Tooltip>
                        </div>
                      </div>
                    );
                  })}
                </div>
              ) : (
                <div className="ms-empty">
                  <FileAddOutlined className="icon" />
                  <div className="ms-empty-t">添加要传给手机的文件</div>
                  <div className="ms-empty-sub">
                    添加到清单的文件不会复制原件，手机端切到「收文件」标签即可高速下载
                  </div>
                  <Button type="primary" ghost icon={<FileAddOutlined />} onClick={addShared}>
                    选择本机文件
                  </Button>
                </div>
              )}
            </div>
          )}

          {/* 视图 3：快发文字给手机 */}
          {tab === 'text' && (
            <div className="ms-pane ms-text-pane">
              <div className="ms-compose">
                <Input.TextArea
                  rows={4}
                  value={pushText}
                  onChange={(e) => setPushText(e.target.value)}
                  onKeyDown={(e) => {
                    if ((e.ctrlKey || e.metaKey) && e.key === 'Enter') {
                      e.preventDefault();
                      sendTextToPhone();
                    }
                  }}
                  placeholder="粘贴链接、长文案、命令或地址，按 Ctrl+Enter 发送；手机端「文字剪贴板」即可一键复制…"
                />
                <div className="ms-compose-bar">
                  <span className="ms-compose-hint">
                    发送后同步到电脑剪贴板，手机端 5 秒内自动刷新显示
                  </span>
                  <Button
                    type="primary"
                    icon={<SendOutlined />}
                    loading={pushing}
                    disabled={!pushText.trim()}
                    onClick={sendTextToPhone}
                  >
                    发给手机
                  </Button>
                </div>
              </div>

              {sentTexts.length > 0 ? (
                <div className="ms-sent-list ms-scroll">
                  <div className="ms-sent-head">本轮已发送</div>
                  {sentTexts.map((it) => (
                    <div key={it.id} className="ms-sent-item">
                      <FileTextOutlined className="ms-sent-ico" />
                      <span className="ms-sent-txt">{it.text}</span>
                      <span className="ms-sent-ts">{fmtTime(it.ts)}</span>
                    </div>
                  ))}
                </div>
              ) : (
                <div className="ms-empty compact">
                  <div className="ms-empty-sub">
                    双向文字同步：手机端发来的文字可直接写入电脑剪贴板、收件箱或待办
                  </div>
                </div>
              )}
            </div>
          )}
        </section>
      </div>

      {/* 预览灯箱：支持 ←/→ 切换与 Esc 关闭 */}
      {preview && (
        <div className="ms-preview" onClick={() => setPreview(null)}>
          <div className="ms-preview-head" onClick={(e) => e.stopPropagation()}>
            <div className="ms-preview-title">
              <span className="nm" title={preview.name}>{preview.name}</span>
              {previewableList.length > 1 && previewIdx >= 0 && (
                <span className="ms-preview-idx">{previewIdx + 1} / {previewableList.length}</span>
              )}
            </div>
            <Space size={6}>
              {previewableList.length > 1 && (
                <>
                  <Button size="small" icon={<LeftOutlined />} onClick={() => stepPreview(-1)} title="上一个 (←)" />
                  <Button size="small" icon={<RightOutlined />} onClick={() => stepPreview(1)} title="下一个 (→)" />
                </>
              )}
              <Button size="small" icon={<FolderOpenOutlined />} onClick={() => openPath(preview.path)}>
                打开位置
              </Button>
              <Popconfirm
                title="删除这个文件？"
                description="将从收件目录中删除，不可恢复"
                okText="删除"
                cancelText="取消"
                okButtonProps={{ danger: true }}
                onConfirm={() => deleteReceived(preview)}
              >
                <Button size="small" danger icon={<DeleteOutlined />}>删除</Button>
              </Popconfirm>
              <Button
                size="small"
                type="text"
                className="ms-preview-close"
                icon={<CloseOutlined />}
                onClick={() => setPreview(null)}
                title="关闭 (Esc)"
              />
            </Space>
          </div>
          <div className="ms-preview-body" onClick={(e) => e.stopPropagation()}>
            {preview.kind === 'image' ? (
              <img src={fileSrc(preview.path)} alt={preview.name} />
            ) : (
              // eslint-disable-next-line jsx-a11y/media-has-caption
              <video src={fileSrc(preview.path)} controls autoPlay />
            )}
          </div>
        </div>
      )}
    </div>
  );
}
