import React, { useRef, useState } from 'react';
import { Alert, App, Button, Empty } from 'antd';
import { ArrowLeftOutlined, BranchesOutlined, FolderOpenOutlined, GithubOutlined, ReloadOutlined } from '@ant-design/icons';
import PageHead from '../components/PageHead.jsx';
import SearchInput from '../components/SearchInput.jsx';
import SegTabs from '../components/SegTabs.jsx';
import CommitDetailDrawer from '../features/git/CommitDetailDrawer.jsx';
import ProjectAssociationDialog from '../features/git/ProjectAssociationDialog.jsx';
import ProjectEntryDialog from '../features/git/ProjectEntryDialog.jsx';
import {
  CommitTimeline, ProjectGithubPanel, ProjectItemActions, ProjectItems,
  ProjectKpiStrip, ProjectListTab, WorkspaceSection,
} from '../features/git/ProjectWorkspaceLists.jsx';
import { githubWorkspaceHref, projectWorkspaceHref, useProjectRequest, workspaceApi, workspaceTabs } from '../features/git/projectWorkspace.js';
import { api } from '../lib/api.js';
import '../styles/project-workspace.css';

function PickerSkeleton() {
  return (
    <div className="pw-skel-picker" aria-label="正在加载项目列表">
      {Array.from({ length: 6 }).map((_, i) => (
        <div className="pw-skel-picker-item" key={i}>
          <span className="pw-skel-dot" />
          <div className="pw-skel-list-main">
            <span className="pw-skel-bar" style={{ width: `${48 + ((i * 17) % 38)}%`, height: 13 }} />
            <span className="pw-skel-bar" style={{ width: 46, height: 10 }} />
          </div>
        </div>
      ))}
    </div>
  );
}

function OverviewSkeleton() {
  return (
    <div className="pw-overview-wrap pw-skel-wrap" aria-label="正在加载项目概览">
      <div className="pw-kpi-strip">
        <div className="pw-kpi pw-kpi-hours">
          <div className="pw-kpi-main">
            <span className="pw-skel-bar" style={{ width: 72, height: 11 }} />
            <span className="pw-skel-bar" style={{ width: 88, height: 22 }} />
          </div>
          <div className="pw-week-bars">
            {[16, 22, 12, 26, 8, 8, 10].map((h, i) => (
              <span className="pw-wbar" key={i}><span className="pw-skel-bar" style={{ width: 7, height: h, borderRadius: 3 }} /></span>
            ))}
          </div>
        </div>
        {[0, 1, 2, 3].map((i) => (
          <div className="pw-kpi" key={i}>
            <span className="pw-skel-bar" style={{ width: 54, height: 11 }} />
            <span className="pw-skel-bar" style={{ width: 46, height: 20 }} />
          </div>
        ))}
      </div>
      <div className="pw-overview">
        <div className="pw-overview-main">
          <div className="pw-sec">
            <div className="pw-sec-head"><span className="pw-skel-bar" style={{ width: 64, height: 13 }} /></div>
            <div className="pw-skel-rows">
              {Array.from({ length: 5 }).map((_, i) => (
                <div className="pw-skel-list-row" key={i}>
                  <span className="pw-skel-dot" />
                  <div className="pw-skel-list-main">
                    <span className="pw-skel-bar" style={{ width: `${52 + ((i * 19) % 34)}%`, height: 13 }} />
                    <div className="pw-skel-sub">
                      <span className="pw-skel-bar" style={{ width: 38, height: 10 }} />
                      <span className="pw-skel-bar" style={{ width: 52, height: 14, borderRadius: 6 }} />
                    </div>
                  </div>
                </div>
              ))}
            </div>
          </div>
        </div>
        <div className="pw-overview-side">
          {[0, 1, 2, 3].map((s) => (
            <div className="pw-sec" key={s}>
              <div className="pw-sec-head">
                <span className="pw-skel-bar" style={{ width: 76, height: 13 }} />
                <span className="pw-skel-bar" style={{ width: 40, height: 11 }} />
              </div>
              <div className="pw-skel-row">
                <span className="pw-skel-dot" />
                <span className="pw-skel-bar" style={{ width: `${46 + s * 9}%`, height: 12 }} />
              </div>
            </div>
          ))}
        </div>
      </div>
    </div>
  );
}

function ProjectPicker({ projects, statuses, projectId, onPick }) {
  const [q, setQ] = useState('');
  const needle = q.toLocaleLowerCase().trim();
  const visible = projects?.filter((project) => !needle || [project.name, project.path, statuses[project.id]?.branch]
    .some((value) => value?.toLocaleLowerCase().includes(needle)));
  return <aside className="pw-picker" aria-label="项目列表">
    <h2>项目</h2>
    <SearchInput aria-label="搜索项目" placeholder="搜索项目" value={q} onChange={(e) => setQ(e.target.value)} />
    <div className="pw-picker-list">
      {!projects && <PickerSkeleton />}
      {visible?.map((project) => {
        const branch = statuses[project.id]?.branch;
        const active = project.id === projectId;
        return <button type="button" className={`pw-picker-item${active ? ' is-active' : ''}`} key={project.id}
          aria-current={active ? 'true' : undefined} onClick={() => onPick(project.id)}>
          <span className="pw-picker-dot" />
          <span className="pw-picker-label"><strong title={project.name}>{project.name}</strong>
            {branch && <small><BranchesOutlined /> {branch}</small>}
          </span>
        </button>;
      })}
      {projects?.length > 0 && !visible.length && <p className="pw-empty-line">没有匹配的项目</p>}
    </div>
  </aside>;
}

function ProjectWorkspace({ project, status, section, reload, go }) {
  const { message } = App.useApp();
  const [revision, setRevision] = useState(0);
  const [association, setAssociation] = useState(null);
  const [creating, setCreating] = useState(null);
  const [commit, setCommit] = useState(null);
  const [busy, setBusy] = useState(null);
  const mutation = useRef(false);
  const endpoint = workspaceApi(project.id);
  const queryRevision = revision + reload;
  const overview = useProjectRequest(endpoint, queryRevision);
  const github = project.github_slug;
  const refresh = () => setRevision((value) => value + 1);

  const act = async (key, work) => {
    if (mutation.current) return;
    mutation.current = true;
    setBusy(key);
    try {
      await work();
    } catch (e) {
      message.error(e.message || '操作失败');
    } finally {
      mutation.current = false;
      setBusy(null);
    }
  };

  const listActions = {
    go, busy: busy || (overview.loading ? 'refresh' : null), onCommit: setCommit,
    onAssociate: setAssociation, onCreate: setCreating,
    onToggle: (item) => act(`todo:${item.id}`, async () => {
      const result = await api('POST', `/api/todos/${item.id}/toggle`, {});
      if (!item.done && item.repeat && !result.item?.done) message.success('已完成本次待办');
      refresh();
    }),
    onUnlink: (kind, id) => act(`${kind}:${id}`, async () => {
      await api('DELETE', `${endpoint}/links`, { kind, id });
      message.success('已解除关联');
      refresh();
    }),
  };

  const tabItems = workspaceTabs
    .filter((t) => t.value !== 'github' || !!github)
    .map((t) => {
      const d = overview.data;
      let badge = '';
      if (d) {
        if (t.value === 'todos' && d.open_todos > 0) badge = ` ${d.open_todos}`;
        else if (t.value === 'notes' && d.notes_count > 0) badge = ` ${d.notes_count}`;
        else if (t.value === 'devlogs' && d.devlogs_count > 0) badge = ` ${d.devlogs_count}`;
        else if (t.value === 'monitors' && d.monitors_count > 0) badge = ` ${d.monitors_count}`;
        else if (t.value === 'ssh' && d.ssh_count > 0) badge = ` ${d.ssh_count}`;
      }
      return { value: t.value, label: `${t.label}${badge}` };
    });

  const activeSection = tabItems.some((t) => t.value === section) ? section : 'overview';
  const jumpTab = (next) => go(projectWorkspaceHref(project.id, next));

  return <section className="pw-workspace" aria-label={project.name}>
    <header className="pw-project-head">
      <div className="pw-identity">
        <h2>{project.name}</h2>
        <div className="pw-project-meta">
          {status?.branch && <span className="pw-branch"><BranchesOutlined /> {status.branch}</span>}
          {status?.missing && <span className="pw-status-alert">本地目录不可用</span>}
          {!!status?.dirty && <span className="pw-status-alert pw-dirty-count">{status.dirty.toLocaleString()} 项未提交</span>}
          {overview.data && <span className="pw-open-count">待完成 {overview.data.open_todos} 项</span>}
        </div>
      </div>
      <div className="pw-project-actions">
        <Button icon={<FolderOpenOutlined />} disabled={!!busy || !!status?.missing} loading={busy === 'directory'}
          onClick={() => act('directory', async () => {
            const result = await api('POST', '/api/git/open', { project_id: project.id, target: 'explorer' });
            message.success(result.message || '已打开仓库');
          })}>本地仓库</Button>
        {github && <Button icon={<GithubOutlined />} onClick={() => go(githubWorkspaceHref(github))}>GitHub</Button>}
      </div>
    </header>
    <nav className="pw-tabs">
      <SegTabs items={tabItems} ariaLabel="项目内容" value={activeSection} onChange={jumpTab} />
    </nav>
    <div key={activeSection} className={`pw-pane${activeSection === 'overview' || activeSection === 'github' ? '' : ' is-list'}`}
      role="tabpanel" aria-label={workspaceTabs.find((tab) => tab.value === activeSection)?.label}>
      {activeSection === 'overview' ? (
        <>
          {overview.error && <Alert type="error" showIcon message={overview.error}
            action={<Button size="small" onClick={refresh}>重试</Button>} />}
          {overview.loading && !overview.data && <OverviewSkeleton />}
          {overview.data && (
            <div className="pw-overview-wrap">
              <ProjectKpiStrip overview={overview.data} onJump={jumpTab} />
              <div className="pw-overview">
                <div className="pw-overview-main">
                  <WorkspaceSection title="最近提交" action={<Button size="small" type="link"
                    onClick={() => jumpTab('commits')}>查看全部</Button>}>
                    <CommitTimeline items={overview.data.commits || []} onCommit={setCommit} />
                  </WorkspaceSection>
                  {github && (
                    <WorkspaceSection title="GitHub PR / Issue" action={<Button size="small" type="link"
                      onClick={() => jumpTab('github')}>展开全部</Button>}>
                      <ProjectGithubPanel projectId={project.id} githubSlug={github}
                        revision={queryRevision} go={go} compact />
                    </WorkspaceSection>
                  )}
                  <WorkspaceSection title="关联开发日志" count={overview.data.devlogs_count}
                    action={<ProjectItemActions kind="devlog" onAssociate={setAssociation} onCreate={setCreating} />}>
                    <ProjectItems kind="devlog" items={overview.data.devlogs || []} {...listActions} />
                  </WorkspaceSection>
                </div>
                <div className="pw-overview-side">
                  <WorkspaceSection title="关联待办" count={overview.data.open_todos}
                    action={<ProjectItemActions kind="todo" onAssociate={setAssociation} onCreate={setCreating} />}>
                    <ProjectItems kind="todo" items={overview.data.todos || []} {...listActions} />
                  </WorkspaceSection>
                  <WorkspaceSection title="调研笔记" count={overview.data.notes_count}
                    action={<ProjectItemActions kind="note" onAssociate={setAssociation} onCreate={setCreating} />}>
                    <ProjectItems kind="note" items={overview.data.notes || []} {...listActions} />
                  </WorkspaceSection>
                  <WorkspaceSection title="线上站点状态" count={overview.data.monitors_count}
                    action={<ProjectItemActions kind="monitor" onAssociate={setAssociation} onCreate={setCreating} />}>
                    <ProjectItems kind="monitor" items={overview.data.monitors || []} {...listActions} />
                  </WorkspaceSection>
                  <WorkspaceSection title="对应 SSH 服务器" count={overview.data.ssh_count}
                    action={<ProjectItemActions kind="ssh" onAssociate={setAssociation} onCreate={setCreating} />}>
                    <ProjectItems kind="ssh" items={overview.data.ssh_hosts || []} {...listActions} />
                  </WorkspaceSection>
                </div>
              </div>
            </div>
          )}
        </>
      ) : activeSection === 'github' ? (
        <ProjectGithubPanel projectId={project.id} githubSlug={github} revision={queryRevision} go={go} />
      ) : (
        <ProjectListTab key={activeSection} projectId={project.id} section={activeSection}
          revision={queryRevision} {...listActions} />
      )}
    </div>
    {association && <ProjectAssociationDialog project={project} kind={association}
      onClose={() => setAssociation(null)} onLinked={() => { setAssociation(null); refresh(); }} />}
    {creating && <ProjectEntryDialog project={project} kind={creating} onClose={() => setCreating(null)}
      onCreated={(item) => {
        const isTodo = creating === 'todo';
        const href = isTodo ? `#/todo?focus=${item.id}` : `#/notes/${encodeURIComponent(item.uid)}`;
        setCreating(null);
        refresh();
        message.success(<span>已新建并关联到项目 <Button type="link" size="small" onClick={() => go(href)}>打开</Button></span>);
      }} />}
    {commit && <CommitDetailDrawer commit={commit} onClose={() => setCommit(null)} />}
  </section>;
}

export default function ProjectWorkspacePage({ projectId, section, go }) {
  const [revision, setRevision] = useState(0);
  const projects = useProjectRequest('/api/report/projects', revision);
  const status = useProjectRequest(projects.data?.projects.length ? '/api/git/status' : null, revision);
  const entries = projects.data?.projects;
  const project = projectId ? entries?.find((item) => item.id === projectId) : entries?.[0];
  const tab = workspaceTabs.some((item) => item.value === section) ? section : 'overview';
  const baseHref = project ? `#/git?project_id=${project.id}` : '#/git';

  return <div className="page-screen pw-page">
    <PageHead icon={<GithubOutlined />} title="项目视图"
      sub={<Button type="text" size="small" icon={<ArrowLeftOutlined />} onClick={() => go(baseHref)}>返回 Git 项目</Button>}
      acts={<Button icon={<ReloadOutlined />} loading={projects.loading || status.loading} onClick={() => setRevision((n) => n + 1)}>刷新</Button>} />
    {status.error && <Alert type="warning" showIcon message={`未能读取实时仓库状态：${status.error}`} />}
    {projects.error ? <Alert type="error" showIcon message={projects.error}
      action={<Button size="small" onClick={() => setRevision((n) => n + 1)}>重试</Button>} /> : (
      <div className="pw-layout">
        <ProjectPicker projects={entries} statuses={status.data?.statuses || {}} projectId={project?.id}
          onPick={(id) => go(projectWorkspaceHref(id))} />
        {project ? <ProjectWorkspace key={project.id} project={project} status={status.data?.statuses?.[project.id]}
          section={tab} reload={revision} go={go} /> : (
          <div className="pw-workspace pw-placeholder">
            {projects.loading ? <OverviewSkeleton /> : (
              <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description={entries?.length ? '项目不存在，请从左侧选择' : '还没有 Git 项目'}>
                {!entries?.length && <Button onClick={() => go('#/git')}>前往添加仓库</Button>}
              </Empty>
            )}
          </div>
        )}
      </div>
    )}
  </div>;
}
