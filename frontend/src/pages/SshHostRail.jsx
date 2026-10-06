import React, { useMemo, useState } from 'react';
import { Button, Input, Tooltip } from 'antd';
import { DeleteOutlined, EditOutlined, PlusOutlined, SearchOutlined } from '@ant-design/icons';

const fmtAgo = (ms) => {
  if (!ms) return '';
  const diff = Date.now() - ms;
  if (diff < 60000) return '刚刚';
  if (diff < 3600000) return `${Math.floor(diff / 60000)} 分钟前`;
  if (diff < 86400000) return `${Math.floor(diff / 3600000)} 小时前`;
  return `${Math.floor(diff / 86400000)} 天前`;
};

/* 左栏：搜索 + 主机分组树 + 最近连接。折叠/搜索词为会话级，不持久化。 */
export default function SshHostRail({
  hosts, sessions, connecting, onConnect, onEdit, onDelete, onNew,
}) {
  const [q, setQ] = useState('');
  const [collapsed, setCollapsed] = useState({});   // {组名: bool}

  const onlineLabels = useMemo(
    () => new Set(sessions.filter((s) => !s.closed).map((s) => s.label)),
    [sessions]);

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
    return [...map.entries()].sort((a, b) => a[0].localeCompare(b[0], 'zh'));
  }, [matched]);

  const recent = useMemo(
    () => [...hosts].sort((a, b) =>
      (b.last_connected_at || 0) - (a.last_connected_at || 0)).slice(0, 6),
    [hosts]);

  const isOnline = (h) => onlineLabels.has(h.name)
    || onlineLabels.has(`${h.username}@${h.host}`);

  return (
    <>
      <div className="ssh-rail-search">
        <Input size="small" prefix={<SearchOutlined />} allowClear
          placeholder="搜索主机、备注、IP…" value={q}
          onChange={(e) => setQ(e.target.value)} />
        <Button size="small" type="text" icon={<PlusOutlined />}
          onClick={onNew} title="新建连接" />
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
                className={`ssh-tree-host${isOnline(h) ? ' online' : ''}${connecting === h.id ? ' busy' : ''}`}
                style={{ '--stagger-i': gi * 2 + i }}
                onClick={() => onConnect(h)}
                title={`${h.username}@${h.host}:${h.port}`}>
                <span className="dot" />
                <span className="col">
                  <span className="nm">{h.name || h.host}</span>
                  <span className="addr">{h.host}:{h.port}</span>
                </span>
                {h.os && <em className="os">{h.os.includes('Windows') ? 'Win' : 'Linux'}</em>}
                <span className="acts" onClick={(e) => e.stopPropagation()}>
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
        {!groups.length && <div className="ssh-side-empty">没有匹配的主机</div>}
      </div>

      {!!recent.length && (
        <div className="ssh-rail-sec">
          <div className="ssh-grp"><span>最近连接</span></div>
          {recent.map((h, i) => (
            <button key={h.id} type="button" className="ssh-recent"
              style={{ '--stagger-i': i }}
              onClick={() => onConnect(h)}>
              <span className="nm">{h.name || h.host}</span>
              <span className="ago">{fmtAgo(h.last_connected_at)}</span>
            </button>
          ))}
        </div>
      )}
    </>
  );
}
