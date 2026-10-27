import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { App as AntApp, Button, Input, Modal, Spin, Switch, Tag, Tooltip } from 'antd';
import {
  CloudUploadOutlined, CopyOutlined, DesktopOutlined, LinkOutlined,
  ReloadOutlined, WifiOutlined,
} from '@ant-design/icons';
import { api } from '../lib/api.js';
import PageHead from '../components/PageHead.jsx';
import {
  DropZone, IdentityCard, PeerCard, ReceivedRow, SendRow,
} from '../features/lan/LanCards.jsx';
import { basename, parsePairText } from '../features/lan/lanFormat.js';
import '../styles/lan.css';

/** 工具箱 · 局域网传输（设备 ↔ 设备）：
 *  左侧是本机身份与配对码，右侧是目标设备、投放区与收发队列。
 *  服务默认关闭——不用就真关（不留监听端口），页头开关随手开。 */
export default function LanPage() {
  const { message } = AntApp.useApp();
  const [st, setSt] = useState(null);
  const [loading, setLoading] = useState(true);
  const [jobs, setJobs] = useState({});
  const [target, setTarget] = useState('');
  const [dragOver, setDragOver] = useState(false);
  const [pairOpen, setPairOpen] = useState(false);
  const [pairForm, setPairForm] = useState({ ip: '', port: '', code: '' });
  const [pairing, setPairing] = useState(false);
  const [switching, setSwitching] = useState(false);
  const speedRef = useRef({});
  const jobsRef = useRef({});
  const stRef = useRef(null);

  jobsRef.current = jobs;
  stRef.current = st;

  const load = useCallback(async () => {
    try {
      const d = await api('GET', '/api/lan/service');
      setSt(d);
    } catch (e) {
      message.error(e.message);
    } finally {
      setLoading(false);
    }
  }, [message]);

  useEffect(() => { load(); }, [load]);

  // 服务状态轮询：开着的时候要看得到对方推来的进度
  useEffect(() => {
    const timer = setInterval(load, 1500);
    return () => clearInterval(timer);
  }, [load]);

  // 发送进度轮询：定时器**常驻**，每拍自己看当前有哪些在跑的活。
  // （曾经把 id 列表放在 effect 依赖里取，依赖数组是空的 → 定时器建的时候
  //  一个任务都还没有，于是永远不轮询，队列一直停在「0 B / 进行中」，
  // 哪怕后台早已传完——2026-10-27 用户实撞。）
  useEffect(() => {
    const timer = setInterval(async () => {
      const live = Object.values(jobsRef.current)
        .filter((j) => j.status === 'running')
        .map((j) => j.tid);
      // 库里的「发送中」也算：可能是别的标签页/上次会话发起的
      const fromDb = (stRef.current?.transfers || [])
        .filter((t) => t.direction === 'out' && t.state === 'sending')
        .map((t) => t.id);
      const ids = Array.from(new Set([...live, ...fromDb]));
      if (!ids.length) return;
      for (const id of ids) {
        try {
          const d = await api('GET', `/api/lan/transfer/${id}`);
          const job = d.job || {};
          const now = Date.now();
          const prev = speedRef.current[id] || { sent: 0, at: now };
          const dt = (now - prev.at) / 1000;
          const speed = (dt > 0.4 && job.sent >= prev.sent)
            ? (job.sent - prev.sent) / dt : 0;
          speedRef.current[id] = { sent: job.sent || 0, at: now };
          setJobs((old) => ({
            ...old,
            [id]: { ...old[id], ...job, speed: speed || old[id]?.speed || 0 },
          }));
        } catch (e) {
          // 轮询失败不许静默：任务行标失败，用户看得见
          setJobs((old) => ({
            ...old,
            [id]: { ...old[id], status: 'failed', error: e.message },
          }));
        }
      }
    }, 500);
    return () => clearInterval(timer);
  }, []);

  const running = !!st?.running;
  const peers = st?.peers || [];
  const incoming = useMemo(
    () => (st?.transfers || []).filter((t) => t.direction === 'in'),
    [st],
  );
  const sentRows = useMemo(() => {
    // 历史（库里落过的发送记录）与本次会话的实时任务合并：
    // 只放内存里的 jobs 的话，刷新一次页面队列就空了。
    const rows = (st?.transfers || [])
      .filter((t) => t.direction === 'out')
      .map((t) => {
        const live = jobs[t.id] || {};
        const state = t.state === 'sending' ? 'running' : t.state;
        const done = state === 'done';
        return {
          tid: t.id,
          file_name: t.file_name,
          size: t.size,
          // 库里已是终态（done）就以它为准：实时任务可能还没被轮询到，
          // 不能让「已完成」又显示成进行中
          status: done ? 'done' : (live.status || state),
          percent: done ? 100 : (live.percent || 0),
          sent: done ? (live.sent || t.size) : (live.sent || 0),
          speed: live.speed || 0,
          error: live.error || t.error,
        };
      });
    for (const [tid, j] of Object.entries(jobs)) {
      if (!rows.some((r) => r.tid === tid)) rows.push({ ...j, percent: j.percent ?? 0 });
    }
    return rows;
  }, [st, jobs]);

  const toggle = async (on) => {
    setSwitching(true);
    try {
      const d = await api('POST', '/api/lan/service', { enabled: on });
      setSt(d);
      message.success(on ? '局域网传输已开启' : '已关闭传输服务（端口已释放）');
    } catch (e) {
      message.error(e.message);
    } finally {
      setSwitching(false);
    }
  };

  const copyCode = async () => {
    const code = st?.code || '';
    if (!code) return;
    try {
      // 格式固定成「ip:port」+「配对码 123456」：对方粘到配对框能自动拆开
      await navigator.clipboard.writeText(
        `${st.ip}:${st.port}\n配对码 ${code}`,
      );
      message.success('已复制地址与配对码，粘到对方的「添加设备」里即可');
    } catch {
      message.info(`配对码：${code}`);
    }
  };

  const sendPaths = async (paths) => {
    if (!running) {
      message.warning('请先开启局域网传输');
      return;
    }
    if (!target) {
      message.warning('请先选择要发送到的设备');
      return;
    }
    for (const p of paths) {
      try {
        const r = await api('POST', '/api/lan/send', { peer_id: target, path: p });
        if (r?.tid) {
          setJobs((old) => ({
            ...old,
            [r.tid]: {
              tid: r.tid, status: 'running', percent: 0, sent: 0, size: 0,
              file_name: basename(p), peer_name: peers.find((x) => x.device_id === target)?.name || '',
            },
          }));
        }
      } catch (e) {
        message.error(e.message);
      }
    }
  };

  const pickFiles = async () => {
    const bridge = window.pywebview?.api;
    if (bridge?.pick_any_files) {
      const paths = await bridge.pick_any_files();
      if (paths?.length) sendPaths(paths);
      return;
    }
    message.info('浏览器模式拿不到本机路径，请用桌面端选择文件');
  };

  const onDrop = async (e) => {
    e.preventDefault();
    setDragOver(false);
    const files = Array.from(e.dataTransfer?.files || []);
    const paths = files
      .map((f) => f?.path)
      .filter((p) => p && /^(?:[A-Za-z]:[\\/]|\\\\)/.test(p));
    if (!paths.length) {
      message.warning('拿不到文件路径，请改用「选择文件」按钮');
      return;
    }
    sendPaths(paths);
  };

  /** IP 框粘的是对方「复制」出来的整段（ip:port + 配对码）时自动拆开 */
  const onPairIpChange = (raw) => {
    const parsed = parsePairText(raw);
    if (raw.includes(':') || raw.includes('\n') || parsed.code) {
      setPairForm((old) => ({
        ...old,
        ip: parsed.ip || old.ip,
        port: parsed.port || old.port,
        code: parsed.code || old.code,
      }));
      return;
    }
    setPairForm({ ...pairForm, ip: raw });
  };

  const doPair = async () => {
    if (!pairForm.ip.trim()) {
      message.warning('请填写对方 IP');
      return;
    }
    if (!pairForm.port.trim()) {
      message.warning('请填写对方端口（对方页面顶部有 IP 和端口）');
      return;
    }
    setPairing(true);
    try {
      const d = await api('POST', '/api/lan/pair', {
        ip: pairForm.ip.trim(),
        port: pairForm.port.trim(),
        code: pairForm.code.trim(),
      });
      setSt((prev) => ({ ...prev, peers: d.peers || prev?.peers || [] }));
      setPairOpen(false);
      setPairForm({ ip: '', port: '', code: '' });
      message.success('配对成功，可以发送文件了');
    } catch (e) {
      message.error(e.message);
    } finally {
      setPairing(false);
    }
  };

  const removePeer = async (peer) => {
    try {
      const d = await api('POST', '/api/lan/peers/remove', { device_id: peer.device_id });
      setSt((prev) => ({ ...prev, peers: d.peers || [] }));
      if (target === peer.device_id) setTarget('');
      message.success('已解除配对');
    } catch (e) {
      message.error(e.message);
    }
  };

  const cancelSend = async (tid) => {
    try {
      const r = await api('POST', '/api/lan/transfer/cancel', { tid });
      // 已经传完的：后端会回「已完成」，别再显示成已取消
      const state = r?.already ? (r.status || 'done') : 'cancelled';
      setJobs((old) => ({ ...old, [tid]: { ...old[tid], status: state } }));
      if (state === 'done') message.info('这条其实已经传完了');
    } catch (e) {
      message.error(e.message);
    }
  };

  const openDir = async (path) => {
    if (!path) return;
    const bridge = window.pywebview?.api;
    if (bridge?.open_path) await bridge.open_path(path);
    else message.info(path);
  };

  const targetPeer = peers.find((p) => p.device_id === target);

  const head = (
    <PageHead
      icon={<WifiOutlined />}
      title="局域网传输"
      sub="同一网络下把文件直接推给另一台电脑，全程不经过云端"
      acts={(
        <>
          <Tooltip title={running ? '关闭后立即释放监听端口' : '开启后会监听一个局域网端口'}>
            <span className="ln-switch">
              <Switch
                checked={running}
                loading={switching}
                onChange={toggle}
                size="small"
              />
              <span className="ln-switch-text">{running ? '传输已开启' : '传输已关闭'}</span>
            </span>
          </Tooltip>
          <Tooltip title="刷新">
            <Button size="small" icon={<ReloadOutlined />} onClick={load} />
          </Tooltip>
        </>
      )}
    />
  );

  if (loading && !st) {
    return (
      <div className="page ln-screen">
        {head}
        <div className="ln-center"><Spin /></div>
      </div>
    );
  }

  if (!running) {
    return (
      <div className="page ln-screen">
        {head}
        <div className="ln-center">
          <div className="ln-off-card">
            <div className="ln-off-icon"><WifiOutlined /></div>
            <div className="ln-off-title">局域网传输已关闭</div>
            <div className="ln-off-sub">
              开启后本机会监听一个局域网端口用于接收文件；不用的时候关掉，
              端口立即释放，不对外暴露任何东西。
            </div>
            <Button type="primary" icon={<LinkOutlined />} onClick={() => toggle(true)}>
              开启传输
            </Button>
          </div>
        </div>
      </div>
    );
  }

  return (
    <div className="page ln-screen">
      {head}
      <div className="ln-body">
        <div className="ln-col ln-col-left">
          <IdentityCard svc={st} onCopyCode={copyCode} />
          <div className="ln-card ln-peers">
            <div className="ln-card-label">
              <DesktopOutlined />
              已配对设备
              <span className="ln-count">{peers.length}</span>
            </div>
            <div className="ln-peer-list">
              {peers.length ? peers.map((p) => (
                <PeerCard
                  key={p.device_id}
                  peer={p}
                  active={target === p.device_id}
                  onSelect={(x) => setTarget((cur) => (cur === x.device_id ? '' : x.device_id))}
                  onRemove={removePeer}
                />
              )) : (
                <div className="ln-empty">
                  还没有配对设备。点下面的「添加设备」，把对方页面上的 IP 与配对码填进来。
                </div>
              )}
            </div>
            <Button
              block
              icon={<LinkOutlined />}
              onClick={() => setPairOpen(true)}
            >
              添加设备
            </Button>
          </div>
        </div>

        <div className="ln-col ln-col-right">
          <div className="ln-card ln-send">
            <div className="ln-card-label">
              <CloudUploadOutlined />
              发送文件
              {targetPeer ? (
                <Tag color="blue" className="ln-target-tag">发给 {targetPeer.name}</Tag>
              ) : (
                <span className="ln-target-hint">先在左侧选一台设备</span>
              )}
            </div>
            <DropZone
              dragOver={dragOver}
              disabled={!target}
              onDragOver={(e) => { e.preventDefault(); setDragOver(true); }}
              onDragLeave={() => setDragOver(false)}
              onDrop={onDrop}
              onPick={pickFiles}
            />
            <div className="ln-queue">
              {sentRows.length ? sentRows.map((j) => (
                <SendRow key={j.tid} job={j} onCancel={cancelSend} />
              )) : (
                <div className="ln-empty">还没有发送任务</div>
              )}
            </div>
          </div>

          <div className="ln-card ln-recv">
            <div className="ln-card-label">
              收到的文件
              <span className="ln-count">{incoming.length}</span>
            </div>
            <div className="ln-recv-list">
              {incoming.length ? incoming.map((t) => (
                <ReceivedRow key={t.id} row={t} onOpenDir={openDir} />
              )) : (
                <div className="ln-empty">还没有收到文件</div>
              )}
            </div>
          </div>
        </div>
      </div>

      <Modal
        open={pairOpen}
        title="添加设备"
        okText="配对"
        cancelText="取消"
        confirmLoading={pairing}
        onOk={doPair}
        onCancel={() => setPairOpen(false)}
        destroyOnHidden
      >
        <div className="ln-pair-form">
          <div className="ln-pair-tip">
            在对方电脑上打开「局域网传输」，把它页面上的 <b>IP</b>、<b>端口</b> 与
            <b> 配对码</b> 填到这里。端口是每次开启都会变的随机端口，必须照抄——
            直接点对方的「复制」把整段粘进 IP 框也行，会自动拆开。
          </div>
          <div className="ln-pair-row">
            <Input
              placeholder="对方 IP，例如 192.168.1.20"
              value={pairForm.ip}
              onChange={(e) => onPairIpChange(e.target.value)}
            />
            <Input
              placeholder="对方端口，例如 53165"
              value={pairForm.port}
              onChange={(e) => setPairForm({
                ...pairForm, port: e.target.value.replace(/\D/g, ''),
              })}
            />
          </div>
          <Input
            placeholder="6 位配对码"
            maxLength={6}
            value={pairForm.code}
            onChange={(e) => setPairForm({ ...pairForm, code: e.target.value.replace(/\D/g, '') })}
          />
        </div>
      </Modal>
    </div>
  );
}
