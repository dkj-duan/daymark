import React, { useCallback, useEffect, useRef, useState } from 'react';
import { App as AntApp, Button, Space, Tag, Tooltip } from 'antd';
import {
  CopyOutlined, FileAddOutlined, FolderOpenOutlined, MobileOutlined,
  ReloadOutlined, ClearOutlined, WifiOutlined, DeleteOutlined,
} from '@ant-design/icons';
import { api } from '../api.js';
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

/** 工具箱 · 手机传文件（LocalSend 极简版）：局域网二维码握手，手机浏览器
 *  直传/下载，不经云端。开启会话时才起独立监听（0.0.0.0 临时端口 +
 *  随机 token），与主应用 HTTP 服务隔离。 */
export default function MSharePage() {
  const { message } = AntApp.useApp();
  const [st, setSt] = useState(null);        // /api/lan/status
  const [qr, setQr] = useState('');
  const [starting, setStarting] = useState(false);
  const [busy, setBusy] = useState(false);
  const timerRef = useRef(null);

  const load = useCallback(async () => {
    try {
      const d = await api('GET', '/api/lan/status');
      setSt(d);
    } catch { /* 服务未就绪 */ }
  }, []);

  useEffect(() => { load(); }, [load]);

  const stopTimer = () => { if (timerRef.current) { clearInterval(timerRef.current); timerRef.current = null; } };
  // 运行中每 15s 轮询：收件列表 + 剩余时间
  useEffect(() => {
    stopTimer();
    if (st?.running) timerRef.current = setInterval(load, 15000);
    return stopTimer;
  }, [st?.running, load]);  // eslint-disable-line react-hooks/exhaustive-deps

  const start = async () => {
    setStarting(true);
    try {
      const d = await api('POST', '/api/lan/start', { minutes: 120 });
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
  const remain = st?.remaining_sec ?? 0;
  const remainTxt = running
    ? `剩余 ${Math.floor(remain / 60)} 分${remain % 60 ? `${remain % 60} 秒` : ''}`
    : '未开启';

  return (
    <div className="page ms-screen">
      <div className="ms-top">
        <h3>手机传文件 <MobileOutlined className="ms-title-ico" /></h3>
        <Tag color={running ? 'green' : 'default'}>
          {running ? `会话中 · ${remainTxt}` : '未开启'}
        </Tag>
        <span className="ms-sub">扫码 → 手机浏览器直传，不经云端</span>
        <div className="spacer" />
        {running ? (
          <Button danger loading={busy} onClick={stop}
            icon={<DeleteOutlined />}>关闭会话</Button>
        ) : (
          <Button type="primary" loading={starting} onClick={start}
            icon={<WifiOutlined />}>开启会话（2 小时）</Button>
        )}
      </div>

      <div className="ms-body">
        {/* 左：连接卡（二维码 + 链接） */}
        <div className="card ms-conn">
          <div className="ms-card-head"><span>连接</span>
            {running && <span className="ms-hint">手机与电脑连同一 Wi-Fi</span>}
          </div>
          {running ? (
            <>
              <div className="ms-qrwrap">
                {qr ? (
                  <img className="ms-qr" src={`data:image/png;base64,${qr}`} alt="扫码连接" />
                ) : (
                  <div className="ms-qr-fallback">
                    <MobileOutlined />
                    <p>二维码组件未安装，请手动输入下方链接</p>
                  </div>
                )}
              </div>
              <div className="ms-url">
                <span className="t" title={st?.url}>{st?.url}</span>
                <Button size="small" type="text" icon={<CopyOutlined />}
                  onClick={copyUrl} title="复制链接">复制</Button>
              </div>
              <div className="ms-hint ms-firewall">
                首次开启如弹出 Windows 防火墙提示，请勾选「专用网络」并允许，
                否则手机将无法访问
              </div>
            </>
          ) : (
            <div className="ms-idle">
              <MobileOutlined className="icon" />
              <p>开启会话后，这里会出现二维码</p>
              <div className="ms-hint">
                手机扫码 → 浏览器打开 → 直接上传到电脑 / 下载电脑共享的文件。
                全程局域网直连，不经任何云端。
              </div>
            </div>
          )}
        </div>

        {/* 右上：电脑 → 手机 */}
        <div className="card ms-share">
          <div className="ms-card-head">
            <span>电脑 → 手机 <span className="ms-hint">手机端可下载这些文件</span></span>
            <Button size="small" type="text" icon={<FileAddOutlined />}
              onClick={addShared}>添加文件</Button>
          </div>
          {(st?.shared || []).length ? (
            <div className="ms-list ms-scroll">
              {(st?.shared || []).map((f, i) => (
                <div key={`${f.i}-${f.n}`} className="ms-row">
                  <span className="nm" title={f.n}>{f.n}</span>
                  <span className="sz">{fmtSize(f.s)}</span>
                  <Tooltip title="从共享中移除">
                    <Button size="small" type="text" danger icon={<ClearOutlined />}
                      onClick={() => removeShared(i)} />
                  </Tooltip>
                </div>
              ))}
            </div>
          ) : (
            <div className="ms-empty">还没有共享文件——添加后手机端即可下载</div>
          )}
        </div>

        {/* 右下：手机 → 电脑 */}
        <div className="card ms-recv">
          <div className="ms-card-head">
            <span>手机 → 电脑 <span className="ms-hint">收到的文件（数据目录/mobile-inbox/）</span></span>
            <Space size={0}>
              <Button size="small" type="text" icon={<ReloadOutlined />}
                onClick={load} title="刷新">刷新</Button>
              <Button size="small" type="text" icon={<FolderOpenOutlined />}
                disabled={!st?.inbox}
                onClick={() => openPath(st?.inbox)} title="打开收件目录">打开目录</Button>
            </Space>
          </div>
          {(st?.received || []).length ? (
            <div className="ms-list ms-scroll">
              {(st?.received || []).map((f) => (
                <div key={f.path} className="ms-row">
                  <span className="nm" title={f.path}>{f.name}</span>
                  <span className="sz">{fmtTime(f.ts)} · {fmtSize(f.size)}</span>
                  <Tooltip title="打开文件">
                    <Button size="small" type="text" icon={<FolderOpenOutlined />}
                      onClick={() => openPath(f.path)} />
                  </Tooltip>
                </div>
              ))}
            </div>
          ) : (
            <div className="ms-empty">还没有收到文件——手机端上传后会出现在这里</div>
          )}
        </div>
      </div>

      <div className="ms-dock">
        <span className="ms-hint">
          传输走局域网直连，不经任何云端 · 会话到期自动关闭 ·
          收到的文件落在 数据目录/mobile-inbox/日期/ 下
        </span>
      </div>
    </div>
  );
}
