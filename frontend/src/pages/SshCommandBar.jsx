import React, { useEffect, useRef, useState } from 'react';
import { App as AntApp, Button, Input } from 'antd';
import { DeleteOutlined, HistoryOutlined, SendOutlined } from '@ant-design/icons';
import { api } from '../lib/api.js';
import { guardedSend } from '../features/ssh/sshGuard.js';
import { isProdEnv } from '../features/ssh/sshEnv.js';

const HKEY = 'vigil_ssh_cmdhist';
const HMAX = 50;
const CLOSE_DELAY = 150;          // 失焦后延迟关闭：给「点历史条目/删除按钮」留出鼠标落点

const loadHist = () => {
  try { return JSON.parse(localStorage.getItem(HKEY) || '[]'); }
  catch { return []; }
};

/**
 * 底部命令中心：辅助输入（Enter 发到终端）+ 联想面板（快捷命令 / 历史）。
 * 与终端的分工（界面文案也照此说破）：终端里直接打字、Tab 补全与控制键
 * 原样透传；本条适合粘贴长命令、中文输入、复用快捷命令与历史——
 * **只点「历史」才出面板**（聚焦不自动弹，避免抢输入）；点条目填入，
 * Esc 关闭；面板开着时 ↑↓ 移动、Enter 填入、输入即过滤。
 */
export default function SshCommandBar({
  sessionId, sessionName, drafts, snips = [], sendToTerminal, broadcastCount = 0, envTag = '',
}) {
  const isProd = isProdEnv(envTag);
  const { message, modal } = AntApp.useApp();
  const [val, setValue] = useState(() => drafts?.current.get(sessionId) || '');
  const current = useRef(true);
  useEffect(() => {
    current.current = true;
    return () => { current.current = false; };
  }, []);
  const setVal = text => {
    if (text) drafts?.current.set(sessionId, text);
    else drafts?.current.delete(sessionId);
    setValue(text);
  };
  const [hist, setHist] = useState(loadHist);
  const [open, setOpen] = useState(false);
  const [active, setActive] = useState(-1);   // 键盘高亮的联想要目（列表下标，-1 = 无）
  const inputRef = useRef(null);
  const barRef = useRef(null);
  const sugRef = useRef(null);
  const closeTimer = useRef(null);
  const kbNav = useRef(false);   // 高亮是否来自 ↑↓（只有键盘明确选择过，Enter 才是「填入」）

  /* 历史读写统一以 localStorage 为基（read-modify-write），
     避免与 SshPage.appendCmdHist（快捷命令旁路写入）互相覆盖。 */
  const persistHist = (next) => {
    const trimmed = next.slice(0, HMAX);
    try { localStorage.setItem(HKEY, JSON.stringify(trimmed)); } catch { /* ignore */ }
    setHist(trimmed);
  };

  const pushHist = (cmd) => {
    const t = cmd.trim();
    if (!t) return;
    const prev = loadHist();
    persistHist([t, ...prev.filter((x) => x !== t)]);
  };

  const send = () => {
    const t = val.replace(/\n+$/, '');
    if (!t.trim()) return;
    if (!sessionId) { message.warning('请先连接服务器'); return; }
    // 危险命令护栏：命中给确认弹窗（生产环境升级为强确认）
    guardedSend({
      api, modal, command: t,
      isProd,
      hostLabel: sessionName || '',
      send: (cmd) => {
        if (!current.current) {
          message.warning('会话已切换，命令未发送');
          return;
        }
        sendToTerminal(`${cmd}\n`);
        pushHist(cmd);
        setVal('');
      },
    });
  };

  /* 失焦关闭必须可取消：blur 挂 150ms 定时器（鼠标还没落到面板上），
     打开时 / 重新聚焦时 / 卸载时都要 clearTimeout——否则会留下孤儿定时器，
     到点把刚打开的面板又关掉（「点了历史闪一下就没」，用户只能连点）。 */
  const clearCloseTimer = () => {
    if (closeTimer.current != null) {
      clearTimeout(closeTimer.current);
      closeTimer.current = null;
    }
  };

  const scheduleClose = (related) => {
    clearCloseTimer();
    closeTimer.current = setTimeout(() => {
      closeTimer.current = null;
      const bar = barRef.current;
      // 焦点还留在命令栏内（点历史条目/删除按钮/自己再聚焦）就不关
      if (bar && (related?.isConnected ? bar.contains(related) : false)) return;
      if (bar && bar.contains(document.activeElement)) return;
      setOpen(false);
    }, CLOSE_DELAY);
  };

  useEffect(() => clearCloseTimer, []);

  const kw = val.trim().toLowerCase();
  // 面板克制：少列几条，高度也压过（见 ssh.css .ssh-cmdsug）
  const snipItems = (snips || []).filter((s) =>
    !kw || `${s.name || ''} ${s.command || ''}`.toLowerCase().includes(kw)).slice(0, 6);
  const histItems = hist.filter((c) => !kw || c.toLowerCase().includes(kw)).slice(0, 14);

  /* 只要开着就渲染面板：有关键字没命中时也留住面板（否则关键字打到一半面板消失，
     想按 Esc/回删都没地方）；空态与「无匹配」在面板里各有一行可读文案。 */
  const showSug = open;
  /* 平铺的可键盘选条目：先快捷命令、后历史（与面板里的渲染顺序一致） */
  const flatPick = [
    ...snipItems.map((s) => s.command || ''),
    ...histItems,
  ];
  const canSug = open && flatPick.length > 0;

  /* 过滤词/开合一变，键盘高亮就复位（别让旧下标落到同长度的新列表上）；
     同时清掉「来自键盘」的标记，避免这条输入历史把 Enter 语义留在「填入」 */
  useEffect(() => { kbNav.current = false; setActive(-1); }, [kw, open]);

  /* 高亮条目滚进视野（面板内滚动；不带动画，别用 smooth 抢滚动） */
  useEffect(() => {
    if (!canSug || active < 0) return;
    const el = sugRef.current?.querySelector?.(`[data-idx="${active}"]`);
    el?.scrollIntoView?.({ block: 'nearest' });
  }, [active, canSug]);

  /* 鼠标划过只作视觉反馈：高亮可以跟随，但不算「用户选过」 */
  const hoverPick = (i) => { kbNav.current = false; setActive(i); };

  /* 选中即收面板：填进输入框后把焦点还给输入框（此时 Enter 直接发送），
     面板留着只会挡住终端——用户点历史本意是「用这条」，不是「继续浏览」。 */
  const pick = (text) => {
    setVal(text);
    setOpen(false);
    setActive(-1);
    kbNav.current = false;
    inputRef.current?.focus();
  };
  const removeHist = (cmd) => persistHist(loadHist().filter((x) => x !== cmd));

  const onBarBlur = (e) => {
    // relatedTarget 可能就是栏内元素（冒泡上来时 currentTarget 不同），用 contains 统一判定
    if (e.currentTarget.contains(e.relatedTarget)) return;
    scheduleClose(e.relatedTarget);
  };

  /* 键盘：面板开着时 ↑↓ 移动高亮、Enter 填入、Esc 关闭——提示行只写这里真正做的三件事。
     Enter 只在「用 ↑↓ 明确选过」之后才是「填入」；鼠标划过的高亮只是视觉反馈，
     不许劫持 Enter（否则鼠标路过面板时按 Enter 会把候选覆盖掉用户刚敲的命令、
     还发不出去——旧版 Enter 恒为「发送」，这是不能回退的主路径）。 */
  const onKeyDown = (e) => {
    if (e.nativeEvent.isComposing || e.keyCode === 229) return;
    if (e.key === 'Escape') { clearCloseTimer(); setOpen(false); setActive(-1); kbNav.current = false; return; }
    if (e.key !== 'ArrowDown' && e.key !== 'ArrowUp' && e.key !== 'Enter') return;
    if (!canSug) {
      if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); send(); }
      return;
    }
    const n = flatPick.length;
    const cur = (kbNav.current && active >= 0 && active < n) ? active : -1;
    if (e.key === 'ArrowDown') {
      e.preventDefault();
      kbNav.current = true;
      setActive((v) => (v < 0 || v + 1 >= n ? 0 : v + 1));
    } else if (e.key === 'ArrowUp') {
      e.preventDefault();
      kbNav.current = true;
      setActive((v) => (v <= 0 ? n - 1 : v - 1));
    } else if (!e.shiftKey) {
      e.preventDefault();
      if (cur >= 0) pick(flatPick[cur]);
      else send();
    }
  };

  return (
    <div className={`ssh-cmdbar${broadcastCount > 1 ? ' is-broadcast' : ''}${isProd ? ' is-prod' : ''}`} ref={barRef} onBlur={onBarBlur}
      title={isProd ? '当前是生产环境会话，请谨慎执行变更命令' : '辅助输入：适合粘贴长命令、中文输入；终端里直接打字、Tab 补全与控制键照常'}>
      <span className="prompt">{broadcastCount > 1 ? '⇄' : '❯'}</span>
      {isProd && <span className="ssh-cmdbar-prod">生产</span>}
      <Input.TextArea
        ref={inputRef}
        value={val}
        placeholder={broadcastCount > 1
          ? `广播命令到全部 ${broadcastCount} 个分屏终端，Enter 同步发送…`
          : `输入命令，Enter 发送到 ${sessionName || '当前终端'}`}
        autoSize={{ minRows: 1, maxRows: 4 }}
        disabled={!sessionId}
        onChange={(e) => setVal(e.target.value)}
        /* 聚焦不弹面板：只点「历史」才开（onMouseDown 原子开合，见下） */
        onFocus={clearCloseTimer}
        onKeyDown={onKeyDown}
      />
      <Button size="small" type="text" icon={<HistoryOutlined />} title="快捷命令与历史"
        onMouseDown={(e) => {
          /* 开合收成一个原子动作：mousedown 早于 blur/click。
             preventDefault 既阻止按钮抢焦点，也让输入框不进入 blur→重新 focus 的抖动链。 */
          e.preventDefault();
          clearCloseTimer();
          setOpen((v) => !v);
          // 打开后聚焦输入框，方便立刻打字过滤
          if (!open) requestAnimationFrame(() => inputRef.current?.focus());
        }}
        onClick={() => { clearCloseTimer(); inputRef.current?.focus(); }}>历史</Button>
      <Button size="small" type="primary" icon={<SendOutlined />}
        disabled={!sessionId} onClick={send} />
      {showSug && (
        <div className="ssh-cmdsug" ref={sugRef}>
          <div className="sug-body">
            {snipItems.length > 0 && (
              <div className="sug-sec">
                <div className="grp"><span>快捷命令</span><b>{snipItems.length}</b></div>
                {snipItems.map((s, i) => (
                  <div key={`s${i}`} className={`row${active === i ? ' on' : ''}`}>
                    <button type="button" className="pick" title={s.command}
                      data-idx={i}
                      onMouseDown={(e) => e.preventDefault()}
                      onMouseEnter={() => hoverPick(i)}
                      onMouseLeave={() => setActive((v) => (v === i ? -1 : v))}
                      onClick={() => pick(s.command || '')}>
                      <span className="nm">{s.name || '未命名'}</span>
                      {/* 类名别用 .cmd：启动器命令栏有全局 .cmd（padding 0 54px 0 20px），
                          会把这里的行撑到 58px（2026-11 实测，历史面板一次只能看 5 条） */}
                      <span className="cmdt">{s.command}</span>
                    </button>
                  </div>
                ))}
              </div>
            )}
            <div className="sug-sec">
              <div className="grp"><span>历史</span><b>{histItems.length}</b></div>
              {histItems.length === 0 ? (
                <div className="sug-empty">{hist ? '没有匹配的命令历史' : '还没有命令历史'}</div>
              ) : histItems.map((c, i) => (
                <div key={`h${i}`} className={`row${active === snipItems.length + i ? ' on' : ''}`}>
                  <span className="idx">{i + 1}</span>
                  <button type="button" className="pick" title={c}
                    data-idx={snipItems.length + i}
                    onMouseDown={(e) => e.preventDefault()}
                    onMouseEnter={() => hoverPick(snipItems.length + i)}
                    onMouseLeave={() => setActive((v) => (v === snipItems.length + i ? -1 : v))}
                    onClick={() => pick(c)}>
                    <span className="cmdt">{c}</span>
                  </button>
                  <Button size="small" type="text" danger icon={<DeleteOutlined />}
                    title="删除这条历史"
                    onMouseDown={(e) => e.preventDefault()}
                    onClick={() => removeHist(c)} />
                </div>
              ))}
            </div>
          </div>
          {canSug && (
            <div className="sug-foot">↑↓ 选择 · Enter 填入并收起 · Esc 关闭</div>
          )}
        </div>
      )}
    </div>
  );
}
