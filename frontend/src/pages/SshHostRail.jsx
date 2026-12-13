import { belongsToHost } from '../features/ssh/session.js';
import React, { useMemo, useState } from 'react';
import { Button, Tooltip } from 'antd';
import SearchInput from '../components/SearchInput.jsx';
import {
  DeleteOutlined, EditOutlined, PlusOutlined, SplitCellsOutlined,
} from '@ant-design/icons';

const fmtAgo = (ms) => {
  if (!ms) return '';
  const diff = Date.now() - ms;
  if (diff < 60000) return '刚刚';
  if (diff < 3600000) return `${Math.floor(diff / 60000)} 分钟前`;
  if (diff < 86400000) return `${Math.floor(diff / 3600000)} 小时前`;
  return `${Math.floor(diff / 86400000)} 天前`;
};

/* 主机列表（连接选择器与资源侧栏共用）：搜索 + 分组树，行内带
   「最近连接」时间与编辑/删除。折叠/搜索词为会话级，不持久化。
   原来树下那块独立的「最近连接」已删——同一批主机在一张表里只出现一次。
   connecting 是「连接中的主机 id 集合」：选择器一次连多台时每台各转各的。 */
export default function SshHostRail({
  hosts, sessions, connecting, onConnect, onEdit, onDelete, onNew, showNew = true,
  onNewWindow,
}) {
  const [q, setQ] = useState('');
  const [collapsed, setCollapsed] = useState({});   // {组名: bool}

  const matched = useMemo(() => {
    const kw = q.trim().toLowerCase();
    if (!kw) return hosts;
    return hosts.filter((h) =>
      [h.name, h.host, h.username].some((v) =>
        String(v || '').toLowerCase().includes(kw)));
  }, [hosts, q]);

  const groups = useMemo(() => {
    const map = new Map();
    for (const h of matched) {
      const g = (h.group_name || '').trim() || '未分组';
      if (!map.has(g)) map.set(g, []);
      map.get(g).push(h);
    }
    // 组内按最近连接排：常用的自然在上，代替单独的「最近连接」区块
    for (const list of map.values()) {
      list.sort((a, b) => (b.last_connected_at || 0) - (a.last_connected_at || 0));
    }
    return [...map.entries()].sort((a, b) => a[0].localeCompare(b[0], 'zh'));
  }, [matched]);

  const openCount = (h) => sessions.filter((s) => belongsToHost(s, h)).length;
  const isOnline = (h) => openCount(h) > 0;
  const isBusy = (h) => (connecting?.has ? connecting.has(h.id) : connecting === h.id);

  return (
    <>
      <div className="ssh-rail-search">
        <SearchInput size="small"
          placeholder="搜索主机、备注、IP…" value={q}
          onChange={(e) => setQ(e.target.value)} />
        {showNew ? (
          <Button size="small" type="text" icon={<PlusOutlined />}
            onClick={onNew} title="录入新主机" />
        ) : null}
      </div>

      <div className="ssh-rail-sec">
        {groups.map(([g, list], gi) => (
          <div key={g} className="ssh-tree-grp">
            <button type="button" className="ssh-tree-grp-head"
              onClick={() => setCollapsed((c) => ({ ...c, [g]: !c[g] }))}>
              <span className={`caret${collapsed[g] ? '' : ' open'}`}>▸</span>
              <span className="nm">{g}</span>
              <em>{list.length}</em>
            </button>
            {!collapsed[g] && list.map((h, i) => (
              <div key={h.id}
                className={`ssh-tree-host${isOnline(h) ? ' online' : ''}${isBusy(h) ? ' busy' : ''}`}
                style={{ '--stagger-i': gi * 2 + i }}
                onClick={() => onConnect(h)}
                title={`${h.username}@${h.host}:${h.port}`}>
                <span className="dot" />
                <span className="col">
                  <span className="nm">{h.name || h.host}</span>
                  <span className="addr">{h.host}:{h.port}</span>
                </span>
                {isBusy(h) ? <span className="ago busy-tx">连接中…</span>
                  : isOnline(h) ? (
                    <span className="on-tag">
                      已连接{openCount(h) > 1 ? ` ×${openCount(h)}` : ''}
                    </span>
                  )
                    : h.last_connected_at
                      ? <span className="ago">{fmtAgo(h.last_connected_at)}</span>
                      : null}
                {h.os && <em className="os">{h.os.includes('Windows') ? 'Win' : 'Linux'}</em>}
                <span className="acts" onClick={(e) => e.stopPropagation()}>
                  {onNewWindow && (
                    <Tooltip title="新开一个终端窗口（同一台服务器多会话）">
                      <Button size="small" type="text"
                        icon={<SplitCellsOutlined />}
                        onClick={() => onNewWindow(h)} />
                    </Tooltip>
                  )}
                  <Tooltip title="编辑">
                    <Button size="small" type="text" icon={<EditOutlined />}
                      onClick={() => onEdit(h)} />
                  </Tooltip>
                  <Tooltip title="删除">
                    <Button size="small" type="text" danger icon={<DeleteOutlined />}
                      onClick={() => onDelete(h)} />
                  </Tooltip>
                </span>
              </div>
            ))}
          </div>
        ))}
        {!groups.length && (
          <div className="ssh-side-empty">
            {hosts.length ? '没有匹配的主机' : '还没有主机 · 点 ＋ 新建一台'}
          </div>
        )}
      </div>
    </>
  );
}
