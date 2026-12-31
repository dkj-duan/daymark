import React, { useMemo, useState } from 'react';
import { Button, Dropdown, Empty, Select, Tag, Tooltip } from 'antd';
import {
  AppstoreOutlined, ArrowRightOutlined, CloudServerOutlined, CodeOutlined, CopyOutlined,
  DeleteOutlined, EditOutlined, FolderOutlined, HistoryOutlined, ImportOutlined, KeyOutlined, LinkOutlined,
  LockOutlined, MoreOutlined, PlusOutlined, StarFilled, StarOutlined,
} from '@ant-design/icons';
import SearchInput from '../../components/SearchInput.jsx';
import { fmtAgo, fmtDay } from '../../lib/util.js';
import { belongsToHost } from './session.js';
import { envMeta } from './sshEnv.js';
import { groupOf, hostRows, readPref, writePref } from './workspace.js';

function address(h) {
  const host = h.host.includes(':') && !h.host.startsWith('[') ? '[' + h.host + ']' : h.host;
  return h.username + '@' + host + ':' + h.port;
}

export default function HostLibrary({ hosts, sessions, connecting, onConnect, onNew, onEdit, onDelete,
  onNewWindow, onImportConfig, ready, installing, onInstall, error, onReload, projectMeta, go }) {
  const [filter, setFilter] = useState('all');
  const [projectFilter, setProjectFilter] = useState('');
  const [sort, setSort] = useState('recent');
  const [query, setQuery] = useState('');
  const [stars, setStars] = useState(() => {
    const saved = readPref('favorite_hosts', []);
    return Array.isArray(saved) ? saved : [];
  });
  const toggleStar = id => {
    const next = stars.includes(id) ? stars.filter(x => x !== id) : [...stars, id];
    setStars(next);
    writePref('favorite_hosts', next);
  };
  const groups = useMemo(() => {
    const counts = new Map();
    for (const h of hosts) counts.set(groupOf(h), (counts.get(groupOf(h)) || 0) + 1);
    return [...counts].sort(([a], [b]) => a.localeCompare(b, 'zh'));
  }, [hosts]);
  const selected = filter.startsWith('group:') && !groups.some(([g]) => 'group:' + g === filter) ? 'all' : filter;
  const projectById = useMemo(
    () => new Map((projectMeta?.projects || []).map((p) => [p.id, p])),
    [projectMeta?.projects],
  );
  const rawList = hostRows(hosts, sessions, stars, selected, query, sort);
  const list = useMemo(() => {
    if (!projectFilter) return rawList;
    const pid = Number(projectFilter);
    return rawList.filter((h) => (projectMeta?.map?.[String(h.id)] || []).includes(pid));
  }, [rawList, projectFilter, projectMeta?.map]);
  const recent = selected === 'all' && !query.trim()
    ? hostRows(hosts, sessions, stars, 'all', '', 'recent').filter(h => h.last_connected_at).slice(0, 3) : [];
  const openCount = h => sessions.filter(s => belongsToHost(s, h)).length;
  const sections = [
    ['all', '全部主机', <AppstoreOutlined />, hosts.length],
    ['favorites', '我的收藏', <StarOutlined />, hosts.filter(h => stars.includes(h.id)).length],
    ['connected', '已连接', <LinkOutlined />, hosts.filter(openCount).length],
  ];
  const nav = ([key, text, icon, count]) => (
    <button key={key} type="button" aria-pressed={selected === key} onClick={() => setFilter(key)}>
      {icon}<span title={text}>{text}</span><small>{count}</small>
    </button>
  );
  return <div className="sh-library">
    {error && <div className="sh-notice" role="alert">主机列表加载失败<Button size="small" onClick={onReload}>重试</Button></div>}
    {ready === false && <div className="sh-notice">SSH 连接需要 Paramiko 组件
      <Button size="small" loading={installing} onClick={onInstall}>安装组件</Button></div>}
    {!hosts.length ? <div className="sh-start">
      <span className="sh-start-icon"><CodeOutlined /></span>
      <h2>{error ? '暂时无法读取主机库' : '添加第一台主机'}</h2>
      <p>使用密码或私钥连接服务器，在同一个工作区里管理终端、文件和端口转发。</p>
      <div style={{ display: 'flex', gap: 10 }}>
        <Button type="primary" icon={<PlusOutlined />} onClick={() => onNew()}>新建主机</Button>
        {onImportConfig && (
          <Button icon={<ImportOutlined />} onClick={onImportConfig}>导入 ~/.ssh/config</Button>
        )}
      </div>
    </div> : <div className="sh-browser">
      <nav aria-label="主机分类" className="sh-nav ssh-scroll">
        {sections.map(nav)}
        <div className="sh-folder-list">
          <div className="sh-nav-title">分组</div>
          {groups.map(([group, count]) => nav(['group:' + group, group, <FolderOutlined />, count]))}
        </div>
        <Select className="sh-folder-select" aria-label="按分组筛选" placeholder="选择分组" allowClear
          value={selected.startsWith('group:') ? selected : undefined} onChange={value => setFilter(value || 'all')}
          options={groups.map(([g, count]) => ({ value: 'group:' + g, label: g + ' · ' + count }))} />
      </nav>
      <section className="sh-listing">
        <div className="sh-list-tools">
          <SearchInput value={query} placeholder="搜索名称、地址、用户或分组" onChange={e => setQuery(e.target.value)} />
          {!!projectMeta?.projects?.length && (
            <Select allowClear placeholder="全部项目" value={projectFilter || undefined}
              onChange={(v) => setProjectFilter(v || '')} aria-label="按项目筛选"
              style={{ width: 132 }}
              options={projectMeta.projects.map((p) => ({ value: String(p.id), label: p.name }))} />
          )}
          <Select value={sort} onChange={setSort} aria-label="主机排序" options={[
            { value: 'recent', label: '最近连接优先' }, { value: 'name', label: '名称排序' },
          ]} />
          {onImportConfig && (
            <Button icon={<ImportOutlined />} onClick={onImportConfig} title="从 ~/.ssh/config 批量导入主机">
              导入 Config
            </Button>
          )}
        </div>
        <div className="sh-host-scroll ssh-scroll">
          {!!recent.length && <>
            <h3><HistoryOutlined /> 最近连接</h3>
            <div className="sh-recents">
              {recent.map(h => <button type="button" key={h.id} title={address(h)}
                disabled={connecting.has(h.id)} onClick={() => onConnect(h)}>
                <span className="sh-glyph"><CodeOutlined /></span>
                <span><b>{h.name}</b><small>{connecting.has(h.id) ? '连接中…' : fmtAgo(h.last_connected_at)}</small></span>
                <ArrowRightOutlined />
              </button>)}
            </div>
          </>}
          <h3><CloudServerOutlined /> {sections.find(s => s[0] === selected)?.[1] || selected.slice(6)} <small>{list.length}</small></h3>
          {!list.length ? <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description={query ? '没有匹配的主机' :
            selected === 'favorites' ? '点击主机旁的星标即可收藏' : '当前没有连接中的主机'} /> :
            <div className="sh-table">
              <div className="sh-host-row sh-labels"><span /><span>主机 / 连接地址</span><span>分组</span><span>认证方式</span><span>上次连接</span><span>操作</span></div>
              {list.map(h => {
                const favorite = stars.includes(h.id);
                const count = openCount(h);
                const actions = [
                  { key: 'new', label: '新开会话', icon: <CopyOutlined />, onClick: () => onNewWindow(h) },
                  { key: 'edit', label: '编辑主机', icon: <EditOutlined />, onClick: () => onEdit(h) },
                  { type: 'divider' },
                  { key: 'remove', label: '删除主机', danger: true, icon: <DeleteOutlined />, onClick: () => onDelete(h) },
                ];
                return <div key={h.id} className="sh-host-row">
                  <Button type="text" size="small" aria-label={favorite ? '取消收藏' : '收藏主机'}
                    aria-pressed={favorite} onClick={() => toggleStar(h.id)} icon={favorite ? <StarFilled /> : <StarOutlined />} />
                  <button type="button" className="sh-host-name" disabled={connecting.has(h.id)}
                    title={address(h)} onClick={() => onConnect(h)}>
                    <b>
                      {h.name}
                      {(() => {
                        const em = envMeta(h.env_tag);
                        return em.short ? <Tag className={`ssh-env-tag is-${em.tone}`} style={{ marginInlineStart: 6, marginInlineEnd: 0 }}>{em.short}</Tag> : null;
                      })()}
                      {Number(h.jump_host_id) > 0 && (() => {
                        const jh = hosts.find((x) => Number(x.id) === Number(h.jump_host_id));
                        return (
                          <Tooltip title={`经由跳板机：${jh ? jh.name : `#${h.jump_host_id}`}`}>
                            <Tag style={{ marginInlineStart: 6, marginInlineEnd: 0, fontSize: 10.5, lineHeight: '16px' }}>跳板</Tag>
                          </Tooltip>
                        );
                      })()}
                      {count > 0 && <em>已连接{count > 1 && ' ×' + count}</em>}
                      {(projectMeta?.map?.[String(h.id)] || []).map((pid) => {
                        const p = projectById.get(pid);
                        if (!p) return null;
                        return (
                          <Tooltip key={pid} title={`所属项目：${p.name}（点击进入项目视图）`}>
                            <Tag color="blue" style={{ marginInlineStart: 6, marginInlineEnd: 0, fontSize: 11, lineHeight: '17px', cursor: 'pointer' }}
                              onClick={(e) => { e.stopPropagation(); go?.(`#/git?view=project&project_id=${pid}`); }}>
                              <FolderOutlined style={{ marginInlineEnd: 3 }} />{p.name}
                            </Tag>
                          </Tooltip>
                        );
                      })}
                    </b>
                    <small>{address(h)}</small>
                  </button>
                  <span title={groupOf(h)}>{groupOf(h)}</span>
                  <span>{h.auth_type === 'key' ? <><KeyOutlined /> 私钥</> : <><LockOutlined /> 密码</>}</span>
                  <span title={fmtDay(h.last_connected_at)}>{h.last_connected_at ? fmtAgo(h.last_connected_at) : '从未连接'}</span>
                  <div><Button size="small" className="sh-conn-btn" loading={connecting.has(h.id)} onClick={() => onConnect(h)}>{count ? '切换' : '连接'}</Button>
                    <Dropdown menu={{ items: actions }} trigger={['click']}><Button type="text" size="small" icon={<MoreOutlined />} aria-label="主机操作" /></Dropdown>
                  </div>
                </div>;
              })}
            </div>}
        </div>
      </section>
    </div>}
  </div>;
}
