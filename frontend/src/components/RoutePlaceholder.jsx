import React from 'react';
import { BookOutlined, FundProjectionScreenOutlined, GithubOutlined } from '@ant-design/icons';
import PageHead from './PageHead.jsx';
import { GitPageSkeleton } from '../features/git/GitSkeleton.jsx';
import { OverviewSkeleton, PickerSkeleton } from '../features/git/ProjectSkeleton.jsx';
import { MemListSkeleton } from '../features/memory/MemorySkeleton.jsx';
import { RecSkeleton } from '../features/record/RecordSkeleton.jsx';
import { DailySkeleton } from '../features/records/DailySkeleton.jsx';
import { DevlogSkeleton } from '../features/records/DevlogSkeleton.jsx';
import { ReportDocSkeleton } from '../features/reports/ReportSkeleton.jsx';
import { TodoListSkeleton } from '../features/todo/TodoSkeleton.jsx';
import { RepoRailSkeleton, RepoWorkspaceShellSkeleton } from '../features/trending/RepoWorkspaceSkeleton.jsx';
import { TrendSkeleton } from '../features/trending/TrendSkeleton.jsx';
import {
  AutoRouteSkeleton, ClipboardRouteSkeleton, InboxRouteSkeleton, MediaTasksRouteSkeleton,
  MonitorRouteSkeleton, PortsRouteSkeleton, SitesRouteSkeleton, SshRouteSkeleton,
} from './route-skeletons/dailySkeletons.jsx';
import {
  AudioRouteSkeleton, CompareRouteSkeleton, FilesRouteSkeleton, ImagesRouteSkeleton,
  Pdf2CadRouteSkeleton, PdfToolsRouteSkeleton, ScreenshotRouteSkeleton, UploadRouteSkeleton,
  VideosRouteSkeleton,
} from './route-skeletons/mediaToolSkeletons.jsx';
import {
  DevToolsRouteSkeleton, IpRouteSkeleton, JsonRouteSkeleton, LanRouteSkeleton,
  MShareRouteSkeleton, PasswordsRouteSkeleton, ProxyRouteSkeleton, QrRouteSkeleton,
} from './route-skeletons/netDataSkeletons.jsx';
import {
  AboutRouteSkeleton, ChangelogRouteSkeleton, CountdownRouteSkeleton, DecisionRouteSkeleton,
  LifeRouteSkeleton, SettingsRouteSkeleton, ToolboxRouteSkeleton,
} from './route-skeletons/miscSkeletons.jsx';
import { Bar } from './route-skeletons/primitives.jsx';
import '../styles/project-workspace.css';
import '../styles/record.css';
import '../styles/reports.css';
import '../styles/repo-workspace.css';
import '../styles/trending.css';
import '../styles/record-workspace.css';
import '../styles/inbox.css';
import '../styles/media-tasks.css';
import '../styles/sites.css';
import '../features/ports/monitor.css';
import '../styles/proxy.css';
import '../styles/auto-workspace.css';
import '../styles/ssh.css';
import '../styles/ssh-workspace.css';
import '../styles/ssh-files.css';
import '../styles/compare.css';
import '../styles/files.css';
import '../styles/pdfs.css';
import '../styles/screenshot.css';
import '../styles/upload.css';
import '../styles/qr.css';
import '../styles/json.css';
import '../styles/json-panels.css';
import '../styles/devtools.css';
import '../styles/ip.css';
import '../styles/lan.css';
import '../styles/mshare.css';
import '../styles/passwords.css';
import '../styles/countdown.css';
import '../styles/life.css';
import '../styles/life-bar.css';
import '../styles/decision.css';
import '../styles/toolbox.css';
import '../styles/changelog.css';
import '../styles/route-skeletons.css';

function preference(key, session = false) {
  try { return (session ? sessionStorage : localStorage).getItem(key); }
  catch { return null; }
}

function PlaceholderLine({ width, height = 12 }) {
  return <Bar width={width} height={height} />;
}

function ProjectRouteSkeleton() {
  return (
    <div className="page-screen pw-page">
      <PageHead title="项目视图" icon={<GithubOutlined />} sub={<PlaceholderLine width={96} />}
        acts={<PlaceholderLine width={64} height={32} />} />
      <div className="pw-layout">
        <aside className="pw-picker">
          <h2>项目</h2>
          <PlaceholderLine width="100%" height={32} />
          <div className="pw-picker-list"><PickerSkeleton /></div>
        </aside>
        <div className="pw-workspace pw-placeholder"><OverviewSkeleton /></div>
      </div>
    </div>
  );
}

function TodoRouteSkeleton({ icon }) {
  return (
    <div className="page-screen todo-screen">
      <PageHead title="待办" icon={icon} sub="快速捕捉 · 到点提醒 · 专注每一天"
        stats={<span><PlaceholderLine width={228} /></span>} acts={<PlaceholderLine width={232} height={32} />} />
      <div className="td-workbench">
        <div className="td-panel td-main-col">
          <div className="td-capture"><PlaceholderLine width="100%" height={32} /></div>
          <div className="td-nav-bar"><PlaceholderLine width={230} height={28} /></div>
          <div className="td-filter-bar"><PlaceholderLine width={240} height={24} /></div>
          <TodoListSkeleton />
        </div>
        <aside className="td-panel td-side-col route-todo-side">
          <PlaceholderLine width={110} />
          <PlaceholderLine width="100%" height={80} />
          <PlaceholderLine width="100%" height={60} />
        </aside>
      </div>
    </div>
  );
}

function RecordsRouteSkeleton({ tab }) {
  const devlog = (tab || preference('vigil.records.tab', true)) === 'devlog';
  const materials = preference('daymark_devlog_mat_open') !== '0';
  return (
    <div className="page-screen records-page">
      <PageHead className="rec-page-head" icon={<BookOutlined />} title="记录" sub="日报随手记 · 开发日志沉淀"
        tools={<>
          <PlaceholderLine width={142} height={32} />
          <div className="rec-nav"><PlaceholderLine width={200} height={28} /></div>
          <div className="rec-day-strip">
            {Array.from({ length: 7 }, (_, i) => <PlaceholderLine key={i} width={42} height={28} />)}
          </div>
        </>} />
      <div className="rec-body">
        {devlog ? (
          <div className="devlog-page">
            <div className={`dl-stage${materials ? ' has-mat' : ''}`}>
              <div className="dl-main-card">
                <div className="dl-actions"><PlaceholderLine width={220} height={24} /></div>
                <div className="dl-work"><div className="dl-edit"><DevlogSkeleton /></div></div>
              </div>
              {materials && (
                <aside className="dl-mat-card">
                  <div className="dl-mat-head"><PlaceholderLine width={84} /></div>
                  <div className="dl-mat-skel">
                    {[0, 1, 2].map((i) => <div key={i} className="dl-mat-skel-row" />)}
                  </div>
                </aside>
              )}
            </div>
          </div>
        ) : <DailySkeleton layout={preference('daymark_daily_layout_v1')} />}
      </div>
    </div>
  );
}

function ReportsRouteSkeleton() {
  const collapsed = preference('vigil.reports.lib') === '0';
  return (
    <div className="page-screen reports-page">
      <PageHead icon={<FundProjectionScreenOutlined />} title="报告" sub="周报 / 月报 / 季报 / 年报"
        stats={<span><PlaceholderLine width={165} /></span>} tools={<PlaceholderLine width={234} height={32} />} />
      <div className={`reports-workspace${collapsed ? ' lib-collapsed' : ''}`}>
        <aside className={`reports-lib${collapsed ? ' is-collapsed' : ''}`}>
          <div className={collapsed ? 'rlib-mini' : 'rlib-full'}>
            <div className="rlib-skel"><i /><i /><i /><i /></div>
          </div>
        </aside>
        <div className="report-workbench">
          <div className="report-body">
            <div className="card report-sheet-shell">
              <div className="gen-head report-head"><PlaceholderLine width={210} height={28} /></div>
              <section className="gen-doc report-doc">
                <div className="report-subbar"><PlaceholderLine width={155} /></div>
                <ReportDocSkeleton />
              </section>
            </div>
          </div>
        </div>
      </div>
    </div>
  );
}

function TrendingRouteSkeleton({ route }) {
  const repos = route?.tab === 'my-repos' || route?.repo;
  return (
    <div className="page-screen trend-page">
      <PageHead title="GitHub 热榜" icon={<GithubOutlined />}
        tools={<PlaceholderLine width={385} height={32} />} />
      {repos ? (
        <section className="trend-my-repos">
          <div className="repo-work-layout"><RepoRailSkeleton /><RepoWorkspaceShellSkeleton /></div>
        </section>
      ) : (
        <>
          <div className="trend-toolbar card">
            <div className="trend-toolbar-row"><div className="trend-tabs-skel"><i /><i /><i /></div></div>
            <div className="trend-toolbar-row sub"><PlaceholderLine width={255} height={24} /></div>
          </div>
          <TrendSkeleton compact={preference('vigil_trend_view') === 'compact'} />
        </>
      )}
    </div>
  );
}

function MemoryRouteSkeleton({ icon }) {
  return (
    <div className="page page-screen mem-screen">
      <PageHead title="屏幕记忆" icon={icon} sub="截存画面全文可搜 · 时间分布统计 · 数据只存本机"
        tools={<PlaceholderLine width={155} height={32} />} />
      <div className="mem-live"><PlaceholderLine width={245} height={24} /></div>
      <div className="mem-view">
        <div className="mem-filters"><PlaceholderLine width="100%" height={32} /></div>
        <div className="mem-scroll"><MemListSkeleton /></div>
      </div>
    </div>
  );
}

export default function RoutePlaceholder({ page, route, title, icon }) {
  let content;
  switch (page) {
    case 'git':
      content = route?.projectView ? <ProjectRouteSkeleton /> : <div className="gt-page-host"><GitPageSkeleton /></div>;
      break;
    case 'todo': content = <TodoRouteSkeleton icon={icon} />; break;
    case 'records': content = <RecordsRouteSkeleton tab={route?.tab} />; break;
    case 'reports': content = <ReportsRouteSkeleton />; break;
    case 'trending': content = <TrendingRouteSkeleton route={route} />; break;
    case 'record': content = <div className="page rec-screen"><RecSkeleton /></div>; break;
    case 'memory': content = <MemoryRouteSkeleton icon={icon} />; break;
    case 'inbox': content = <InboxRouteSkeleton />; break;
    case 'mediaTasks': content = <MediaTasksRouteSkeleton />; break;
    case 'clipboard': content = <ClipboardRouteSkeleton />; break;
    case 'sites': content = <SitesRouteSkeleton />; break;
    case 'ports': content = <PortsRouteSkeleton />; break;
    case 'proxy': content = <ProxyRouteSkeleton />; break;
    case 'auto': content = <AutoRouteSkeleton />; break;
    case 'monitor': content = <MonitorRouteSkeleton />; break;
    case 'ssh': content = <SshRouteSkeleton />; break;
    case 'images': content = <ImagesRouteSkeleton />; break;
    case 'videos': content = <VideosRouteSkeleton />; break;
    case 'audio': content = <AudioRouteSkeleton />; break;
    case 'compare': content = <CompareRouteSkeleton />; break;
    case 'files': content = <FilesRouteSkeleton />; break;
    case 'pdftools': content = <PdfToolsRouteSkeleton />; break;
    case 'pdf2cad': content = <Pdf2CadRouteSkeleton />; break;
    case 'screenshot': content = <ScreenshotRouteSkeleton />; break;
    case 'upload': content = <UploadRouteSkeleton />; break;
    case 'qr': content = <QrRouteSkeleton />; break;
    case 'json': content = <JsonRouteSkeleton />; break;
    case 'devtools': content = <DevToolsRouteSkeleton />; break;
    case 'ip': content = <IpRouteSkeleton />; break;
    case 'lan': content = <LanRouteSkeleton />; break;
    case 'mshare': content = <MShareRouteSkeleton />; break;
    case 'passwords': content = <PasswordsRouteSkeleton />; break;
    case 'countdown': content = <CountdownRouteSkeleton />; break;
    case 'life': content = <LifeRouteSkeleton />; break;
    case 'decision': content = <DecisionRouteSkeleton />; break;
    case 'toolbox': content = <ToolboxRouteSkeleton />; break;
    case 'changelog': content = <ChangelogRouteSkeleton />; break;
    case 'settings': content = <SettingsRouteSkeleton route={route} />; break;
    case 'about': content = <AboutRouteSkeleton />; break;
    default:
      content = (
        <div className="page-screen">
          <PageHead icon={icon} title={title} sub={<PlaceholderLine width={140} />} />
          <div className="card" style={{ flex: 1, padding: 16 }}>
            <PlaceholderLine width={220} height={30} />
            <div className="fm-skel" style={{ marginTop: 18 }}>
              {Array.from({ length: 8 }, (_, i) => <div className="fm-skel-row" key={i} />)}
            </div>
          </div>
        </div>
      );
      break;
  }
  return (
    <div className="route-placeholder" role="status" aria-label={`正在加载${title}`}>
      <div className="route-placeholder-content" aria-hidden="true">{content}</div>
    </div>
  );
}
