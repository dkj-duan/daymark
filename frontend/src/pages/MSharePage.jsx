import React, { useCallback, useEffect, useRef, useState } from 'react';
import { usePageInitialLoads } from '../components/PagePreparation.jsx';
import { App as AntApp, Button, Popconfirm, Space, Tooltip } from 'antd';
import {
  ClearOutlined, CloseOutlined, CopyOutlined, DeleteOutlined, EyeOutlined,
  FileAddOutlined, FileImageOutlined, FileOutlined, FolderOpenOutlined, InboxOutlined,
  MobileOutlined, QrcodeOutlined, ReloadOutlined, VideoCameraOutlined,
  WifiOutlined,
} from '@ant-design/icons';
import { api } from '../lib/api.js';
import PageHead from '../components/PageHead.jsx';
import '../styles/mshare.css';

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
// 收件箱在数据目录内，复用主应用带 Range 的流式路由（视频拖进度条要 206）
const fileSrc = (path) => `/api/videos/file?path=${encodeURIComponent(path)}`;
const IMAGE_EXTS = ['.png', '.jpg', '.jpeg', '.webp', '.gif', '.bmp'];
const VIDEO_EXTS = ['.mp4', '.webm', '.mov', '.m4v', '.mkv'];
const fileKind = (name) => {
  const ext = String(name || '').toLowerCase().replace(/^.*(?=\.[^.]+$)/, '');
  if (IMAGE_EXTS.includes(ext)) return 'image';
  if (VIDEO_EXTS.includes(ext)) return 'video';
  return '';
};

/** 工具箱 · 手机传文件（LocalSend 极简版，macOS 风格）：
 *  居中配对卡 + 实时会话倒计时 + Finder 式收发列表。
 *  开启会话时才起独立监听（0.0.0.0 临时端口 + 随机 token），与主应用隔离。 */
export default function MSharePage() {
  const { message } = AntApp.useApp();
  const [st, setSt] = useState(null);            // /api/lan/status
  const [qr, setQr] = useState('');
  const [starting, setStarting] = useState(false);
  const [busy, setBusy] = useState(false);
  const [preview, setPreview] = useState(null);  // {path, kind, name}
  const [sessionTotal, setSessionTotal] = useState(7200);   // 会话总时长（秒）
  const [now, setNow] = useState(Date.now());
  const timerRef = useRef(null);

  const load = useCallback(async () => {
    try {
      const d = await api('GET', '/api/lan/status');
      setSt(d);
      setQr(d.qr || '');   // 返回工具箱再进来时组件重挂，二维码随 status 恢复
    } catch { /* 服务未就绪 */ }
  }, []);

  usePageInitialLoads(load);

  const stopTimer = () => { if (timerRef.current) { clearInterval(timerRef.current); timerRef.current = null; } };
  // 运行中每 3s 轮询收件列表（近实时）
  useEffect(() => {
    stopTimer();
    if (st?.running) timerRef.current = setInterval(load, 3000);
    return stopTimer;
  }, [st?.running, load]);  // eslint-disable-line react-hooks/exhaustive-deps

  // 1s 心跳：会话倒计时实时走秒（剩余时间由 expires_at 与本地时钟算出）
  useEffect(() => {
    if (!st?.running) return undefined;
    const t = setInterval(() => setNow(Date.now()), 1000);
    return () => clearInterval(t);
  }, [st?.running]);

  const start = async () => {
    setStarting(true);
    try {
      const d = await api('POST', '/api/lan/start', { minutes: 120 });
      setSessionTotal(120 * 60);
      setQr(d.qr || '');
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
      await load();
    } catch (e) {
      message.error(e.message);
    } finally {
      setBusy(false);
    }
  };

  const addShared = async () => {
    const bridge = window.pywebview?.api?.pick_any_files;
    if (!bridge) { message.info('选择文件需在桌面端使用'); return; }
    const picked = await bridge();
    if (!picked?.length) return;
    try {
      const d = await api('POST', '/api/lan/shared/add', { paths: picked });
      setSt((prev) => ({ ...(prev || {}), shared: d.shared }));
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

  const openPath = async (p) => {
    const apiObj = window.pywebview?.api;
    if (apiObj?.open_path) await apiObj.open_path(p);
    else message.info(p);
  };

  const openPreview = (f) => {
    const kind = fileKind(f.name);
    if (!kind) { openPath(f.path); return; }
    setPreview({ path: f.path, kind, name: f.name });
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

  const copyUrl = async () => {
    if (!st?.url) return;
    try {
      await navigator.clipboard.writeText(st.url);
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
  const shared = st?.shared || [];
  const received = st?.received || [];

  return (
    <div className="page ms-screen">
      {/* 顶栏：标题 + 状态徽章 + 主开关 */}
      <PageHead
        icon={<MobileOutlined />}
        title="手机传文件"
        sub="扫码在同一局域网互传文件，不经云端"
        stats={(
          <span className={`ms-pill${running ? ' on' : ''}`}>
            <i className="dot" />
            {running ? `会话中 · 剩余 ${fmtDur(remainSec)}` : '未开启'}
          </span>
        )}
        acts={running ? (
          <Button danger loading={busy} onClick={stop}
            icon={<CloseOutlined />}>关闭会话</Button>
        ) : (
          <Button type="primary" loading={starting} onClick={start}
            icon={<WifiOutlined />}>开启会话（2 小时）</Button>
        )}
      />

      <div className="ms-body">
        {/* 左：配对卡（macOS 居中构图） */}
        <div className="card ms-conn">
          <div className="ms-card-label">连接</div>
          {running ? (
            <>
              <div className="ms-qrwrap">
                <div className="ms-qr-tile">
                  {qr ? (
                    <img className="ms-qr" src={`data:image/png;base64,${qr}`} alt="扫码连接" />
                  ) : (
                    <div className="ms-qr-fallback">
                      <QrcodeOutlined />
                      <p>二维码组件未安装，请手动输入下方链接</p>
                    </div>
                  )}
                </div>
                <MobileOutlined className="ms-qr-phone" />
              </div>
              <div className="ms-url">
                <span className="t" title={st?.url}>{st?.url}</span>
                <Tooltip title="复制链接">
                  <Button size="small" type="text" icon={<CopyOutlined />}
                    onClick={copyUrl} />
                </Tooltip>
              </div>
              <div className="ms-timer">
                <span className="ms-timer-txt">剩余 {fmtDur(remainSec)}</span>
                <div className="ms-timer-bar">
                  <i style={{ width: `${Math.round(frac * 100)}%` }} />
                </div>
              </div>
              <div className="ms-hint ms-firewall">
                手机与电脑需连同一 Wi-Fi；首次开启如弹出 Windows 防火墙提示，
                请勾选「专用网络」并允许
              </div>
            </>
          ) : (
            <div className="ms-idle">
              <div className="ms-idle-tile"><QrcodeOutlined /></div>
              <p>开启会话后，这里会出现二维码</p>
              <div className="ms-hint">
                手机扫码 → 浏览器打开 → 直接上传到电脑 / 下载电脑共享的文件。
                全程局域网直连，不经任何云端。
              </div>
              <Button type="primary" loading={starting} onClick={start}
                icon={<WifiOutlined />}>开启会话（2 小时）</Button>
            </div>
          )}
        </div>

        {/* 右上：电脑 → 手机 */}
        <div className="card ms-share">
          <div className="ms-card-head">
            <span className="ms-card-label">电脑 → 手机
              <span className="ms-count">{shared.length}</span>
            </span>
            <Button size="small" type="text" icon={<FileAddOutlined />}
              onClick={addShared}>添加文件</Button>
          </div>
          {shared.length ? (
            <div className="ms-list ms-scroll">
              {shared.map((f, i) => (
                <div key={`${f.i}-${f.n}`} className="ms-row">
                  <span className="ms-tile"><FileOutlined /></span>
                  <span className="nm" title={f.n}>{f.n}</span>
                  <span className="sz">{fmtSize(f.s)}</span>
                  <span className="acts">
                    <Tooltip title="从共享中移除">
                      <Button size="small" type="text" danger icon={<ClearOutlined />}
                        onClick={() => removeShared(i)} />
                    </Tooltip>
                  </span>
                </div>
              ))}
            </div>
          ) : (
            <div className="ms-empty">
              <FileOutlined className="icon" />
              还没有共享文件——添加后手机端即可下载
            </div>
          )}
        </div>

        {/* 右下：手机 → 电脑 */}
        <div className="card ms-recv">
          <div className="ms-card-head">
            <span className="ms-card-label">手机 → 电脑
              <span className="ms-count">{received.length}</span>
            </span>
            <Space size={0}>
              <Button size="small" type="text" icon={<ReloadOutlined />}
                onClick={load} title="刷新（每 3 秒自动）" />
              <Tooltip title="打开收件目录">
                <Button size="small" type="text" icon={<FolderOpenOutlined />}
                  disabled={!st?.inbox}
                  onClick={() => openPath(st?.inbox)} />
              </Tooltip>
            </Space>
          </div>
          {received.length ? (
            <div className="ms-list ms-scroll">
              {received.map((f) => {
                const kind = fileKind(f.name);
                return (
                  <div key={f.path} className="ms-row">
                    {kind === 'image' ? (
                      <img className="ms-thumb" src={fileSrc(f.path)} loading="lazy" alt="" />
                    ) : (
                      <span className={`ms-tile${kind === 'video' ? ' video' : ''}`}>
                        {kind === 'video' ? <VideoCameraOutlined /> : <FileOutlined />}
                      </span>
                    )}
                    <span className="nm" title={f.path}>{f.name}</span>
                    <span className="sz">{fmtTime(f.ts)} · {fmtSize(f.size)}</span>
                    <span className="acts">
                      <Tooltip title={kind ? '预览' : '该类型不支持预览'}>
                        <Button size="small" type="text" icon={<EyeOutlined />}
                          disabled={!kind} onClick={() => openPreview(f)} />
                      </Tooltip>
                      <Tooltip title="打开文件">
                        <Button size="small" type="text" icon={<FolderOpenOutlined />}
                          onClick={() => openPath(f.path)} />
                      </Tooltip>
                      <Tooltip title="存入统一收件箱">
                        <Button size="small" type="text" icon={<InboxOutlined />}
                          onClick={async () => {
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
                          }} />
                      </Tooltip>
                      <Popconfirm
                        title="删除这个文件？"
                        description="将从收件目录中删除，不可恢复"
                        okText="删除" cancelText="取消"
                        okButtonProps={{ danger: true }}
                        onConfirm={() => deleteReceived(f)}>
                        <Button size="small" type="text" danger icon={<DeleteOutlined />} />
                      </Popconfirm>
                    </span>
                  </div>
                );
              })}
            </div>
          ) : (
            <div className="ms-empty">
              <FileImageOutlined className="icon" />
              还没有收到文件——手机端上传后会出现在这里
            </div>
          )}
        </div>
      </div>

      {/* 预览浮层：图片/视频直接查看（Esc 关闭） */}
      {preview && (
        <div className="ms-preview" onClick={() => setPreview(null)}>
          <div className="ms-preview-head" onClick={(e) => e.stopPropagation()}>
            <span className="nm" title={preview.name}>{preview.name}</span>
            <Space size={6}>
              <Button size="small" icon={<FolderOpenOutlined />}
                onClick={() => openPath(preview.path)}>打开位置</Button>
              <Popconfirm
                title="删除这个文件？"
                description="将从收件目录中删除，不可恢复"
                okText="删除" cancelText="取消"
                okButtonProps={{ danger: true }}
                onConfirm={() => deleteReceived(preview)}>
                <Button size="small" danger icon={<DeleteOutlined />}>删除</Button>
              </Popconfirm>
              <Button size="small" type="text" className="ms-preview-close"
                icon={<CloseOutlined />}
                onClick={() => setPreview(null)} title="关闭 (Esc)" />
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

      <div className="ms-dock">
        <span className="ms-hint">
          传输走局域网直连，不经任何云端 · 收到的文件落在
          数据目录/mobile-inbox/日期/ · 收件列表每 3 秒自动刷新
        </span>
      </div>
    </div>
  );
}
