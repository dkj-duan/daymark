import React, { useRef, useState } from 'react';
import { Alert, Button, Checkbox, Popconfirm, Tag, Tooltip } from 'antd';
import {
  BookOutlined, CheckSquareOutlined, CodeOutlined, DisconnectOutlined,
  FileTextOutlined, GithubOutlined, GlobalOutlined, IssuesCloseOutlined,
  PlusOutlined, PullRequestOutlined, ReloadOutlined,
} from '@ant-design/icons';
import dayjs from 'dayjs';
import SearchInput from '../../components/SearchInput.jsx';
import ProjectListTail from './ProjectListTail.jsx';
import { githubWorkspaceHref, useProjectPages, useProjectRequest, workspaceApi } from './projectWorkspace.js';

const SECTION_META = {
  commits: { label: '提交', placeholder: '搜索提交内容、作者或哈希' },
  todos: { label: '关联待办', placeholder: '搜索关联待办', kind: 'todo' },
  notes: { label: '调研笔记', placeholder: '搜索关联笔记', kind: 'note' },
  devlogs: { label: '开发日志', placeholder: '搜索开发日志日期或内容', kind: 'devlog' },
  monitors: { label: '监控站点', placeholder: '搜索站点名称或地址', kind: 'monitor' },
  ssh: { label: 'SSH 服务器', placeholder: '搜索服务器名称、IP 或分组', kind: 'ssh' },
};

/** 扁平分区块（无卡片套卡片边框）：仅用细标题行与底分割线组织信息。 */
export function WorkspaceSection({ title, count, action, children }) {
  return <section className="pw-sec" aria-label={title}>
    <header className="pw-sec-head">
      <h3>
        {title}
        {count != null && <span className="pw-sec-count">{count}</span>}
      </h3>
      {action}
    </header>
    {children}
  </section>;
}

export function ProjectItemActions({ kind, onAssociate, onCreate }) {
  const canCreate = kind === 'todo' || kind === 'note';
  const labels = {
    todo: '待办', note: '笔记', devlog: '开发日志', monitor: '监控站点', ssh: 'SSH 主机',
  };
  const label = labels[kind] || '条目';
  return <div className="pw-sec-actions">
    <Button type="link" size="small" aria-label={`关联${label}`} onClick={() => onAssociate(kind)}>关联</Button>
    {canCreate && (
      <Button type="link" size="small" icon={<PlusOutlined />} aria-label={`新建${label}`} onClick={() => onCreate(kind)}>新建</Button>
    )}
  </div>;
}

function EmptyList({ text, icon }) {
  return <p className="pw-empty-line">{icon}{text}</p>;
}

export function CommitTimeline({ items, onCommit }) {
  if (!items.length) return <EmptyList text="暂无已同步的提交" />;
  const groups = [];
  for (const item of items) {
    const last = groups.at(-1);
    if (last?.day === item.day) last.items.push(item);
    else groups.push({ day: item.day, items: [item] });
  }

  return <div className="pw-commits">
    {groups.map(({ day, items: entries }) => (
      <section key={day} className="pw-commit-group" aria-label={day}>
        <time dateTime={day}>{dayjs(day).format('M 月 D 日')}</time>
        <ul>{entries.map((entry) => (
          <li key={entry.id}>
            <button type="button" className="pw-commit" title={entry.content || entry.title} onClick={() => onCommit(entry)}>
              <strong>{entry.content || entry.title || '查看提交'}</strong>
              <small>
                {!!(entry.committed_at || entry.created_at) && <span>{dayjs(entry.committed_at || entry.created_at).format('HH:mm')}</span>}
                {entry.ref && <code>{entry.ref.slice(0, 7)}</code>}
                {entry.author && <span>{entry.author}</span>}
              </small>
            </button>
          </li>
        ))}</ul>
      </section>
    ))}
  </div>;
}

function dueLabel(value) {
  if (!value) return '';
  const due = dayjs(value);
  return due.isSame(dayjs(), 'day') ? '今天' : due.format('M 月 D 日');
}

function monitorStateMeta(m) {
  if (!m.active) return { cls: 'off', label: '已暂停' };
  if (m.last_status === 1) return { cls: 'ok', label: '正常' };
  if (m.last_status === 2) return { cls: 'warn', label: '降级' };
  if (m.last_status === 0) return { cls: 'bad', label: '故障' };
  return { cls: 'off', label: '待检' };
}

export function ProjectItems({ kind, items, expanded = false, busy, go, onToggle, onUnlink }) {
  const emptyText = {
    todo: '暂无关联待办',
    note: '暂无关联笔记',
    devlog: '暂无关联开发日志',
    monitor: '暂无关联线上站点',
    ssh: '暂无关联 SSH 服务器',
  }[kind] || '暂无条目';

  const emptyIcon = {
    todo: <CheckSquareOutlined />,
    note: <FileTextOutlined />,
    devlog: <BookOutlined />,
    monitor: <GlobalOutlined />,
    ssh: <CodeOutlined />,
  }[kind];

  if (!items.length) return <EmptyList text={emptyText} icon={emptyIcon} />;

  return <ul className="pw-items">{items.map((item) => {
    if (kind === 'todo' || kind === 'note') {
      const isTodo = kind === 'todo';
      const id = isTodo ? item.id : item.uid;
      const title = item.title || '无标题笔记';
      const href = isTodo ? `#/todo?focus=${id}` : `#/notes/${encodeURIComponent(id)}`;
      return <li key={id} className={isTodo && item.done ? 'is-done' : ''}>
        {isTodo ? <Checkbox aria-label={`切换完成状态：${title}`} checked={!!item.done} disabled={!!busy}
          onChange={() => onToggle(item)} /> : <FileTextOutlined className="pw-row-ico" />}
        <a className="pw-item-name" href={href} onClick={(e) => { e.preventDefault(); go(href); }}>{title}</a>
        {isTodo && !item.done && item.due_at && <small className="pw-item-meta">{dueLabel(item.due_at)}</small>}
        {!isTodo && item.folder && <small className="pw-item-meta" title={item.folder}>{item.folder}</small>}
        {onUnlink && <Popconfirm title={`解除与这条${isTodo ? '待办' : '笔记'}的关联？`} description="原数据仍会保留。"
          okText="解除关联" cancelText="取消" onConfirm={() => onUnlink(kind, id)}>
          <Button size="small" type="text" className={expanded ? '' : 'pw-unlink-hover'}
            disabled={!!busy} loading={busy === `${kind}:${id}`}
            icon={<DisconnectOutlined />} aria-label={`解除关联：${title}`} title="解除关联" />
        </Popconfirm>}
      </li>;
    }

    if (kind === 'devlog') {
      const href = `#/records?tab=devlog&day=${encodeURIComponent(item.day)}`;
      const title = item.title || `${item.day} 开发日志`;
      return <li key={item.day}>
        <BookOutlined className="pw-row-ico" />
        <a className="pw-item-name" href={href} onClick={(e) => { e.preventDefault(); go(href); }}>{title}</a>
        <small className="pw-item-meta">{item.day}{item.word_count ? ` · ${item.word_count}字` : ''}</small>
        {onUnlink && <Popconfirm title="解除与这篇开发日志的关联？" description="开发日志本身不会被删除。"
          okText="解除关联" cancelText="取消" onConfirm={() => onUnlink('devlog', item.day)}>
          <Button size="small" type="text" className={expanded ? '' : 'pw-unlink-hover'}
            disabled={!!busy} loading={busy === `devlog:${item.day}`}
            icon={<DisconnectOutlined />} aria-label={`解除关联：${title}`} title="解除关联" />
        </Popconfirm>}
      </li>;
    }

    if (kind === 'monitor') {
      const st = monitorStateMeta(item);
      const href = `#/m/${item.id}`;
      return <li key={item.id}>
        <span className={`pw-dot ${st.cls}`} title={st.label} />
        <a className="pw-item-name" href={href} onClick={(e) => { e.preventDefault(); go(href); }}>
          <span>{item.name}</span>
          <small className="pw-sub-inline">{item.target}</small>
        </a>
        {item.last_latency != null && item.active && (
          <small className="pw-item-meta num">{Math.round(item.last_latency)}ms</small>
        )}
        {item.expiry_days != null && item.expiry_days <= 30 && (
          <Tag color={item.expiry_days <= 7 ? 'error' : 'warning'} style={{ margin: 0 }}>
            证书 {Math.max(0, item.expiry_days)}天
          </Tag>
        )}
        <span className={`pw-state-pill ${st.cls}`}>{st.label}</span>
        {onUnlink && <Popconfirm title="解除与该站点的关联？" description="监控配置仍会保留。"
          okText="解除关联" cancelText="取消" onConfirm={() => onUnlink('monitor', item.id)}>
          <Button size="small" type="text" className={expanded ? '' : 'pw-unlink-hover'}
            disabled={!!busy} loading={busy === `monitor:${item.id}`}
            icon={<DisconnectOutlined />} aria-label={`解除关联：${item.name}`} title="解除关联" />
        </Popconfirm>}
      </li>;
    }

    // ssh host
    const sshHref = `#/ssh?connect_host=${item.id}`;
    return <li key={item.id}>
      <span className={`pw-dot ${item.connected ? 'ok' : 'off'}`} title={item.connected ? '会话在线' : '未连接'} />
      <a className="pw-item-name" href={sshHref} onClick={(e) => { e.preventDefault(); go(sshHref); }}>
        <span>{item.name}</span>
        <small className="pw-sub-inline">{item.username}@{item.host}:{item.port}</small>
      </a>
      {item.group_name && <small className="pw-item-meta">{item.group_name}</small>}
      <Button size="small" type="link" onClick={() => go(sshHref)}>
        {item.connected ? '切到终端' : '连终端'}
      </Button>
      {onUnlink && <Popconfirm title="解除与该 SSH 服务器的关联？" description="主机配置仍会保留。"
        okText="解除关联" cancelText="取消" onConfirm={() => onUnlink('ssh', item.id)}>
        <Button size="small" type="text" className={expanded ? '' : 'pw-unlink-hover'}
          disabled={!!busy} loading={busy === `ssh:${item.id}`}
          icon={<DisconnectOutlined />} aria-label={`解除关联：${item.name}`} title="解除关联" />
      </Popconfirm>}
    </li>;
  })}</ul>;
}

function GithubSkeleton({ compact = false }) {
  const rowCount = compact ? 2 : 4;
  return (
    <div className="pw-gh-panel pw-skel-wrap" aria-label="正在加载 GitHub 数据">
      {!compact && (
        <div className="pw-flat-toolbar">
          <span className="pw-skel-bar" style={{ width: 148, height: 15 }} />
          <div className="pw-sec-actions">
            <span className="pw-skel-bar" style={{ width: 58, height: 24, borderRadius: 6 }} />
            <span className="pw-skel-bar" style={{ width: 118, height: 24, borderRadius: 6 }} />
            <span className="pw-skel-bar" style={{ width: 80, height: 24, borderRadius: 6 }} />
          </div>
        </div>
      )}
      <div className={`pw-gh-cols${compact ? ' is-compact' : ''}`}>
        {[0, 1].map((col) => (
          <div className="pw-gh-col" key={col}>
            <div className="pw-gh-col-head">
              <span className="pw-skel-bar" style={{ width: 92, height: 13 }} />
              <span className="pw-skel-bar" style={{ width: 32, height: 12 }} />
            </div>
            <div className="pw-skel-rows">
              {Array.from({ length: rowCount }).map((_, i) => (
                <div className="pw-skel-row" key={i}>
                  <span className="pw-skel-dot" />
                  <span className="pw-skel-bar" style={{ width: `${56 + ((i * 17 + col * 11) % 30)}%` }} />
                  <span className="pw-skel-bar" style={{ width: 44, marginLeft: 'auto', height: 11 }} />
                </div>
              ))}
            </div>
          </div>
        ))}
      </div>
    </div>
  );
}

function ListTabSkeleton({ isCommit = false }) {
  return (
    <div className="pw-skel-rows is-list" aria-label="正在加载列表">
      {Array.from({ length: 6 }).map((_, i) => (
        <div className="pw-skel-list-row" key={i}>
          <span className="pw-skel-dot" />
          <div className="pw-skel-list-main">
            <span className="pw-skel-bar" style={{ width: `${46 + ((i * 19) % 36)}%`, height: 13 }} />
            {isCommit && (
              <div className="pw-skel-sub">
                <span className="pw-skel-bar" style={{ width: 42, height: 10 }} />
                <span className="pw-skel-bar" style={{ width: 54, height: 14, borderRadius: 6 }} />
                <span className="pw-skel-bar" style={{ width: 38, height: 10 }} />
              </div>
            )}
          </div>
          {!isCommit && <span className="pw-skel-bar" style={{ width: 64, height: 11 }} />}
        </div>
      ))}
    </div>
  );
}

/** GitHub PR / Issue 实时面板（复用于概览紧凑态与 GitHub 独立页签）。 */
export function ProjectGithubPanel({ projectId, githubSlug, revision, go, compact = false }) {
  const [localRev, setLocalRev] = useState(0);
  const req = useProjectRequest(
    githubSlug ? `${workspaceApi(projectId)}?section=github` : null,
    revision + localRev,
  );
  if (!githubSlug) {
    return <EmptyList text="该本地仓库未检测到 GitHub 远端地址" icon={<GithubOutlined />} />;
  }
  if (req.loading && !req.data) {
    return <GithubSkeleton compact={compact} />;
  }
  if (req.error || (req.data && !req.data.available)) {
    const errText = req.error || req.data?.error || '未能获取 GitHub Issues / PR';
    return <div className="pw-gh-fallback">
      <Alert type="info" showIcon message={errText}
        action={<Button size="small" onClick={() => go(githubWorkspaceHref(githubSlug))}>打开 GitHub 工作台</Button>} />
    </div>;
  }
  const pulls = req.data?.pulls || [];
  const issues = req.data?.issues || [];
  const showPulls = compact ? pulls.slice(0, 4) : pulls;
  const showIssues = compact ? issues.slice(0, 5) : issues;

  return <div className="pw-gh-panel">
    {!compact && (
      <div className="pw-flat-toolbar">
        <span className="pw-gh-slug"><GithubOutlined /> {githubSlug}</span>
        <div className="pw-sec-actions">
          <Button size="small" icon={<ReloadOutlined />} loading={req.loading} onClick={() => setLocalRev((n) => n + 1)}>刷新</Button>
          <Button size="small" onClick={() => go(githubWorkspaceHref(githubSlug, 'pulls'))}>在 GitHub 工作台管理 PR</Button>
          <Button size="small" onClick={() => go(githubWorkspaceHref(githubSlug, 'issues'))}>管理 Issues</Button>
        </div>
      </div>
    )}
    <div className={`pw-gh-cols${compact ? ' is-compact' : ''}`}>
      <div className="pw-gh-col">
        <div className="pw-gh-col-head">
          <span><PullRequestOutlined /> Open PR ({pulls.length})</span>
          <Button type="link" size="small" onClick={() => go(githubWorkspaceHref(githubSlug, 'pulls'))}>全部</Button>
        </div>
        {!showPulls.length ? <EmptyList text="当前没有打开的 Pull Request" /> : (
          <ul className="pw-items">
            {showPulls.map((pr) => (
              <li key={pr.number}>
                <PullRequestOutlined className="pw-row-ico ok" />
                <a className="pw-item-name" href={pr.html_url} target="_blank" rel="noreferrer">
                  <span className="pw-gh-num">#{pr.number}</span> {pr.title}
                </a>
                {pr.draft && <Tag style={{ margin: 0 }}>Draft</Tag>}
                {pr.user && <small className="pw-item-meta">{pr.user}</small>}
              </li>
            ))}
          </ul>
        )}
      </div>
      <div className="pw-gh-col">
        <div className="pw-gh-col-head">
          <span><IssuesCloseOutlined /> Open Issue ({issues.length})</span>
          <Button type="link" size="small" onClick={() => go(githubWorkspaceHref(githubSlug, 'issues'))}>全部</Button>
        </div>
        {!showIssues.length ? <EmptyList text="当前没有打开的 Issue" /> : (
          <ul className="pw-items">
            {showIssues.map((it) => (
              <li key={it.number}>
                <IssuesCloseOutlined className="pw-row-ico warn" />
                <a className="pw-item-name" href={it.html_url} target="_blank" rel="noreferrer">
                  <span className="pw-gh-num">#{it.number}</span> {it.title}
                </a>
                {it.comments > 0 && <small className="pw-item-meta">{it.comments} 评</small>}
              </li>
            ))}
          </ul>
        )}
      </div>
    </div>
  </div>;
}

/** 扁平列表页签：直接平铺在 .pw-workspace 内部，零卡片嵌套、无重复页签标题。 */
export function ProjectListTab({ projectId, section, revision, ...actions }) {
  const [q, setQ] = useState('');
  const scrollRef = useRef(null);
  const meta = SECTION_META[section] || SECTION_META.commits;
  const params = new URLSearchParams({ section, q: q.trim() });
  const list = useProjectPages(`${workspaceApi(projectId)}?${params}`, revision, q.trim() ? 180 : 0);
  const { items, loaded, loading, error } = list;
  const isCommit = section === 'commits';
  const kind = meta.kind;

  return <div className="pw-flat-list">
    <div className="pw-flat-toolbar">
      <SearchInput aria-label={meta.placeholder} placeholder={meta.placeholder} value={q} maxLength={160}
        onChange={(e) => {
          if (e.target.value.trim() !== q.trim() && scrollRef.current) scrollRef.current.scrollTop = 0;
          setQ(e.target.value);
        }} />
      {!isCommit && kind && (
        <ProjectItemActions kind={kind} onAssociate={actions.onAssociate} onCreate={actions.onCreate} />
      )}
    </div>
    <div className="pw-list-body" ref={scrollRef} role="region" aria-label={`${meta.label}列表`} tabIndex={0}>
      {loading && !loaded && <ListTabSkeleton isCommit={isCommit} />}
      {loaded && !error && !items.length && q.trim() ? <EmptyList text="没有匹配的条目" />
        : loaded && (isCommit ? <CommitTimeline items={items} onCommit={actions.onCommit} />
          : <ProjectItems expanded kind={kind} items={items} {...actions}
            busy={actions.busy || (list.refreshing ? 'refresh' : null)} />)}
      <ProjectListTail rootRef={scrollRef} list={list} paused={!!actions.busy} />
    </div>
  </div>;
}

const WEEKDAYS = ['一', '二', '三', '四', '五', '六', '日'];

/** 本周投入工时 + 全站核心状态扁平指标条（无重边框卡片嵌套）。 */
export function ProjectKpiStrip({ overview, onJump }) {
  const wh = overview?.weekly_hours;
  const monitors = overview?.monitors || [];
  const sshHosts = overview?.ssh_hosts || [];
  const downCount = monitors.filter((m) => m.active && m.last_status === 0).length;
  const upCount = monitors.filter((m) => m.active && m.last_status === 1).length;
  const liveSsh = sshHosts.filter((s) => s.connected).length;
  const daily = wh?.daily || [];
  const maxMin = Math.max(15, ...daily.map((d) => Number(d.minutes || 0)));

  return <div className="pw-kpi-strip" aria-label="项目本周概览指标">
    <div className="pw-kpi pw-kpi-hours">
      <div className="pw-kpi-main">
        <span className="pw-kpi-lbl">本周投入工时</span>
        <strong className="pw-kpi-val">
          {wh ? `${wh.total_hours}h` : '0h'}
          <small>{wh?.source || '暂无记录'}</small>
        </strong>
      </div>
      {!!daily.length && (
        <div className="pw-week-bars" aria-label="本周每日投入分布">
          {daily.map((d, i) => {
            const pct = d.minutes > 0 ? Math.max(14, Math.round((d.minutes / maxMin) * 100)) : 6;
            const hrs = d.minutes >= 60 ? `${(d.minutes / 60).toFixed(1)}h` : `${Math.round(d.minutes)}m`;
            return <Tooltip key={d.day} title={`${d.day}（周${WEEKDAYS[i]}）：${hrs} · ${d.commits} 次提交`}>
              <span className={`pw-wbar${d.minutes > 0 ? ' has' : ''}`}>
                <i style={{ height: `${pct}%` }} />
                <em>{WEEKDAYS[i]}</em>
              </span>
            </Tooltip>;
          })}
        </div>
      )}
    </div>
    <button type="button" className="pw-kpi" onClick={() => onJump('commits')}>
      <span className="pw-kpi-lbl">本周提交</span>
      <strong className="pw-kpi-val">
        {wh?.week_commits ?? 0}
        <small>{wh?.active_days || 0} 天活跃</small>
      </strong>
    </button>
    <button type="button" className="pw-kpi" onClick={() => onJump('todos')}>
      <span className="pw-kpi-lbl">待完成待办</span>
      <strong className="pw-kpi-val">{overview?.open_todos ?? 0}<small>项</small></strong>
    </button>
    <button type="button" className="pw-kpi" onClick={() => onJump('monitors')}>
      <span className="pw-kpi-lbl">线上站点</span>
      <strong className={`pw-kpi-val${downCount > 0 ? ' is-bad' : ''}`}>
        {monitors.length ? `${upCount}/${monitors.length}` : '0'}
        <small>{downCount > 0 ? `${downCount} 异常` : monitors.length ? '全部正常' : '未关联'}</small>
      </strong>
    </button>
    <button type="button" className="pw-kpi" onClick={() => onJump('ssh')}>
      <span className="pw-kpi-lbl">SSH 服务器</span>
      <strong className="pw-kpi-val">
        {sshHosts.length}
        <small>{liveSsh > 0 ? `${liveSsh} 在线` : sshHosts.length ? '台已关联' : '未关联'}</small>
      </strong>
    </button>
  </div>;
}
