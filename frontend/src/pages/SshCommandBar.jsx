import React, { useEffect, useRef, useState } from 'react';
import { App as AntApp, Button, Input, Popover } from 'antd';
import { DeleteOutlined, HistoryOutlined, SendOutlined } from '@ant-design/icons';

const HKEY = 'vigil_ssh_cmdhist';
const HMAX = 50;

const loadHist = () => {
  try { return JSON.parse(localStorage.getItem(HKEY) || '[]'); }
  catch { return []; }
};

/* 底部命令栏：辅助输入（Enter 发到终端）+ 最近命令历史（localStorage 50 条）。
   xterm 直接打字不受影响；本组件只提供「粘长命令/重发历史」的便利入口。 */
export default function SshCommandBar({ sessionId, sendToTerminal }) {
  const { message } = AntApp.useApp();
  const [val, setVal] = useState('');
  const [hist, setHist] = useState(loadHist);
  const inputRef = useRef(null);

  useEffect(() => {
    try { localStorage.setItem(HKEY, JSON.stringify(hist.slice(0, HMAX))); }
    catch { /* ignore */ }
  }, [hist]);

  const pushHist = (cmd) => {
    const t = cmd.trim();
    if (!t) return;
    setHist((prev) => [t, ...prev.filter((x) => x !== t)].slice(0, HMAX));
  };

  const send = () => {
    const t = val.replace(/\n+$/, '');
    if (!t.trim()) return;
    if (!sessionId) { message.warning('请先连接服务器'); return; }
    sendToTerminal(`${t}\n`);
    pushHist(t);
    setVal('');
  };

  return (
    <div className="ssh-cmdbar">
      <span className="prompt">❯</span>
      <Input.TextArea
        ref={inputRef}
        value={val}
        placeholder="输入命令，按 Enter 发送…"
        autoSize={{ minRows: 1, maxRows: 4 }}
        disabled={!sessionId}
        onChange={(e) => setVal(e.target.value)}
        onPressEnter={(e) => {
          if (!e.shiftKey) { e.preventDefault(); send(); }
        }}
      />
      <Popover trigger="click" placement="topRight" content={
        <div className="ssh-cmdhist">
          {hist.length ? hist.map((c, i) => (
            <div key={`${c}-${i}`} className="row">
              <button type="button" className="pick" onClick={() => {
                setVal(c);
                inputRef.current?.focus();
              }}>{c}</button>
              <Button size="small" type="text" danger icon={<DeleteOutlined />}
                onClick={() => setHist((p) => p.filter((_, j) => j !== i))} />
            </div>
          )) : <div className="empty">还没有命令历史</div>}
        </div>
      }>
        <Button size="small" type="text" icon={<HistoryOutlined />}>历史</Button>
      </Popover>
      <Button size="small" type="primary" icon={<SendOutlined />}
        disabled={!sessionId} onClick={send} />
    </div>
  );
}
