import React, { useCallback, useEffect, useMemo, useState } from 'react';
import { App as AntApp, Switch, Tooltip } from 'antd';
import {
  AppstoreAddOutlined, BranchesOutlined, CodeOutlined, DeleteOutlined,
  EditOutlined, FolderOpenOutlined, GithubOutlined, PlusOutlined,
  ReloadOutlined, SyncOutlined, UserOutlined, WarningOutlined,
} from '@ant-design/icons';
import { api } from '../../lib/api.js';
import { fmtAgo } from '../../lib/util.js';
import SearchInput from '../../components/SearchInput.jsx';
import { fmtAuthorNames } from './gitUtils.js';
import {
  AddProjectModal, AuthorFilterModal, BatchScanModal,
  DeleteProjectModal, EditProjectModal,
} from './ProjectModals.jsx';

/* 左侧仓库导航栏：支持实时分支 / 脏工作区 / 领先落后状态 + 批量扫描 + 底部固定快捷面板 */
export default function ProjectRail({
  projects,
  statuses,
  statusLoading,
  activeId,
  onSelect,
  onChanged,
  onRefresh,
  onRefreshStatus,
}) {
  const { message } = AntApp.useApp();
  const [counts, setCounts] = useState({});
  const [addOpen, setAddOpen] = useState(false);
  const [scanOpen, setScanOpen] = useState(false);
  const [syncing, setSyncing] = useState({});
  const [opening, setOpening] = useState('');
  const [delTarget, setDelTarget] = useState(null);
  const [authorEdit, setAuthorEdit] = useState(null);
  const [editTarget, setEditTarget] = useState(null);
  const [pq, setPq] = useState('');

  const projectsLoading = projects === null;
  const list = projects ?? [];
  const expandable = list.length > 4;
  const visible = useMemo(() => {
    const s = pq.trim().toLowerCase();
    if (!s) return list;
    return list.filter((p) => (
      p.name.toLowerCase().includes(s)
      || (p.path || '').toLowerCase().includes(s)
      || (statuses?.[p.id]?.branch || '').toLowerCase().includes(s)
    ));
  }, [list, pq, statuses]);

  const sel = list.find((p) => p.id === activeId) || null;
  const selStatus = sel ? statuses?.[sel.id] : null;
  const selAuthorNames = fmtAuthorNames(sel?.author_filter);

  const loadCounts = useCallback(async () => {
    try {
      const d = await api('GET', '/api/report/projects');
      setCounts(d.today_commits || {});
      onChanged?.(d.projects || []);
    } catch (error) {
      message.error(error.message || '项目列表读取失败');
      onChanged?.((current) => current ?? []);
    }
  }, [onChanged, message]);

  useEffect(() => { loadCounts(); }, [loadCounts]);

  const sync = async (p) => {
    setSyncing((s) => ({ ...s, [p.id]: true }));
    try {
      const r = await api('POST', `/api/report/projects/${p.id}/sync`);
      if (r.error) message.error(`${p.name}：${r.error}`);
      else message.success(`${p.name}：收集 ${r.added} 条新提交`);
      loadCounts();
      onRefresh?.();
      onRefreshStatus?.(p.id);
    } catch (e) { message.error(e.message); }
    setSyncing((s) => ({ ...s, [p.id]: false }));
  };

  const toggle = async (p, active) => {
    try {
      await api('PUT', `/api/report/projects/${p.id}`, { active });
      loadCounts();
      onRefresh?.();
    } catch (e) { message.error(e.message); }
  };

  const openTarget = async (p, target) => {
    setOpening(target);
    try {
      const r = await api('POST', '/api/git/open', { project_id: p.id, target });
      message.success(r.message || '已打开');
    } catch (e) { message.error(e.message); }
    setOpening('');
  };

  return (
    <aside className="gt-rail">
      <div className="gt-rail-head">
        <div className="gt-rail-btns">
          <button type="button" className="gt-add" onClick={() => setAddOpen(true)}>
            <PlusOutlined />
            <span>添加</span>
            <span className="proj-n">{projectsLoading ? '…' : list.length}</span>
          </button>
          <Tooltip title="扫描父目录批量导入本地 Git 仓库">
            <button type="button" className="gt-scan-btn" onClick={() => setScanOpen(true)}>
              <AppstoreAddOutlined />
              <span>批量扫描</span>
            </button>
          </Tooltip>
          <Tooltip title="刷新所有仓库实时分支与工作区状态">
            <button
              type="button"
              className="gt-icon-btn"
              onClick={() => onRefreshStatus?.()}
              disabled={statusLoading}
              aria-label="刷新仓库状态"
            >
              <ReloadOutlined spin={statusLoading} />
            </button>
          </Tooltip>
        </div>

        {expandable && (
          <SearchInput
            size="small"
            className="proj-filter"
            placeholder="筛选项目名 / 分支 / 路径"
            value={pq}
            onChange={(e) => setPq(e.target.value)}
          />
        )}
      </div>

      <div className="gt-rail-list">
        <button
          type="button"
          className={`gt-proj all${!activeId ? ' on' : ''}`}
          onClick={() => onSelect(null)}
        >
          <GithubOutlined className="gt-proj-ico" />
          <span className="gt-proj-name">全部仓库</span>
          <span className="gt-proj-today">{projectsLoading ? '加载中' : `${list.length} 个`}</span>
        </button>

        {projectsLoading ? (
          <div className="gt-skel-rail" aria-label="正在加载仓库列表">
            {[74, 58, 82, 64, 70, 56, 76, 62].map((w, idx) => (
              <div className="gt-skel-proj" key={idx}>
                <div className="gt-skel-proj-top">
                  <span className="gt-skel-dot" />
                  <span className="gt-skel-bar" style={{ width: `${w}%`, height: 13 }} />
                  <span className="gt-skel-pill" style={{ width: 26, height: 14, marginLeft: 'auto' }} />
                </div>
                <div className="gt-skel-proj-sub">
                  <span className="gt-skel-pill" style={{ width: 64, height: 16 }} />
                  <span className="gt-skel-pill" style={{ width: 34, height: 16 }} />
                </div>
              </div>
            ))}
          </div>
        ) : visible.length === 0 ? (
          <div className="gt-proj empty">{list.length === 0 ? '还没有监听仓库' : '没有匹配项目'}</div>
        ) : visible.map((p) => {
          const on = activeId === p.id;
          const today = counts[p.id] ?? 0;
          const st = statuses?.[p.id];
          const isDirty = st?.ok && st.dirty > 0;
          const isMissing = st?.missing;
          return (
            <div
              key={p.id}
              className={`gt-proj${on ? ' on' : ''}${p.active ? '' : ' off'}`}
              role="button"
              aria-pressed={on}
              tabIndex={0}
              onClick={() => onSelect(on ? null : p.id)}
              onKeyDown={(e) => { if (e.key === 'Enter') onSelect(on ? null : p.id); }}
            >
              <div className="gt-proj-top">
                <i
                  className={`gt-proj-dot${isMissing ? ' err' : today > 0 ? ' hot' : isDirty ? ' dirty' : ''}`}
                  aria-hidden="true"
                />
                <span className="gt-proj-name" title={p.path}>{p.name}</span>
                {(p.category || 'work') === 'personal' && <span className="gt-proj-cat personal">个人</span>}
                {!p.active && <span className="gt-proj-off">停</span>}
                {today > 0 && (
                  <span className="gt-proj-today" title={`今日 ${today} 条提交`}>{today}</span>
                )}
                <span className="gt-proj-switch" onClick={(e) => e.stopPropagation()}>
                  <Switch size="small" checked={p.active} onChange={(v) => toggle(p, v)} />
                </span>
              </div>

              {(st?.ok || isMissing) ? (
                <div className="gt-proj-sub">
                  {isMissing ? (
                    <span className="gt-st-badge err" title={st.error || '目录不存在'}>
                      <WarningOutlined /> 目录失效
                    </span>
                  ) : (
                    <>
                      <span className="gt-branch-pill" title={`分支 ${st.branch}${st.head ? ` (${st.head})` : ''}`}>
                        <BranchesOutlined /> {st.branch}
                      </span>
                      {st.dirty > 0 && (
                        <span
                          className="gt-st-badge dirty"
                          title={`未提交改动 ${st.dirty}（暂存 ${st.staged} / 修改 ${st.unstaged} / 未跟踪 ${st.untracked}）`}
                        >
                          M{st.dirty}
                        </span>
                      )}
                      {st.ahead > 0 && (
                        <span className="gt-st-badge ahead" title={`领先远端 ${st.ahead} 次提交`}>
                          ↑{st.ahead}
                        </span>
                      )}
                      {st.behind > 0 && (
                        <span className="gt-st-badge behind" title={`落后远端 ${st.behind} 次提交`}>
                          ↓{st.behind}
                        </span>
                      )}
                    </>
                  )}
                </div>
              ) : statusLoading ? (
                <div className="gt-proj-sub">
                  <span className="gt-skel-pill" style={{ width: 62, height: 15 }} />
                </div>
              ) : null}
            </div>
          );
        })}
      </div>

      <div className={`gt-rail-panel${sel ? '' : ' empty'}`}>
        {sel ? (
          <>
            <div className="gt-rail-panel-top">
              <span className="gt-rail-panel-name" title={sel.path}>{sel.name}</span>
              <span className={`gt-proj-cat${(sel.category || 'work') === 'personal' ? ' personal' : ''}`}>
                {(sel.category || 'work') === 'personal' ? '个人' : '工作'}
              </span>
              {selAuthorNames && (
                <Tooltip title={`仅同步：${sel.author_filter}`}>
                  <span className="proj-author-badge">↑ {selAuthorNames}</span>
                </Tooltip>
              )}
              <span className="gt-rail-panel-meta">
                {sel.last_sync ? fmtAgo(sel.last_sync) : '未同步'}
              </span>
            </div>

            {selStatus?.ok && (
              <div className="gt-rail-panel-st" title={sel.path}>
                <span className="gt-branch-pill"><BranchesOutlined /> {selStatus.branch}</span>
                <span className="gt-rail-panel-path">{sel.path}</span>
              </div>
            )}

            <div className="gt-open-acts">
              <Tooltip title="在资源管理器打开目录">
                <button
                  type="button"
                  className="gt-open-btn"
                  disabled={opening === 'explorer'}
                  onClick={() => openTarget(sel, 'explorer')}
                >
                  <FolderOpenOutlined /> 目录
                </button>
              </Tooltip>
              <Tooltip title="在外部终端打开">
                <button
                  type="button"
                  className="gt-open-btn"
                  disabled={opening === 'terminal'}
                  onClick={() => openTarget(sel, 'terminal')}
                >
                  <CodeOutlined /> 终端
                </button>
              </Tooltip>
              <Tooltip title="用 VS Code 打开">
                <button
                  type="button"
                  className="gt-open-btn"
                  disabled={opening === 'vscode'}
                  onClick={() => openTarget(sel, 'vscode')}
                >
                  VS Code
                </button>
              </Tooltip>
              <Tooltip title="用 Cursor 打开">
                <button
                  type="button"
                  className="gt-open-btn"
                  disabled={opening === 'cursor'}
                  onClick={() => openTarget(sel, 'cursor')}
                >
                  Cursor
                </button>
              </Tooltip>
            </div>

            <div className="gt-proj-acts">
              <button
                type="button"
                className="proj-mini"
                onClick={() => setEditTarget(sel)}
                aria-label="编辑项目"
              >
                <EditOutlined /> 编辑
              </button>
              <button
                type="button"
                className="proj-mini"
                onClick={() => setAuthorEdit(sel)}
                aria-label="上传人过滤"
              >
                <UserOutlined /> 上传人
              </button>
              <button
                type="button"
                className="proj-mini"
                onClick={() => sync(sel)}
                disabled={!!syncing[sel.id]}
                aria-label="同步"
              >
                <SyncOutlined spin={!!syncing[sel.id]} /> 同步
              </button>
              <button
                type="button"
                className="proj-mini danger"
                onClick={() => setDelTarget(sel)}
                aria-label="删除"
              >
                <DeleteOutlined /> 删除
              </button>
            </div>
          </>
        ) : (
          <div className="gt-rail-panel-hint">
            {projectsLoading ? '正在加载本地仓库列表…' : `选中仓库查看状态或管理（共 ${list.length} 个）`}
          </div>
        )}
      </div>

      <AddProjectModal
        open={addOpen}
        onClose={() => setAddOpen(false)}
        onAdded={() => { loadCounts(); onSelect(null); onRefresh?.(); onRefreshStatus?.(); }}
      />
      <BatchScanModal
        open={scanOpen}
        onClose={() => setScanOpen(false)}
        onAdded={() => { loadCounts(); onSelect(null); onRefresh?.(); onRefreshStatus?.(); }}
      />
      <EditProjectModal
        open={!!editTarget}
        project={editTarget}
        onClose={() => setEditTarget(null)}
        onSaved={() => { loadCounts(); onRefresh?.(); onRefreshStatus?.(); }}
      />
      <AuthorFilterModal
        open={!!authorEdit}
        project={authorEdit}
        onClose={() => setAuthorEdit(null)}
        onSaved={() => { loadCounts(); onRefresh?.(); }}
      />
      <DeleteProjectModal
        open={!!delTarget}
        project={delTarget}
        onClose={() => setDelTarget(null)}
        onDeleted={(p) => {
          if (activeId === p.id) onSelect(null);
          loadCounts();
          onRefresh?.();
          onRefreshStatus?.();
        }}
      />
    </aside>
  );
}
