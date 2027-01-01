import React from 'react';
import {
  ApiOutlined, CodeOutlined, GlobalOutlined, InboxOutlined,
  ProfileOutlined, SnippetsOutlined, ThunderboltOutlined,
} from '@ant-design/icons';
import PageHead from '../PageHead.jsx';
import {
  Bar, bars, Box, Col, FormFields, IconTile,
  KvRows, ListRow, PanelHeader, Row, TextLines,
} from './primitives.jsx';

export function InboxRouteSkeleton() {
  return (
    <div className="page record-workspace inbox-page">
      <PageHead
        icon={<InboxOutlined />} title="统一收件箱"
        sub="截图识字、剪贴板、速记与跨模块收集统一在此整理分流"
        acts={bars([168, 92, 96])}
      />
      <div className="rw-container">
        <div className="rw-split">
          <section className="rw-list">
            <div className="rw-list-head">
              <Bar width="100%" height={34} radius={8} />
              <Bar width="100%" height={32} radius={8} />
              <Row gap={6}>{bars([50, 58, 54], 24, 999)}</Row>
            </div>
            <div className="rw-list-view">
              <div className="rw-rows ib-rows">
                {Array.from({ length: 7 }, (_, i) => (
                  <button key={i} type="button" tabIndex={-1} className="rw-row inbox-row" aria-current={i === 0 ? 'true' : undefined}>
                    <span className="rw-icon rp-skel-fill" />
                    <span className="rw-row-main">
                      <span className="ib-row-top">
                        <strong className="rw-row-title"><Bar width={`${58 + (i % 3) * 12}%`} height={13} /></strong>
                        <Bar width={38} height={11} />
                      </span>
                      <span className="rw-row-copy"><Bar width="88%" height={12} /></span>
                      <span className="rw-row-meta ib-row-meta">
                        <span className="ib-row-src rp-skel-fill"><Bar width={30} height={13} /></span>
                        <Bar width={54} height={11} />
                      </span>
                    </span>
                    <Bar width={12} height={12} radius={4} />
                  </button>
                ))}
              </div>
            </div>
          </section>
          <section className="rw-detail">
            <div className="rw-detail-view">
              <div className="rp-detail-body">
                <div className="rp-detail-head">
                  <Row gap={10} style={{ justifyContent: 'space-between' }}>
                    <Bar width={210} height={20} />
                    <Row gap={8}>{bars([72, 84, 32], 30, 8)}</Row>
                  </Row>
                  <Bar width={280} height={12} style={{ marginTop: 12 }} />
                  <Row gap={8} style={{ marginTop: 12 }}>{bars([86, 92, 104], 30, 8)}</Row>
                </div>
                <div className="rp-detail-content">
                  <FormFields count={2} height={36} />
                  <Box height={150} radius={12} />
                  <TextLines widths={['92%', '78%', '96%']} />
                </div>
              </div>
            </div>
          </section>
        </div>
      </div>
    </div>
  );
}

export function MediaTasksRouteSkeleton() {
  return (
    <div className="page record-workspace media-tasks-page">
      <PageHead
        icon={<ProfileOutlined />} title="后台任务中心" sub="音频、视频和 PDF 处理"
        acts={bars([76, 104])}
      />
      <div className="rw-container">
        <div className="rw-split">
          <section className="rw-list">
            <div className="rw-list-head">
              <Bar width="100%" height={34} radius={8} />
            </div>
            <div className="rw-list-view">
              <div className="rw-rows">
                {Array.from({ length: 9 }, (_, i) => (
                  <button key={i} type="button" tabIndex={-1} className="rw-row media-task-row">
                    <span className="rw-icon rp-skel-fill" />
                    <span className="rw-row-main">
                      <strong className="rw-row-title"><Bar width={`${52 + (i % 3) * 10}%`} height={13} /></strong>
                      <span className="rw-row-meta"><Bar width={112} height={11} /></span>
                    </span>
                    <Box width={52} height={22} radius={999} />
                  </button>
                ))}
              </div>
            </div>
          </section>
          <section className="rw-detail">
            <div className="rw-detail-view">
              <div className="rp-detail-body">
                <div className="rp-detail-head">
                  <Row gap={10} style={{ justifyContent: 'space-between' }}>
                    <Bar width={240} height={20} />
                    <Bar width={64} height={24} radius={999} />
                  </Row>
                  <Bar width={360} height={12} style={{ marginTop: 12 }} />
                </div>
                <div className="rp-detail-content">
                  <KvRows count={4} gap={16} />
                  <Box height={180} radius={12} />
                  <TextLines widths={['88%', '64%']} />
                </div>
              </div>
            </div>
          </section>
        </div>
      </div>
    </div>
  );
}

export function ClipboardRouteSkeleton() {
  return (
    <div className="page-screen clipboard-screen">
      <PageHead
        icon={<SnippetsOutlined />} title="剪贴板"
        sub="复制过的文字 / 图片 / 文件，点一下就能再复制"
        acts={bars([70, 92, 80, 210])}
      />
      <div className="clip-body card">
        <div className="clip-toolbar">
          <Bar width={300} height={32} radius={8} />
          <Row gap={6}>{bars([46, 46, 46, 46, 46], 26, 999)}</Row>
        </div>
        <div className="clip-syncbar" />
        <div className="clip-list">
          {[0, 1].map((g) => (
            <div className="clip-switch" key={g} style={{ marginBottom: 14 }}>
              <div className="clip-day"><Bar width={112} height={13} /></div>
              {Array.from({ length: 4 }, (_, i) => (
                <div className="clip-card" key={i}>
                  <div className="clip-lead">
                    {(i + g) % 3 === 0 ? <Box width={68} height={44} radius={8} /> : <Box width={38} height={38} radius={10} />}
                  </div>
                  <div className="clip-card-main">
                    <Bar width={['86%', '72%', '94%'][i]} height={13} />
                    {(i + g) % 3 === 0 && <Bar width={180} height={11} />}
                  </div>
                  <div className="clip-meta"><Bar width={44} height={22} radius={6} /><Bar width={64} height={11} /><Bar width={48} height={11} /></div>
                </div>
              ))}
            </div>
          ))}
        </div>
      </div>
    </div>
  );
}

export function SitesRouteSkeleton() {
  return (
    <div className="page-screen sites-screen">
      <PageHead
        className="fit-none" icon={<GlobalOutlined />} title="站点监控"
        acts={bars([64, 32, 88, 88, 92, 88, 104])}
      />
      <div className="sites-scroll">
        <div className="sm-summary">
          {[0, 1, 2, 3].map((i) => (
            <button key={i} type="button" tabIndex={-1} className="sm-stat-card">
              <span><span className="anticon rp-skel-fill" /><Bar width={64} height={13} /></span>
              <strong><Bar width={44} height={20} /></strong>
              <small><Bar width={96} height={12} /></small>
            </button>
          ))}
        </div>
        <section className="sm-panel">
          <div className="sm-toolbar">
            <Bar width={252} height={38} radius={10} />
            <div className="sm-tools"><Row gap={8}>{bars([110, 108, 196], 32, 8)}</Row></div>
          </div>
          <div className="sm-table">
            <div className="sm-health">
              <div className="sm-row sm-captions">
                {Array.from({ length: 7 }, (_, i) => <Bar key={i} width={44} height={11} />)}
              </div>
              {Array.from({ length: 7 }, (_, r) => (
                <div className="sm-row" key={r}>
                  <Row gap={10}><IconTile size={30} radius={8} /><Col gap={5} style={{ flex: 1 }}><Bar width="80%" height={12} /><Bar width="60%" height={10} /></Col></Row>
                  <Bar width={44} height={14} />
                  <Bar width="82%" height={12} />
                  <Bar width={52} height={12} />
                  <Bar width={48} height={12} />
                  <Bar width={62} height={20} radius={6} />
                  <Bar width={40} height={12} />
                </div>
              ))}
            </div>
          </div>
        </section>
      </div>
    </div>
  );
}

export function PortsRouteSkeleton() {
  return (
    <div className="page ep-screen">
      <PageHead
        icon={<ApiOutlined />} title="端口监听"
        sub={<span className="ep-status"><Bar width={124} height={12} /></span>}
        acts={bars([84, 64, 64, 88])}
        stats={<Bar width={172} height={34} radius={8} />}
        tools={bars([96, 84])}
      />
      <div className="ep-metrics">
        {[0, 1, 2, 3].map((i) => (
          <button key={i} type="button" tabIndex={-1}>
            <IconTile size={18} radius={5} />
            <Bar width={78} height={13} />
            <Bar width={30} height={22} style={{ marginLeft: 'auto' }} />
          </button>
        ))}
      </div>
      <div className="ep-work">
        <section className="ep-list card">
          <div className="ep-filters">
            <Bar width="38%" height={32} radius={8} style={{ minWidth: 185 }} />
            <Bar width={112} height={32} radius={8} />
            <Bar width={102} height={32} radius={8} />
            <Bar width={44} height={24} />
          </div>
          <div className="ep-scroll">
            <table className="ep-table">
              <thead>
                <tr>{[18, 40, 40, 64, 80, 42].map((w, i) => <th key={i}><Bar width={w} height={11} /></th>)}</tr>
              </thead>
              <tbody>
                {Array.from({ length: 9 }, (_, r) => (
                  <tr key={r}>
                    <td><Bar width={16} height={16} radius={4} /></td>
                    <td><Bar width={48} height={13} /></td>
                    <td><Bar width={36} height={12} /></td>
                    <td><Bar width="82%" height={12} /></td>
                    <td><Bar width="72%" height={12} /></td>
                    <td><Bar width={52} height={12} /></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>
        <aside className="ep-side card">
          <div style={{ padding: 16 }} className="rp-col">
            <Bar width={96} height={14} />
            <Box height={64} radius={10} />
            <KvRows count={6} gap={12} />
            <Bar width={120} height={13} style={{ marginTop: 8 }} />
            <FormFields count={2} height={30} />
          </div>
        </aside>
      </div>
    </div>
  );
}

export function AutoRouteSkeleton() {
  return (
    <div className="auto-screen auto-browse">
      <PageHead
        icon={<ThunderboltOutlined />} title="自动化任务" sub="编排流程，按计划执行"
        acts={bars([32, 96, 104])}
      />
      <section className="au-start">
        <div className="au-compose">
          <Row gap={10} style={{ width: '100%' }}>
            <IconTile size={22} radius={6} />
            <Bar width="58%" height={20} style={{ background: 'transparent' }} />
            <div style={{ marginLeft: 'auto' }}><Bar width={96} height={34} radius={8} /></div>
          </Row>
        </div>
        <div className="au-tpl-tray">
          <div className="au-tpl-head">
            <Bar width={64} height={13} />
            <Bar width={260} height={28} radius={8} />
          </div>
          <div className="au-templates">
            {[0, 1, 2, 3].map((i) => (
              <div className="rp-tpl-item" key={i}>
                <IconTile size={28} radius={8} />
                <Col gap={5}><Bar width={78} height={12} /><Bar width={108} height={10} /></Col>
              </div>
            ))}
          </div>
        </div>
      </section>
      <div className="au-filter">
        <Bar width={320} height={32} radius={8} />
        <Bar width="clamp(160px, 25%, 310px)" height={32} radius={8} style={{ marginLeft: 'auto' }} />
        <Bar width={112} height={32} radius={8} />
      </div>
      <div className="auto-grid">
        {Array.from({ length: 6 }, (_, i) => (
          <div className="auto-card" key={i}>
            <div className="auto-card-top">
              <Row gap={8}><Bar width={8} height={8} radius={99} /><Bar width={110 + (i % 3) * 20} height={14} /></Row>
              <Bar width={32} height={18} radius={999} style={{ marginLeft: 'auto' }} />
            </div>
            <div className="auto-card-meta"><Bar width="78%" height={12} /></div>
            <div className="au-next"><Bar width="64%" height={12} /></div>
            <div className="auto-card-flow"><Row gap={6}>{bars([44, 52, 40], 20, 6)}</Row></div>
          </div>
        ))}
      </div>
    </div>
  );
}

export function MonitorRouteSkeleton() {
  return (
    <div className="md-detail">
      <div className="md-top">
        <Bar width={92} height={30} radius={999} />
        <Bar width={48} height={12} />
        <Bar width={64} height={24} radius={999} />
        <Bar width={44} height={22} radius={6} />
        <Bar width={112} height={28} radius={8} />
        <span className="rp-spacer" />
        <Bar width={88} height={12} />
      </div>
      <PageHead
        icon={<GlobalOutlined />} title="站点详情"
        sub={<Bar width={260} height={12} />}
        acts={bars([88, 88, 88, 72, 72, 48])}
        stats={
          <div className="md-hero-metrics">
            {[0, 1, 2, 3].map((i) => (
              <div className="md-metric" key={i}>
                <Bar width={64} height={19} style={{ marginBottom: 6 }} />
                <Bar width={78} height={11} />
              </div>
            ))}
          </div>
        }
      />
      <div className="md-scroll">
        <div className="md-grid">
          <div className="card md-panel md-chart">
            <PanelHeader titleW={110} extraW={180} />
            <div className="md-panel-body">
              <Row gap={8} style={{ marginBottom: 10 }}>{bars([64, 56, 52, 56], 24, 999)}</Row>
              <div className="rp-chart-bars">
                {[42, 58, 46, 70, 62, 50, 76, 64, 54, 68, 48, 60, 72, 44].map((h, i) => (
                  <Bar key={i} width="100%" height={`${h}%`} radius={4} />
                ))}
              </div>
            </div>
          </div>
          <div className="card md-panel">
            <PanelHeader titleW={120} />
            <div className="md-panel-body">
              <Row gap={10} style={{ marginBottom: 14 }}>{bars(['48%', '48%'], 52, 10)}</Row>
              <KvRows count={4} gap={14} />
            </div>
          </div>
          <div className="card md-panel md-span2">
            <PanelHeader titleW={140} />
            <div className="md-panel-body">
              <Box height={26} radius={6} />
              <Bar width={260} height={11} style={{ marginTop: 10 }} />
            </div>
          </div>
          <div className="card md-panel">
            <PanelHeader titleW={96} />
            <div className="md-panel-body"><KvRows count={4} gap={12} /></div>
          </div>
          <div className="card md-panel">
            <PanelHeader titleW={96} />
            <div className="md-panel-body"><TextLines widths={['90%', '74%', '82%']} gap={14} /></div>
          </div>
        </div>
      </div>
    </div>
  );
}

function SshTerminalSkeleton() {
  let dockOpen = true;
  try { dockOpen = localStorage.getItem('vigil_ssh_panel') !== '0'; } catch { dockOpen = true; }
  return (
    <div className={`page-screen ssh-screen${dockOpen ? '' : ' dock-collapsed'}`}>
      <main className="ssh-main">
        <PageHead
          icon={<CodeOutlined />} title="SSH 终端"
          sub={<Bar width={76} height={12} />}
          acts={bars([96, 96, 76])}
        />
        <div className="ssh-topbar">
          <div className="ssh-tab-list">
            <Row gap={6}>{bars([136, 128, 140], 32, 8)}</Row>
          </div>
          <Row gap={6}>{bars([28, 28, 28], 28, 6)}</Row>
        </div>
        <div className="ssh-term-area sh-panes single">
          <Col gap={12} style={{ padding: 18 }}>
            <Bar width="46%" height={12} />
            <Bar width="34%" height={12} />
            <Bar width="52%" height={12} />
          </Col>
        </div>
        <div className="ssh-cmdbar-slot">
          <div className="ssh-cmdbar">
            <Bar width={16} height={16} radius={4} />
            <Bar width="62%" height={16} />
          </div>
        </div>
        <div className="ssh-panel">
          <div className="ssh-dock-head">
            <div className="ssh-dock-tabs"><Row gap={6}>{bars([56, 64, 52, 72], 26, 8)}</Row></div>
            <Bar width={28} height={24} radius={6} />
          </div>
          <div className="ssh-dock-body">
            <Col gap={12} style={{ padding: 16 }}>
              <Bar width="88%" height={12} />
              <Bar width="76%" height={12} />
              <Bar width="92%" height={12} />
            </Col>
          </div>
        </div>
        <div className="ssh-statusbar">
          <Row gap={12} style={{ width: '100%' }}>
            <Bar width={90} height={10} />
            <Bar width={140} height={10} />
            <span className="rp-spacer" />
            <Bar width={120} height={10} />
          </Row>
        </div>
      </main>
    </div>
  );
}

function SshShouldUseTerminalSkeleton() {
  try {
    const saved = JSON.parse(sessionStorage.getItem('vigil_ssh_layout') || 'null');
    return Array.isArray(saved?.panes) && saved.panes.length > 0;
  } catch {
    return false;
  }
}

export function SshRouteSkeleton() {
  if (SshShouldUseTerminalSkeleton()) return <SshTerminalSkeleton />;
  return (
    <div className="page-screen ssh-screen no-dock">
      <main className="ssh-main sh-browsing">
        <PageHead
          icon={<CodeOutlined />} title="SSH 终端"
          sub={<Bar width={76} height={12} />}
          acts={bars([96, 96, 88, 96])}
        />
        <div className="sh-library">
          <div className="sh-browser">
            <nav className="sh-nav">
              {[64, 72, 64].map((w, i) => (
                <div className="rp-nav-line" key={i}>
                  <IconTile size={16} radius={4} />
                  <Bar width={w} height={12} />
                </div>
              ))}
              <div className="sh-nav-title"><Bar width={32} height={11} /></div>
              {[88, 74, 96, 68].map((w, i) => (
                <div className="rp-nav-line" key={i}>
                  <Bar width={w} height={12} />
                </div>
              ))}
            </nav>
            <section className="sh-listing">
              <div className="sh-list-tools">
                <Bar width={370} height={32} radius={8} style={{ flex: 1 }} />
                <Bar width={132} height={32} radius={8} />
                <Bar width={136} height={32} radius={8} />
                <Bar width={92} height={32} radius={8} />
              </div>
              <div className="sh-host-scroll">
                <h3><Bar width={80} height={14} className="rp-h3-bar" /></h3>
                <div className="sh-recents">
                  {[0, 1, 2].map((i) => (
                    <button type="button" tabIndex={-1} key={i}>
                      <span className="sh-glyph rp-skel-fill" />
                      <span><b><Bar width={88} height={13} /></b><small><Bar width={56} height={10} /></small></span>
                    </button>
                  ))}
                </div>
                <h3><Bar width={72} height={14} className="rp-h3-bar" /></h3>
                <div className="sh-table">
                  <div className="sh-host-row sh-labels">
                    {Array.from({ length: 6 }, (_, i) => <span key={i}><Bar width={36} height={11} /></span>)}
                  </div>
                  {Array.from({ length: 8 }, (_, r) => (
                    <div className="sh-host-row" key={r}>
                      <span><Bar width={14} height={14} radius={4} /></span>
                      <div style={{ justifyContent: 'flex-start' }}>
                        <Col gap={5} style={{ width: '78%' }}>
                          <Bar width="72%" height={12} />
                          <Bar width="54%" height={10} />
                        </Col>
                      </div>
                      <span><Bar width="74%" height={12} /></span>
                      <span><Bar width={40} height={12} /></span>
                      <span><Bar width={58} height={12} /></span>
                      <div><Bar width={46} height={26} radius={8} /><Bar width={20} height={26} radius={6} /></div>
                    </div>
                  ))}
                </div>
              </div>
            </section>
          </div>
        </div>
      </main>
    </div>
  );
}
