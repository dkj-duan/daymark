import { belongsToHost } from '../features/ssh/session.js';
import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  CloudServerOutlined, CodeOutlined, ApiOutlined, FolderOpenOutlined,
  PlusOutlined, RobotOutlined, SearchOutlined, SettingOutlined,
  DisconnectOutlined, ReloadOutlined, AppstoreOutlined,
  ContainerOutlined, ThunderboltOutlined,
} from '@ant-design/icons';
import { Hi } from '../lib/search.jsx';

/* SSH 页内命令面板：主机 / 快捷命令 / 页面动作，纯本地过滤。
   视觉与交互复用全局 cmdk 体系（↑↓ 选择 · Enter 执行 · Esc 关闭）。 */
export default function SshSearchPalette({
  open, onClose, hosts, sessions, snips, activeId,
  onConnect, onSendSnip, actions,
}) {
  const [q, setQ] = useState('');
  const [active, setActive] = useState(0);
  const inputRef = useRef(null);

  useEffect(() => {
    if (open) {
      setQ('');
      setActive(0);
      setTimeout(() => inputRef.current?.focus(), 30);
    }
  }, [open]);

  const items = useMemo(() => {
    const key = q.trim().toLowerCase();
    const hit = (s) => String(s || '').toLowerCase().includes(key);
    const out = [];
    for (const h of hosts) {
      if (!key || hit(h.name) || hit(h.host) || hit(h.username)
        || hit(h.group_name)) {
        const live = sessions.find((s) => belongsToHost(s, h));
        out.push({
          id: `host-${h.id}`, type: '主机', icon: <CloudServerOutlined />,
          title: h.name, sub: `${h.username}@${h.host}:${h.port}`
            + (h.group_name ? ` · ${h.group_name}` : '')
            + (live ? ' · 已连接' : ''),
          run: () => onConnect(h),
        });
      }
    }
    if (activeId) {
      for (const s of snips) {
        if (!key || hit(s.name) || hit(s.command)) {
          out.push({
            id: `snip-${s.id}`, type: '命令', icon: <CodeOutlined />,
            title: s.name, sub: s.command, run: () => onSendSnip(s.command),
          });
        }
      }
    }
    for (const a of actions) {
      if (!key || hit(a.title) || hit(a.sub || '')) {
        out.push({ id: `act-${a.id}`, type: '操作', icon: a.icon, title: a.title, sub: a.sub, run: a.run });
      }
    }
    return out.slice(0, 14);
  }, [q, hosts, sessions, snips, activeId, onConnect, onSendSnip, actions]);

  useEffect(() => { setActive(0); }, [q]);

  const commit = useCallback((item) => {
    if (!item) return;
    onClose();
    item.run?.();
  }, [onClose]);

  useEffect(() => {
    if (!open) return undefined;
    const onKey = (e) => {
      if (e.key === 'Escape') {
        e.preventDefault();
        onClose();
      } else if (e.key === 'ArrowDown') {
        e.preventDefault();
        setActive((i) => Math.min(items.length - 1, i + 1));
      } else if (e.key === 'ArrowUp') {
        e.preventDefault();
        setActive((i) => Math.max(0, i - 1));
      } else if (e.key === 'Enter') {
        e.preventDefault();
        commit(items[active]);
      }
    };
    document.addEventListener('keydown', onKey, true);
    return () => document.removeEventListener('keydown', onKey, true);
  }, [open, items, active, commit, onClose]);

  if (!open) return null;

  return (
    <div className="cmdk-overlay" role="presentation" onMouseDown={(e) => {
      if (e.target === e.currentTarget) onClose();
    }}>
      <div className="cmdk card" role="dialog" aria-modal="true" aria-label="SSH 搜索">
        <div className="cmdk-input-row">
          <SearchOutlined className="cmdk-ico" />
          <input
            ref={inputRef}
            value={q}
            onChange={(e) => setQ(e.target.value)}
            placeholder="搜索主机、快捷命令或操作…"
            aria-label="SSH 搜索"
          />
          <kbd className="cmdk-kbd">Esc</kbd>
        </div>
        <div className="cmdk-list">
          {items.length === 0 && (
            <div className="cmdk-empty">没有匹配的主机、命令或操作</div>
          )}
          {items.map((it, idx) => (
            <button
              key={it.id}
              type="button"
              className={`cmdk-item${idx === active ? ' active' : ''}`}
              onMouseEnter={() => setActive(idx)}
              onClick={() => commit(it)}
            >
              <span className="cmdk-item-ico">{it.icon}</span>
              <span className="cmdk-item-body">
                <span className="cmdk-item-title"><Hi text={it.title} q={q.trim()} /></span>
                <span className="cmdk-item-sub"><Hi text={it.sub} q={q.trim()} /></span>
              </span>
              <span className="cmdk-item-type">{it.type}</span>
            </button>
          ))}
        </div>
        <div className="cmdk-foot">
          <span>↑↓ 选择</span>
          <span>Enter 执行</span>
          <span>Esc 关闭</span>
        </div>
      </div>
    </div>
  );
}

/* 页面动作清单：工具栏与搜索面板共用一份定义 */
export const SSH_ACTIONS = {
  newHost: { id: 'new-host', title: '新建连接', sub: '添加服务器', icon: <PlusOutlined /> },
  inspect: { id: 'batch-inspect', title: '批量多机巡检', sub: '一键多机只读巡检并汇总状态表', icon: <ThunderboltOutlined /> },
  info: { id: 'info', title: '服务器信息', sub: '概要 / 仪表 / 连接统计 / 容器服务', icon: <AppstoreOutlined /> },
  services: { id: 'services', title: '容器与服务', sub: 'Docker 容器 / Systemd 服务状态、日志与重启', icon: <ContainerOutlined /> },
  sftp: { id: 'sftp', title: 'SFTP 文件', sub: '浏览与传输远端文件', icon: <FolderOpenOutlined /> },
  forward: { id: 'forward', title: '端口转发', sub: '本地隧道管理', icon: <ApiOutlined /> },
  ai: { id: 'ai', title: 'AI 运维助手', sub: '排查问答与命令建议', icon: <RobotOutlined /> },
  settings: { id: 'settings', title: '打开设置', sub: 'SSH 与应用设置', icon: <SettingOutlined /> },
  reconnect: { id: 'reconnect', title: '重连当前会话', sub: '按原参数重新握手', icon: <ReloadOutlined /> },
  disconnect: { id: 'disconnect', title: '断开当前会话', sub: '关闭终端连接', icon: <DisconnectOutlined /> },
};
