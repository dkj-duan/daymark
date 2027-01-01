import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { usePagePending } from '../components/PagePreparation.jsx';
import { App as AntApp, Button, Input, Modal, Spin, Switch, Tooltip } from 'antd';
import {
  CloudUploadOutlined, HistoryOutlined,
  ReloadOutlined, ShareAltOutlined, WifiOutlined,
} from '@ant-design/icons';
import { api } from '../lib/api.js';
import { stageDroppedFile, takePendingDrop } from '../lib/dropHandoff.js';
import PageHead from '../components/PageHead.jsx';
import SegTabs from '../components/SegTabs.jsx';
import {
  DeviceStrip, DropZone, InboxBar, TransferRow,
} from '../features/lan/LanCards.jsx';
import { basename, fmtSize, parsePairText } from '../features/lan/lanFormat.js';
import '../styles/lan.css';

/** 工具箱 · 局域网传输（设备 ↔ 设备）：
 *  横向设备带（本机凭证 + 已配对设备 + 添加）选接收方，
 *  左侧大投放区负责送文件，右侧传输记录汇总收发。
 *  服务默认关闭——不用就真关（不留监听端口）。 */
export default function LanPage() {
  const { message } = AntApp.useApp();
  const [st, setSt] = useState(null);
  const [loading, setLoading] = useState(true);
  const [jobs, setJobs] = useState({});
  const [target, setTarget] = useState('');
  const [dragOver, setDragOver] = useState(false);
  const [pairOpen, setPairOpen] = useState(false);
  const [pairMode, setPairMode] = useState('add');
  const [pairForm, setPairForm] = useState({ ip: '', port: '', code: '' });
  const [pairing, setPairing] = useState(false);
  const [switching, setSwitching] = useState(false);
  const [tab, setTab] = useState('all');
  const [stagedPaths, setStagedPaths] = useState([]);
  const speedRef = useRef({});
  const jobsRef = useRef({});
  const stRef = useRef(null);

  jobsRef.current = jobs;
  stRef.current = st;

  const load = useCallback(async ({ silent = false } = {}) => {
    try {
      const d = await api('GET', '/api/lan/service');
      setSt(d);
    } catch (e) {
      if (!silent) message.error(e.message);
    } finally {
      setLoading(false);
    }
  }, [message]);

  usePagePending(loading);
  useEffect(() => { load(); }, [load]);

  // 服务状态轮询：窗口隐藏时暂停；服务运行中 1.5s，关闭态降频 5s，且轮询失败静默不刷屏
  const isSvcRunning = Boolean(st?.running);
  useEffect(() => {
    const ms = isSvcRunning ? 1500 : 5000;
    const timer = setInterval(() => {
      if (!document.hidden) load({ silent: true });
    }, ms);
    const onVis = () => { if (!document.hidden) load({ silent: true }); };
    document.addEventListener('visibilitychange', onVis);
    return () => {
      clearInterval(timer);
      document.removeEventListener('visibilitychange', onVis);
    };
  }, [load, isSvcRunning]);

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
  // 凭据升级过的设备不能当接收方（密钥对不上，发过去也是白搭）
  const targetPeer = peers.find((p) => p.device_id === target && !p.needs_repair);

  /** 收发合并成一条流：库里的记录 + 内存里的实时任务 + 服务端的接收中状态 */
  const rows = useMemo(() => {
    const recvById = {};
    for (const r of st?.receiving || []) recvById[r.tid] = r;

    const list = [];
    const seen = new Set();
    for (const t of st?.transfers || []) {
      const live = jobs[t.id] || {};
      const rec = recvById[t.id] || {};
      const isRunning = t.state === 'sending' || t.state === 'receiving';
      const isDone = t.state === 'done';
      const size = Number(t.size) || Number(rec.size) || 0;
      const sent = isDone ? (live.sent ?? size)
        : (live.sent ?? Number(rec.received) ?? 0);
      const percent = isDone ? 100
        : (live.percent ?? (size ? Math.round((sent * 100) / size) : 0));
      let state = 'done';
      if (isRunning) state = 'running';
      else if (live.status === 'failed' || t.state === 'failed') state = 'failed';
      else if (live.status === 'cancelled' || t.state === 'cancelled') state = 'cancelled';
      list.push({
        id: t.id,
        direction: t.direction,
        file_name: t.file_name,
        size,
        sent,
        percent,
        speed: live.speed || 0,
        peer_name: t.peer_name || rec.peer_name || '',
        state,
        error: live.error || t.error || '',
        local_path: t.local_path || '',
        created_at: Number(t.created_at) || 0,
      });
      seen.add(t.id);
    }
    // 刚发起、库里还没落行的实时任务
    for (const [tid, j] of Object.entries(jobs)) {
      if (seen.has(tid)) continue;
      list.push({
        id: tid,
        direction: 'out',
        file_name: j.file_name || '',
        size: Number(j.size) || 0,
        sent: Number(j.sent) || 0,
        percent: Number(j.percent) || 0,
        speed: j.speed || 0,
        peer_name: j.peer_name || '',
        state: j.status || 'running',
        error: j.error || '',
        local_path: '',
        created_at: Number(j.created_at) || 0,
      });
    }
    list.sort((a, b) => b.created_at - a.created_at);
    return list;
  }, [st, jobs]);

  const shown = tab === 'all' ? rows : rows.filter((r) => r.direction === tab);
  const runningCount = rows.filter((r) => r.state === 'running').length;
  const totalBytes = rows.reduce((sum, r) => sum + (Number(r.size) || 0), 0);
  const received = rows.filter((r) => r.direction === 'in');
  const receivedBytes = received.reduce((sum, r) => sum + (Number(r.size) || 0), 0);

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
      message.warning('请先在设备带里选一台接收设备');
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
              file_name: basename(p), created_at: Date.now(),
              peer_name: peers.find((x) => x.device_id === target)?.name || '',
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
    if (!files.length) return;
    const directPaths = files
      .map((f) => f?.path)
      .filter((p) => p && /^(?:[A-Za-z]:[\\/]|\\\\)/.test(p));
    let paths = directPaths;
    if (!paths.length) {
      try {
        paths = [];
        for (const f of files.slice(0, 12)) {
          paths.push(await stageDroppedFile(f));
        }
      } catch (err) {
        message.error(err.message || '暂存拖入文件失败');
        return;
      }
    }
    if (!running || !target) {
      setStagedPaths(paths);
      message.info(!running ? '文件已就绪：请先开启局域网传输并选择设备后点发送' : '文件已就绪：请先在设备带选一台接收设备');
      return;
    }
    sendPaths(paths);
  };

  // 接收从全局拖放分流跳入的待发送文件
  useEffect(() => {
    const handed = takePendingDrop('lan');
    if (Array.isArray(handed) && handed.length) {
      setStagedPaths(handed);
    }
  }, []);

  // 若仅有 1 台可用配对设备且尚未选目标，顺手帮用户自动选中，减少一步点击
  useEffect(() => {
    if (!stagedPaths.length || target) return;
    const usable = peers.filter((p) => !p.needs_repair);
    if (usable.length === 1) setTarget(usable[0].device_id);
  }, [stagedPaths.length, peers, target]);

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

  /** 重新配对：端口留空，让用户把对方页面上的整段凭证粘进来（会自动拆开）。
   *  旧记录的端口是历史随机端口，预填反而会连错地方。 */
  const openRepair = (peer) => {
    setTarget('');
    setPairMode('repair');
    setPairForm({ ip: peer.last_ip || '', port: '', code: '' });
    setPairOpen(true);
  };

  const openAdd = () => {
    setPairMode('add');
    setPairForm({ ip: '', port: '', code: '' });
    setPairOpen(true);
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

  const openFile = async (path) => {
    if (!path) return;
    const bridge = window.pywebview?.api;
    if (bridge?.open_file) {
      const r = await bridge.open_file(path);
      if (r && r.ok === false) message.error(r.error || '打不开这个文件');
      return;
    }
    await openDir(path);
  };

  const deleteReceived = async (row) => {
    try {
      await api('POST', '/api/lan/inbox/delete', { tid: row.id });
      setJobs((old) => {
        const next = { ...old };
        delete next[row.id];
        return next;
      });
      await load();
      message.success('已删除该文件');
    } catch (e) {
      message.error(e.message);
    }
  };

  /** 只删传输记录（不动文件）：清掉失败/取消/已完成的历史行 */
  const deleteRecord = async (row) => {
    try {
      await api('POST', '/api/lan/transfer/delete', { tid: row.id });
      setJobs((old) => {
        const next = { ...old };
        delete next[row.id];
        return next;
      });
      await load();
      message.success('已删除记录');
    } catch (e) {
      message.error(e.message);
    }
  };

  const head = (
    <PageHead
      icon={<WifiOutlined />}
      title="局域网传输"
      sub="同一网络下把文件直接推给另一台电脑，全程不经过云端"
      acts={(
        <>
          <Tooltip title="刷新">
            <Button size="small" icon={<ReloadOutlined />} onClick={load} />
          </Tooltip>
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

  const dropMode = !running ? 'off' : (target ? 'ready' : 'no-target');

  return (
    <div className="page ln-screen">
      {head}

      <div className="ln-body">
        {stagedPaths.length > 0 && (
          <div className="card" style={{
            padding: '10px 14px', marginBottom: 10, display: 'flex',
            alignItems: 'center', justifyContent: 'space-between', gap: 12, flexWrap: 'wrap',
            borderColor: 'var(--primary)',
          }}>
            <div style={{ fontSize: 13 }}>
              <b>待发送文件（{stagedPaths.length} 个）：</b>
              <span style={{ color: 'var(--text2)' }}>
                {stagedPaths.slice(0, 3).map((p) => basename(p)).join('、')}
                {stagedPaths.length > 3 ? ` 等 ${stagedPaths.length} 个` : ''}
              </span>
            </div>
            <div style={{ display: 'flex', gap: 8 }}>
              <Button size="small" onClick={() => setStagedPaths([])}>取消</Button>
              <Button
                size="small"
                type="primary"
                disabled={!running || !target}
                onClick={async () => {
                  const list = stagedPaths;
                  setStagedPaths([]);
                  await sendPaths(list);
                }}
              >
                {!running ? '请先开启传输' : (!target ? '请先选接收设备' : `发送给 ${targetPeer?.name || '已选设备'}`)}
              </Button>
            </div>
          </div>
        )}
        <DeviceStrip
          svc={st}
          peers={peers}
          target={target}
          onSelect={(p) => setTarget((cur) => (cur === p.device_id ? '' : p.device_id))}
          onRemove={removePeer}
          onAdd={openAdd}
          onCopy={copyCode}
          onRepair={openRepair}
        />

        <div className="ln-main">
          <section className="ln-card ln-send">
            <div className="ln-card-label">
              <CloudUploadOutlined />
              发送文件
              {targetPeer ? (
                <span className="ln-target-chip">发给 {targetPeer.name}</span>
              ) : null}
            </div>
            <DropZone
              mode={dropMode}
              targetName={targetPeer?.name || targetPeer?.device_id || ''}
              dragOver={dragOver}
              onDragOver={(e) => { e.preventDefault(); setDragOver(true); }}
              onDragLeave={() => setDragOver(false)}
              onDrop={onDrop}
              onPick={pickFiles}
              onEnable={() => toggle(true)}
              onAdd={openAdd}
            />
            <InboxBar
              inbox={st?.inbox}
              count={received.length}
              bytes={receivedBytes}
              onOpen={() => openDir(st?.inbox)}
            />
          </section>

          <section className="ln-card ln-log">
            <div className="ln-card-label">
              <HistoryOutlined />
              传输记录
              <span className="ln-count">{shown.length}</span>
              <span className="ln-card-label-r">
                {runningCount ? <span className="ln-live">传输中 {runningCount}</span> : null}
                {totalBytes ? <span className="ln-total">共 {fmtSize(totalBytes)}</span> : null}
              </span>
            </div>
            <SegTabs
              size="sm"
              value={tab}
              onChange={setTab}
              ariaLabel="按方向筛选传输记录"
              items={[
                { value: 'all', label: '全部', badge: rows.length || null },
                { value: 'out', label: '发送', badge: rows.filter((r) => r.direction === 'out').length || null },
                { value: 'in', label: '接收', badge: rows.filter((r) => r.direction === 'in').length || null },
              ]}
            />
            <div className="ln-log-list">
              {shown.length ? shown.map((r) => (
                <TransferRow
                  key={r.id}
                  row={r}
                  onCancel={cancelSend}
                  onOpen={openFile}
                  onOpenDir={openDir}
                  onDelete={deleteReceived}
                  onDeleteRecord={deleteRecord}
                  onSaveInbox={async (row) => {
                    try {
                      await api('POST', '/api/inbox', {
                        source: 'lan',
                        title: `[局域网] ${row.name || '接收文件'}`.slice(0, 100),
                        text: `文件名：${row.name || ''}\n大小：${row.size || 0} B\n路径：${row.save_path || row.path || st?.inbox || ''}\n来源设备：${row.peer_name || row.peer || ''}`,
                        source_ref: String(row.id || ''),
                      });
                      message.success('已存入统一收件箱');
                    } catch (e) {
                      message.error(e.message || '存入收件箱失败');
                    }
                  }}
                />
              )) : (
                <div className="ln-log-empty">
                  <ShareAltOutlined />
                  <div className="ln-log-empty-title">
                    {tab === 'in' ? '还没有收到文件' : (tab === 'out' ? '还没有发出文件' : '还没有传输记录')}
                  </div>
                  <div className="ln-log-empty-sub">
                    在上方设备带里选一台设备，把文件拖进去就能直接推过去。
                  </div>
                </div>
              )}
            </div>
          </section>
        </div>
      </div>

      <Modal
        open={pairOpen}
        title={pairMode === 'repair' ? '重新配对' : '添加设备'}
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
            <b> 配对码</b> 填到这里。端口与配对码在对方那边是长期有效的
            （重启也不变），照抄即可——直接点对方的「复制」把整段粘进 IP 框也行，
            会自动拆开。
          </div>
          <div className="ln-pair-row">
            <Input
              placeholder="对方 IP，例如 192.168.1.20"
              value={pairForm.ip}
              onChange={(e) => onPairIpChange(e.target.value)}
            />
            <Input
              placeholder="对方端口"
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
