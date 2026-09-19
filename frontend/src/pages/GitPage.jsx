import React, { useCallback, useEffect, useRef, useState } from 'react';
import { App as AntApp, Button, Checkbox, DatePicker, Empty, Input, Modal, Pagination, Select, Space, Switch, Tooltip, Typography } from 'antd';
import {
  CheckSquareOutlined, CloudUploadOutlined, FileTextOutlined, FolderOpenOutlined,
  GlobalOutlined, SearchOutlined, ThunderboltOutlined,
} from '@ant-design/icons';
import dayjs from 'dayjs';
import { api } from '../api.js';
import { fmtAgo } from '../util.js';

const PAGE_SIZE = 10;
const WEEKDAYS = ['周日', '周一', '周二', '周三', '周四', '周五', '周六'];

/* 添加项目弹窗：桌面端用原生文件夹选择器，浏览器端手动输入路径 */
function AddProjectModal({ open, onClose, onAdded }) {
  const { message } = AntApp.useApp();
  const [name, setName] = useState('');
  const [path, setPath] = useState('');
  const [busy, setBusy] = useState(false);
  const hasPicker = typeof window !== 'undefined' && !!window.pywebview?.api?.pick_folder;

  useEffect(() => {
    if (open) { setName(''); setPath(''); }
  }, [open]);

  const pick = async () => {
    try {
      const p = await window.pywebview.api.pick_folder();
      if (p) {
        setPath(p);
        if (!name.trim()) setName(p.split(/[\\/]/).filter(Boolean).pop() || '');
      }
    } catch { message.error('打开文件夹选择器失败'); }
  };

  const submit = async () => {
    if (!path.trim()) { message.warning('请先选择或输入仓库路径'); return; }
    setBusy(true);
    try {
      const d = await api('POST', '/api/report/projects', { path: path.trim(), name: name.trim() || undefined });
      const s = await api('POST', `/api/report/projects/${d.project.id}/sync`);
      if (s.error) message.warning(`已添加，但首次同步失败：${s.error}`);
      else message.success(`已添加，同步到 ${s.added} 条历史提交`);
      onAdded?.();
      onClose();
    } catch (e) { message.error(e.message); }
    setBusy(false);
  };

  return (
    <Modal
      open={open} onCancel={onClose} width={560} title="添加 Git 项目"
      footer={
        <Space>
          <Button onClick={onClose}>取消</Button>
          <Button type="primary" onClick={submit} loading={busy} disabled={!path.trim()}>添加并同步</Button>
        </Space>
      }
    >
      <Space direction="vertical" size={14} style={{ width: '100%', marginTop: 10 }}>
        <Space size={8} style={{ width: '100%' }}>
          <span style={{ fontSize: 13, flex: 'none' }}>项目名</span>
          <Input style={{ flex: 1 }} placeholder="可留空，默认取文件夹名" value={name} onChange={(e) => setName(e.target.value)} maxLength={50} />
        </Space>
        <div>
          <Space size={8} style={{ marginBottom: 8 }}>
            <span style={{ color: 'var(--red)' }}>*</span>
            <span style={{ fontSize: 13 }}>仓库路径</span>
            {hasPicker && <Button icon={<FolderOpenOutlined />} onClick={pick}>选择文件夹</Button>}
          </Space>
          <Input
            placeholder={hasPicker ? '点击「选择文件夹」，或直接粘贴路径' : '本地 git 仓库的绝对路径，如 F:\\work\\my-project'}
            value={path} onChange={(e) => setPath(e.target.value)}
            onPressEnter={submit}
          />
          {!hasPicker && (
            <div style={{ fontSize: 11.5, color: 'var(--text3)', marginTop: 6 }}>
              当前运行在浏览器模式，无法打开系统文件夹选择器；使用桌面端（python vigil.py --desktop）可直接选择文件夹。
            </div>
          )}
        </div>
        <div style={{ fontSize: 12, color: 'var(--text3)' }}>
          添加后会立即同步该仓库的<b>全部历史提交</b>，之后每 5 分钟自动收集新提交（按提交时间归入对应日期的日报）。
        </div>
      </Space>
    </Modal>
  );
}

/* 监听项目管理卡片 */
function ProjectsCard({ projects, onChanged }) {
  const { message } = AntApp.useApp();
  const [counts, setCounts] = useState({});
  const [syncing, setSyncing] = useState({});
  const [addOpen, setAddOpen] = useState(false);
  const [delTarget, setDelTarget] = useState(null);
  const [delEntries, setDelEntries] = useState(false);
  const [deleting, setDeleting] = useState(false);

  const loadCounts = useCallback(async () => {
    try {
      const d = await api('GET', '/api/report/projects');
      setCounts(d.today_commits || {});
      onChanged?.(d.projects);
    } catch { /* ignore */ }
  }, [onChanged]);

  useEffect(() => { loadCounts(); }, [loadCounts]);

  const sync = async (p) => {
    setSyncing((s) => ({ ...s, [p.id]: true }));
    try {
      const r = await api('POST', `/api/report/projects/${p.id}/sync`);
      if (r.error) message.error(`${p.name}：${r.error}`);
      else message.success(`${p.name}：收集 ${r.added} 条新提交`);
      loadCounts();
    } catch (e) { message.error(e.message); }
    setSyncing((s) => ({ ...s, [p.id]: false }));
  };

  const toggle = async (p, active) => {
    try {
      await api('PUT', `/api/report/projects/${p.id}`, { active });
      loadCounts();
    } catch (e) { message.error(e.message); }
  };

  const del = async () => {
    const p = delTarget;
    if (!p) return;
    setDeleting(true);
    try {
      await api('DELETE', `/api/report/projects/${p.id}`, { delete_entries: delEntries });
      message.success(delEntries ? '已删除项目及其 Git 记录' : '已删除项目（历史记录保留）');
      setDelTarget(null);
      loadCounts();
    } catch (e) { message.error(e.message); }
    setDeleting(false);
  };

  return (
    <div className="card" style={{ marginBottom: 14 }}>
      <div className="card-head" style={{ paddingBottom: 10 }}>
        <span className="card-title">
          <span className="ico ico-orange"><GlobalOutlined /></span>监听项目
        </span>
        <span style={{ flex: 1 }} />
        <Button type="primary" size="small" icon={<FolderOpenOutlined />} onClick={() => setAddOpen(true)}>添加项目</Button>
      </div>
      <div className="proj-list">
        {(projects ?? []).length === 0 && (
          <Empty style={{ padding: '22px 0' }} imageStyle={{ height: 60 }} description="还没有监听任何仓库，点右上角「添加项目」开始" />
        )}
        {(projects ?? []).map((p) => (
          <div key={p.id} className="proj-row">
            <span className="repo-avatar"><GlobalOutlined /></span>
            <div className="proj-info" style={{ minWidth: 0 }}>
              <div className="proj-name">
                {p.name}
                {!p.active && <span className="e-tag" style={{ marginLeft: 8 }}>已停用</span>}
              </div>
              <div className="proj-path" title={p.path}>{p.path}</div>
            </div>
            <div className="proj-meta">
              <span>今日 <b>{counts[p.id] ?? 0}</b> 提交</span>
              <span>{p.last_sync ? `同步于 ${fmtAgo(p.last_sync)}` : '未同步'}</span>
            </div>
            <Switch size="small" checked={p.active} onChange={(v) => toggle(p, v)} />
            <Space size={2}>
              <Tooltip title="立即同步">
                <Button type="text" size="small" icon={<CloudUploadOutlined />} loading={!!syncing[p.id]} onClick={() => sync(p)} />
              </Tooltip>
              <Button type="text" size="small" danger onClick={() => { setDelTarget(p); setDelEntries(false); }}>删除</Button>
            </Space>
          </div>
        ))}
      </div>
      <AddProjectModal open={addOpen} onClose={() => setAddOpen(false)} onAdded={loadCounts} />

      <Modal
        open={!!delTarget} onCancel={() => setDelTarget(null)} width={460}
        title={`删除项目「${delTarget?.name ?? ''}」`}
        okText="删除" okButtonProps={{ danger: true, loading: deleting }} onOk={del}
      >
        <Space direction="vertical" size={10} style={{ marginTop: 10, width: '100%' }}>
          <Checkbox checked={delEntries} onChange={(e) => setDelEntries(e.target.checked)}>
            同时删除该项目的 Git 提交记录
          </Checkbox>
          <Typography.Text type="secondary" style={{ fontSize: 12 }}>
            {delEntries
              ? '这些提交记录将永久删除，不可恢复；日报中已生成的文字内容不受影响。'
              : '默认保留历史记录，条目将显示为「已删除项目」。'}
          </Typography.Text>
        </Space>
      </Modal>
    </div>
  );
}

/* 单条提交 */
function CommitItem({ c }) {
  return (
    <div className="commit-item">
      <span className="repo-avatar"><GlobalOutlined /></span>
      <div style={{ minWidth: 0 }}>
        <div className="c-repo">{c.project_name || '已删除项目'}</div>
        <div className="c-msg">{c.content}<span className="hash">{(c.ref || '').slice(0, 7)}</span></div>
        <div className="c-meta">
          <span><i className="avatar-mini" />我</span>
          <span>{c.detail ? c.detail.split(' · ')[0] : ''}</span>
        </div>
      </div>
      <div className="c-right"><div className="c-hash">{(c.ref || '').slice(0, 7)}</div></div>
    </div>
  );
}

/* Git 项目记录：项目管理 + 统计 + 按日分组提交 + 分页 */
export default function GitPage({ initialQ }) {
  const { message } = AntApp.useApp();
  const [projects, setProjects] = useState(null);
  const [entries, setEntries] = useState(null);
  const [total, setTotal] = useState(0);
  const [page, setPage] = useState(1);
  const [repo, setRepo] = useState(null);
  const [q, setQ] = useState('');
  useEffect(() => {
    if (initialQ) setQ(initialQ);   // 仅在有搜索词时同步（侧边栏进入为 null，不覆盖）
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [initialQ]);
  const [range, setRange] = useState(null);
  const [reloadKey, setReloadKey] = useState(0);
  const listRef = useRef(null);

  const load = useCallback(async () => {
    try {
      const params = new URLSearchParams({
        source: 'git', order: 'desc', page: String(page), page_size: String(PAGE_SIZE),
      });
      if (repo) params.set('project_id', String(repo));
      if (q && q.trim()) params.set('q', q.trim());
      if (range?.[0]) params.set('start_day', range[0].format('YYYY-MM-DD'));
      if (range?.[1]) params.set('end_day', range[1].format('YYYY-MM-DD'));
      const d = await api('GET', `/api/report/entries?${params}`);
      setEntries(d.entries);
      setTotal(d.total);
    } catch (e) { message.error(e.message); }
  }, [page, repo, q, range, message]);

  useEffect(() => { load(); }, [load]);
  /* 换页 / 换筛选后，列表回到第一条 */
  useEffect(() => {
    if (listRef.current) listRef.current.scrollTop = 0;
  }, [page, entries]);

  const syncAll = async () => {
    try {
      const results = await Promise.all(
        (projects ?? []).filter((p) => p.active)
          .map((p) => api('POST', `/api/report/projects/${p.id}/sync`)),
      );
      const added = results.reduce((a, r) => a + (r.added || 0), 0);
      message.success(`已同步，收集 ${added} 条新提交`);
      setPage(1);
      setReloadKey((k) => k + 1);
      load();
    } catch (e) { message.error(e.message); }
  };

  /* 按日分组 */
  const groups = [];
  (entries ?? []).forEach((c) => {
    const last = groups[groups.length - 1];
    if (last && last.day === c.day) last.items.push(c);
    else groups.push({ day: c.day, items: [c] });
  });

  return (
    <div className="page-screen">
      <div className="fit-none" style={{ display: 'flex', alignItems: 'center', gap: 12, margin: '10px 0 14px' }}>
        <span className="page-title" style={{ margin: 0 }}>Git 记录<span className="sub">自动追踪本地仓库的每日提交</span></span>
        <span style={{ flex: 1 }} />
        <Button icon={<CloudUploadOutlined />} onClick={syncAll} disabled={!projects?.length}>全部同步</Button>
      </div>

      <div className="fit-none"><ProjectsCard projects={projects} onChanged={setProjects} /></div>

      <div className="fit-none"><GitStats projects={projects ?? []} reloadKey={reloadKey} /></div>

      <div className="card commits-card">
        <div style={{ display: 'flex', alignItems: 'center', gap: 10, padding: '14px 16px', flexWrap: 'wrap' }}>
          <span style={{ fontSize: 13.5, fontWeight: 700 }}>提交记录</span>
          <Select
            allowClear style={{ minWidth: 170 }} placeholder="全部仓库"
            value={repo} onChange={(v) => { setRepo(v); setPage(1); }}
            options={(projects ?? []).map((p) => ({ value: p.id, label: p.name }))}
          />
          <DatePicker.RangePicker
            value={range} onChange={(v) => { setRange(v); setPage(1); }}
            style={{ minWidth: 230 }}
          />
          <Input
            allowClear style={{ width: 220 }} prefix={<SearchOutlined style={{ color: 'var(--text3)' }} />}
            placeholder="搜索提交记录" value={q}
            onChange={(e) => { setQ(e.target.value); setPage(1); }}
          />
          <span style={{ marginLeft: 'auto', fontSize: 12, color: 'var(--text3)' }}>共 {total} 条</span>
        </div>
        <div className="commit-list" ref={listRef}>
          {entries === null ? (
            <div style={{ padding: 60, textAlign: 'center', color: '#8fa0b8' }}>加载中…</div>
          ) : entries.length === 0 ? (
            <Empty style={{ padding: '50px 0' }} description="没有符合条件的提交" />
          ) : groups.map((g) => {
            const d = dayjs(g.day);
            return (
              <div key={g.day}>
                <div className="entry-day-head">
                  {g.day} {WEEKDAYS[d.day()]} · {g.items.length} 条
                </div>
                {g.items.map((c) => <CommitItem key={c.id} c={c} />)}
              </div>
            );
          })}
        </div>
        {total > PAGE_SIZE && (
          <div className="fit-none" style={{ display: 'flex', justifyContent: 'center', padding: '6px 0 14px' }}>
            <Pagination current={page} pageSize={PAGE_SIZE} total={total} onChange={setPage} showSizeChanger={false} />
          </div>
        )}
      </div>
    </div>
  );
}

/* 统计瓷片：总提交 / 今日提交 / 活跃仓库 / 监听项目 */
function GitStats({ projects, reloadKey }) {
  const [stats, setStats] = useState(null);
  useEffect(() => {
    (async () => {
      try {
        const [all, today] = await Promise.all([
          api('GET', '/api/report/entries?source=git&page_size=1'),
          api('GET', `/api/report/entries?source=git&day=${dayjs().format('YYYY-MM-DD')}&page_size=1`),
        ]);
        setStats({ total: all.total, today: today.total, active: projects.filter((p) => p.active).length });
      } catch { /* ignore */ }
    })();
  }, [projects, reloadKey]);
  if (!stats) return null;
  const cells = [
    { label: '总提交', value: stats.total, icon: <CheckSquareOutlined />, cls: 'ico-blue' },
    { label: '今日提交', value: stats.today, icon: <ThunderboltOutlined />, cls: 'ico-orange' },
    { label: '活跃仓库', value: stats.active, icon: <GlobalOutlined />, cls: 'ico-green' },
    { label: '监听项目', value: projects.length, icon: <FileTextOutlined />, cls: 'ico-purple' },
  ];
  return (
    <div className="stat-row">
      {cells.map((c) => (
        <div key={c.label} className="card stat-cell">
          <span className={`sc-ico ${c.cls}`}>{c.icon}</span>
          <div><b>{c.value}</b><span>{c.label}</span></div>
        </div>
      ))}
    </div>
  );
}
