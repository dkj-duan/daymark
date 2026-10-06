import React, { useCallback, useEffect, useRef, useState } from 'react';
import { App as AntApp, Button, Select, Tooltip } from 'antd';
import {
  ApiOutlined, CloseOutlined, LinkOutlined, PlusOutlined, ReloadOutlined,
} from '@ant-design/icons';
import { api } from './api.js';
import TermStreamSanitizer from './ssh-sanitizer.js';
import { getStoredTheme } from './util.js';

function closeWin() {
  if (window.pywebview?.api?.close_ssh_quick) window.pywebview.api.close_ssh_quick();
  else window.close();
}

/* SSH 快捷终端小窗：热键呼出即用，会话与主窗口共享（后端会话管理器在
   HTTP 服务层，小窗只是又一个「客户端」）。单会话附着：顶部切换会话/主机，
   Esc 隐藏窗口（会话保活），再呼出继续。 */
export default function SshQuick() {
  const { message } = AntApp.useApp();
  const [hosts, setHosts] = useState([]);
  const [sessions, setSessions] = useState([]);       // 活会话（服务端为准）
  const [activeId, setActiveId] = useState('');
  const [connecting, setConnecting] = useState('');   // 正在连接的 host_id
  const [needAuth, setNeedAuth] = useState(false);
  const boxRef = useRef(null);

  const termsRef = useRef({});
  const sinceRef = useRef({});
  const activeRef = useRef('');
  const sessionsRef = useRef([]);
  const sendRef = useRef(null);
  const resizeRef = useRef(null);
  const pendingRef = useRef({});
  const pollAbort = useRef(null);
  sessionsRef.current = sessions;
  activeRef.current = activeId;

  const writeB64 = useCallback((sid, b64) => {
    const t = termsRef.current[sid];
    if (!t || !b64) return;
    t.sanitizer ??= new TermStreamSanitizer();
    const bytes = t.sanitizer.feed(Uint8Array.from(atob(b64), (ch) => ch.charCodeAt(0)));
    if (bytes.length) t.term.write(bytes);
  }, []);

  const dropSession = useCallback((sid) => {
    sessionsRef.current = sessionsRef.current.filter((x) => x.id !== sid);
    setSessions(sessionsRef.current);
    setActiveId((cur) => (cur === sid ? '' : cur));
  }, []);

  /* 单会话长轮询：常驻循环，跟随 activeId 重启 */
  useEffect(() => {
    if (!activeId) return undefined;
    const sid = activeId;
    if (sinceRef.current[sid] == null) sinceRef.current[sid] = 0;
    let stop = false;
    const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
    (async () => {
      while (!stop) {
        try {
          const d = await api('GET',
            `/api/ssh/output?session_id=${encodeURIComponent(sid)}&since=${sinceRef.current[sid] ?? 0}&wait=6`);
          if (stop) break;
          if (d.closed) {           // 先交付尾部数据再收
            if (d.data) writeB64(sid, d.data);
            dropSession(sid);
            break;
          }
          try {
            if (d.data) writeB64(sid, d.data);
            sinceRef.current[sid] = d.index ?? sinceRef.current[sid] ?? 0;
          } catch { /* 渲染失败：since 不动，下轮重取 */ }
        } catch {
          if (stop) break;
          dropSession(sid);
          break;
        }
      }
    })();
    return () => { stop = true; };
  }, [activeId, dropSession, writeB64]);

  /* 按键发送（在途合并，同主窗口策略） */
  const sendToSession = useCallback((sid, data) => {
    if (!sid || data == null) return;
    const st = pendingRef.current[sid]
      || (pendingRef.current[sid] = { buf: '', inflight: false });
    st.buf += data;
    if (st.inflight) return;
    st.inflight = true;
    const flush = () => {
      const payload = st.buf;
      st.buf = '';
      api('POST', '/api/ssh/input', { session_id: sid, data: payload })
        .catch((e) => {
          if (String(e.message || '').includes('连接已断开')
            || String(e.message || '').includes('会话不存在')) {
            dropSession(sid);
            message.warning('连接已断开');
          }
        })
        .finally(() => { if (st.buf) flush(); else st.inflight = false; });
    };
    flush();
  }, [dropSession, message]);

  sendRef.current = sendToSession;
  resizeRef.current = (sid, cols, rows) => {
    api('POST', '/api/ssh/resize', { session_id: sid, cols, rows }).catch(() => {});
  };

  const onTermReady = useCallback((sid, term, fit) => {
    termsRef.current[sid] = { term, fit };
  }, []);
  const onTermDispose = useCallback((sid) => {
    delete termsRef.current[sid];
  }, []);

  /* ── 初始化：鉴权检查 + 主机/会话加载 + 自动附着/回连 ── */
  const loadSessions = useCallback(async () => {
    try {
      const d = await api('GET', '/api/ssh/sessions');
      const live = (d.sessions || []).filter((s) => !s.closed);
      sessionsRef.current = live;
      setSessions(live);
      setActiveId((cur) => cur || live[0]?.id || '');
      return live;
    } catch { return []; }
  }, []);

  const doConnect = useCallback(async (host) => {
    setConnecting(host.id);
    try {
      const d = await api('POST', '/api/ssh/connect', { host_id: host.id });
      sinceRef.current[d.id] = 0;
      const live = await loadSessions();
      setActiveId(d.id);
      message.success(`已连接 ${d.label}`);
      // 新会话不在 live 列表也无妨：setSessions 由 loadSessions 完成，
      // activeId 已指向它
      void live;
    } catch (e) {
      message.error(e.message || '连接失败', 4);
    } finally {
      setConnecting('');
    }
  }, [loadSessions, message]);

  useEffect(() => {
    (async () => {
      try {
        const s = await api('GET', '/api/session');
        if (s.auth_required && !s.authed) { setNeedAuth(true); return; }
      } catch { /* 无鉴权端点异常按未设密码处理 */ }
      try {
        const d = await api('GET', '/api/ssh/hosts');
        const hosts = d.hosts || [];
        setHosts(hosts);
        const live = await loadSessions();
        if (live.length) return;                    // 有活会话 → 自动附着第一个
        // 没有会话：自动回连最近使用的主机
        const last = [...hosts]
          .sort((a, b) => (b.last_connected_at || 0) - (a.last_connected_at || 0))[0];
        if (last) {
          if (last.auth_type === 'password' && !last.has_password) return;
          void (async () => {
            setConnecting(last.id);
            try {
              const d2 = await api('POST', '/api/ssh/connect', { host_id: last.id });
              sinceRef.current[d2.id] = 0;
              const live2 = await loadSessions();
              setActiveId(live2.length ? live2[live2.length - 1].id : d2.id);
            } catch { /* 连不上就停在欢迎页 */ }
            finally { setConnecting(''); }
          })();
        }
      } catch { /* ignore */ }
    })();
  }, [loadSessions]);

  /* 隐藏 = 再按一次呼出热键（Quake 式切换，实现在弹窗层 WebviewFeaturePopup）。
     小窗内不监听 Esc：vim 等全屏程序里 Esc 是刚需键，不能被小窗抢走。 */

  /* 切换/连接后滚到最新 & 重算尺寸 */
  useEffect(() => {
    if (!activeId) return;
    const t = setTimeout(() => {
      try { termsRef.current[activeId]?.fit?.fit(); } catch { /* ignore */ }
    }, 80);
    return () => clearTimeout(t);
  }, [activeId]);

  /* Select 选项：活会话（可附着） + 主机（可新连） */
  const sessOptions = sessions.map((s) => ({
    value: `s:${s.id}`, label: `● ${s.label}`, live: true, sid: s.id,
  }));
  const hostOptions = hosts
    .filter((h) => !(h.auth_type === 'password' && !h.has_password))
    .filter((h) => !sessions.some((s) => s.label === h.name
      || s.label === `${h.username}@${h.host}`))
    .map((h) => ({
      value: `h:${h.id}`, label: `＋ ${h.name || h.host}`, host: h,
    }));

  const onPick = (v) => {
    if (v.startsWith('s:')) { setActiveId(v.slice(2)); return; }
    if (v.startsWith('h:')) {
      const host = hosts.find((h) => `h:${h.id}` === v);
      if (host) doConnect(host);
    }
  };

  const activeSess = sessions.find((s) => s.id === activeId);

  return (
    <div ref={boxRef} className="sshq">
      <div className="sshq-bar">
        <span className={`dot${activeSess ? ' on' : ''}`} />
        <Select
          className="sshq-pick"
          size="small"
          placeholder={connecting ? '连接中…' : '选择会话或主机'}
          value={activeId ? `s:${activeId}` : undefined}
          options={[...sessOptions, ...hostOptions]}
          onChange={onPick}
          notFoundContent="暂无会话与主机"
          popupMatchSelectWidth={false}
        />
        <Tooltip title="刷新会话与主机">
          <Button size="small" type="text" icon={<ReloadOutlined />}
            onClick={async () => {
              try {
                const d = await api('GET', '/api/ssh/hosts');
                setHosts(d.hosts || []);
              } catch { /* ignore */ }
              await loadSessions();
            }} />
        </Tooltip>
        {activeSess && (
          <Tooltip title={`断开 ${activeSess.label}`}>
            <Button size="small" type="text" danger icon={<LinkOutlined />}
              onClick={async () => {
                try { await api('POST', '/api/ssh/close', { session_id: activeId }); } catch { /* ignore */ }
                dropSession(activeId);
              }} />
          </Tooltip>
        )}
        <span className="flex1" />
        <Tooltip title="在主窗口打开完整 SSH 工作台">
          <Button size="small" type="text" icon={<ApiOutlined />}
            onClick={() => window.pywebview?.api?.activate?.()} />
        </Tooltip>
        <Tooltip title="隐藏（Esc）· 会话保活">
          <Button size="small" type="text" icon={<CloseOutlined />} onClick={closeWin} />
        </Tooltip>
      </div>

      <div className="sshq-term">
        {sessions.map((s) => (
          <div key={s.id} className={`sshq-term-box${activeId === s.id ? ' active' : ''}`}>
            <SshTerm
              sid={s.id} active={activeId === s.id}
              onReady={onTermReady} onDispose={onTermDispose}
              sendRef={sendRef} resizeRef={resizeRef} />
          </div>
        ))}
        {!sessions.length && (
          <div className="sshq-empty">
            {needAuth ? '请先在主窗口登录后再使用快捷终端'
              : connecting ? '正在连接最近使用的服务器…'
                : hosts.length ? '从上方选择主机连接'
                  : (hosts.length === 0 && !connecting) ? '还没有已保存的主机，先在主窗口添加'
                    : ''}
          </div>
        )}
      </div>
    </div>
  );
}

/* xterm 终端视图：与主窗口同款生命周期（挂载创建一次，卸载销毁） */
function SshTerm({ sid, active, onReady, onDispose, sendRef, resizeRef }) {
  const boxRef = useRef(null);
  useEffect(() => {
    let term;
    let fit;
    let ro;
    (async () => {
      const [{ Terminal }, { FitAddon }] = await Promise.all([
        import('@xterm/xterm'), import('@xterm/addon-fit'),
      ]);
      await import('@xterm/xterm/css/xterm.css');
      // 终端配色跟随项目主题（挂载时读取；浅色=白底深字，深色=现款）
      const dark = getStoredTheme() === 'dark';
      term = new Terminal({
        fontFamily: 'ui-monospace, Consolas, "Courier New", monospace',
        fontSize: 12.5, cursorBlink: true, scrollback: 3000,
        theme: dark ? {
          background: '#171a21', foreground: '#e8eaed',
          cursor: '#3b82f6', selectionBackground: 'rgba(59, 130, 246, 0.4)',
        } : {
          background: '#ffffff', foreground: '#1d2129',
          cursor: '#2563eb', selectionBackground: 'rgba(37, 99, 235, 0.25)',
        },
      });
      fit = new FitAddon();
      term.loadAddon(fit);
      term.open(boxRef.current);
      try { fit.fit(); } catch { /* ignore */ }
      term.onData((data) => sendRef.current?.(sid, data));
      term.onResize(({ cols, rows }) => resizeRef.current?.(sid, cols, rows));
      onReady(sid, term, fit);
      ro = new ResizeObserver(() => { try { fit.fit(); } catch { /* ignore */ } });
      ro.observe(boxRef.current);
    })();
    return () => {
      ro?.disconnect();
      try { term?.dispose(); } catch { /* ignore */ }
      onDispose(sid);
    };
  }, [sid, onReady, onDispose, sendRef, resizeRef]);

  return (
    <div ref={boxRef}
      className={`sshq-xterm${active ? ' active' : ''}`}
      style={{ display: active ? 'block' : 'none', height: '100%' }} />
  );
}
