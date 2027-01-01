import React from 'react';
import {
  AimOutlined, CalendarOutlined, HistoryOutlined, HourglassOutlined,
  InfoCircleOutlined, ToolOutlined,
} from '@ant-design/icons';
import PageHead from '../PageHead.jsx';
import {
  Bar, bars, Box, Col, IconTile, Row, TextLines,
} from './primitives.jsx';

export function CountdownRouteSkeleton() {
  const card = (i) => (
    <div className="cd-card" key={i}>
      <div className="cd-cover rp-cover-block"><Box width={56} height={56} radius={16} /></div>
      <div className="cd-info">
        <div className="cd-title"><Bar width="58%" height={13} /></div>
        <div className="cd-num"><b><Bar width={72} height={26} /></b> <span><Bar width={32} height={12} /></span></div>
        <div className="cd-meta"><Bar width="78%" height={11} /></div>
        <div className="cd-prog"><Bar width="82%" height={4} radius={999} /><span className="cd-prog-pct"><Bar width={26} height={10} /></span></div>
      </div>
    </div>
  );
  return (
    <div className="page cd-screen">
      <PageHead
        icon={<CalendarOutlined />} title="倒数日"
        sub="纪念日与倒数日 —— 重要的事，一眼看到还剩几天"
        acts={<Bar width={88} height={32} radius={8} />}
        stats={<span><Bar width={96} height={13} /></span>}
      />
      <div className="cd-scroll">
        {[0, 1].map((g) => (
          <section className="cd-group" key={g}>
            <div className="cd-group-head"><Bar width={72} height={13} /><Bar width={32} height={18} radius={999} /></div>
            <div className="cd-grid">{[0, 1, 2, 3].map((i) => card(g * 4 + i))}</div>
          </section>
        ))}
      </div>
    </div>
  );
}

export function LifeRouteSkeleton() {
  const rhythm = (i) => (
    <section className="lf-card" key={i}>
      <div className="lf-card-head"><Bar width={64} height={12} /><Bar width={40} height={11} /></div>
      <div className="lf-bar"><Bar width={`${42 + i * 12}%`} height={12} /></div>
      <Row gap={6} style={{ marginTop: 8 }}><Bar width={110} height={11} /></Row>
    </section>
  );
  return (
    <div className="page life-screen">
      <PageHead
        icon={<HourglassOutlined />} title="人生进度" sub="看看走到了哪儿"
        acts={bars([96, 64, 64])}
      />
      <div className="lf-stage">
        <div className="lf-quote"><Bar width={280} height={14} /></div>
        <section className="lf-hero">
          <div className="lf-hero-top">
            <Bar width={130} height={36} />
            <Box width={168} height={56} radius={14} />
            <Row gap={14} style={{ justifyContent: 'flex-end' }}>{bars([64, 64], 16, 6)}</Row>
          </div>
          <div className="lf-axis-wrap"><Box className="rp-dots" height="100%" style={{ minHeight: 44 }} radius={8} /></div>
          <div className="lf-hero-foot"><Bar width={240} height={11} style={{ marginTop: 6 }} /></div>
        </section>
        <div className="lf-rhythm">{[0, 1, 2, 3].map(rhythm)}</div>
        <section className="lf-stats">
          {[0, 1, 2, 3, 4, 5].map((i) => (
            <div className="lf-stat" key={i}>
              <Col gap={5} style={{ alignItems: 'center' }}><Bar width={48} height={18} /><Bar width={58} height={11} /></Col>
            </div>
          ))}
        </section>
        <div className="lf-cards">
          {[0, 1].map((i) => (
            <section className="lf-card" key={i}>
              <div className="lf-card-head"><Bar width={88} height={12} /><Bar width={56} height={11} /></div>
              <div className="lf-bar"><Bar width="64%" height={12} /></div>
            </section>
          ))}
        </div>
      </div>
    </div>
  );
}

export function DecisionRouteSkeleton() {
  let tool = 'coin';
  try {
    const saved = localStorage.getItem('vigil_decision_tab');
    if (saved === 'dice' || saved === 'wheel') tool = saved;
  } catch { /* ignore */ }
  return (
    <div className="page decision-screen">
      <PageHead
        icon={<AimOutlined />} title="决策器"
        acts={<Bar width={72} height={28} radius={8} />}
      />
      <div className="dc-layout">
        <section className="dc-stage">
          <Bar width={264} height={36} radius={999} />
          <div className="rp-dc-center"><Box width={208} height={208} radius={999} /></div>
          <Bar width={190} height={14} style={{ marginBottom: 10 }} />
          <Bar width={206} height={48} radius={14} />
        </section>
        <aside className="dc-settings">
          <section>
            <div className="dc-section-title"><Bar width={96} height={15} /></div>
            {tool === 'wheel' ? (
              <Box height={152} radius={8} />
            ) : (
              <Col gap={12}>
                <Bar width="100%" height={37} radius={8} />
                <Bar width="100%" height={37} radius={8} />
                <Bar width={140} height={11} />
              </Col>
            )}
            <Row gap={8} style={{ marginTop: 14, flexWrap: 'wrap' }}>{bars([88, 88, 88, 88], 35, 8)}</Row>
          </section>
          <section className="dc-history">
            <div className="dc-section-title"><Row gap={8}><Bar width={88} height={15} /><Bar width={28} height={18} radius={999} /></Row></div>
            <Box height={6} radius={999} style={{ marginTop: 12 }} />
            <Row gap={6} style={{ marginTop: 20, flexWrap: 'wrap' }}>{bars([52, 64, 48, 58, 44], 24, 999)}</Row>
          </section>
        </aside>
      </div>
    </div>
  );
}

export function ToolboxRouteSkeleton() {
  let compact = false;
  try { compact = localStorage.getItem('daymark_tb_view_v1') === 'compact'; } catch { compact = false; }
  const nav = (w, i) => <div className="rp-rail-item" key={i}><Bar width={w} height={12} /></div>;
  const card = (i) => (
    <div className={`tb-card${compact ? ' is-compact' : ''}`} key={i}>
      <div className="tb-card-top">
        <span className="tb-icon rp-skel-fill" />
        <div className="tb-head-main">
          <div className="tb-title-row"><span className="tb-title"><Bar width={96} height={13} /></span></div>
          {!compact && (
            <div className="tb-desc">
              <Col gap={10}><Bar width="94%" height={11} /><Bar width="68%" height={11} /></Col>
            </div>
          )}
        </div>
      </div>
      {!compact && <div className="tb-card-foot"><Bar width={64} height={12} /><Bar width={44} height={12} /></div>}
    </div>
  );
  const group = (g) => (
    <section className="tb-group" key={g}>
      <div className="tb-group-head"><span className="tb-group-title"><Bar width={88} height={13} /></span><span className="tb-group-count"><Bar width={22} height={11} /></span></div>
      <div className={`tb-grid${compact ? ' is-compact' : ''}`}>{[0, 1, 2, 3, 4, 5].map(card)}</div>
    </section>
  );
  return (
    <div className="page-toolbox">
      <PageHead
        icon={<ToolOutlined />} title="工具箱" sub="本机离线工具 · 按 / 快速搜索"
        acts={<div className="tb-head-tools"><Bar width={236} height={32} radius={8} /><Bar width={118} height={32} radius={8} /></div>}
      />
      <div className="tb-body-wrap">
        <aside className="tb-rail">
          <div className="tb-rail-sec">{[80, 80, 80].map((w, i) => nav(w, i))}</div>
          <div className="tb-rail-div" />
          <div className="tb-rail-sec">
            <div className="rp-rail-cap" style={{ marginBottom: 4 }}><Bar width={56} height={11} /></div>
            {[64, 64, 64, 88, 64].map((w, i) => nav(w, i))}
          </div>
          <div className="tb-rail-foot"><Bar width={132} height={11} /></div>
        </aside>
        <div className="tb-stage">
          <div className="tb-scroll">
            {!compact && <section className="tb-group tb-featured-sec">
              <div className="tb-group-head"><span className="tb-group-title"><Bar width={72} height={13} /></span></div>
              <div className="tb-featured-grid">
                {[0, 1, 2, 3].map((i) => (
                  <div className="tb-card is-featured" key={i}>
                    <span className="tb-icon rp-skel-fill" />
                    <div className="tb-head-main">
                      <div className="tb-title-row"><span className="tb-title"><Bar width={96} height={13} /></span></div>
                      <div className="tb-feat-sub"><Bar width={130} height={11} /></div>
                    </div>
                  </div>
                ))}
              </div>
            </section>}
            {group(0)}
            {group(1)}
          </div>
        </div>
      </div>
    </div>
  );
}

export function ChangelogRouteSkeleton() {
  return (
    <div className="clg-page">
      <PageHead icon={<HistoryOutlined />} title="更新日志" sub={<Bar width={220} height={12} />} />
      <div className="clg-bar">
        <div className="clg-seg"><Row gap={2}>{bars([44, 44, 44, 44], 26, 8)}</Row></div>
        <div className="clg-bar-right"><Bar width={210} height={32} radius={8} /><Bar width={96} height={32} radius={8} /></div>
      </div>
      <article className="clg-featured">
        <header className="clg-featured-head">
          <Row gap={8}>{bars([84, 64, 96], 24, 999)}</Row>
          <Bar width={260} height={20} />
          <Row gap={6}>{bars([76, 72, 80], 22, 999)}</Row>
        </header>
        <div className="clg-featured-body">
          <div className="clg-sections">
            {[0, 1, 2].map((s) => (
              <div className="clg-sec" key={s}>
                <div className="clg-sec-head"><Bar width={52} height={22} radius={999} /></div>
                <Col gap={10}>
                  <Bar width="92%" height={13} />
                  <Bar width="86%" height={13} />
                  <Bar width="68%" height={13} />
                </Col>
              </div>
            ))}
          </div>
        </div>
      </article>
      <section className="clg-month">
        <div className="clg-month-head"><Bar width={110} height={14} /></div>
        <div className="clg-rows">
          {[0, 1].map((r) => (
            <div className="clg-row" key={r}>
              <Col gap={6}><Bar width={64} height={13} /><Bar width={80} height={11} /></Col>
              <div className="clg-card">
                <div className="clg-card-head"><Bar width={200} height={14} /></div>
                {r === 0 && <div className="clg-card-body"><TextLines widths={['94%', '82%']} height={12} /></div>}
              </div>
            </div>
          ))}
        </div>
      </section>
    </div>
  );
}

export function SettingsRouteSkeleton() {
  const groups = [3, 4, 3, 4, 3];
  const tile = (i, j) => (
    <article className="settings-tile" key={`${i}-${j}`}>
      <div className="settings-tile-head">
        <Bar width={88 + (j % 2) * 20} height={13} />
        <Bar width={210} height={11} style={{ marginTop: 5 }} />
      </div>
      <div className="settings-tile-control"><Bar width="100%" height={34} radius={8} /></div>
    </article>
  );
  return (
    <div className="settings-page settings-v2">
      <div className="settings-layout">
        <aside className="settings-nav">
          <div className="settings-nav-brand"><div className="rp-nav-title">设置</div></div>
          <div className="settings-nav-search"><Bar width="100%" height={32} radius={8} /></div>
          <div className="settings-identity-card active">
            <IconTile size={32} radius={999} />
            <Col gap={5} style={{ flex: 1 }}><Bar width={72} height={12} /><Bar width={96} height={10} /></Col>
          </div>
          <div className="settings-nav-scroll">
            {groups.map((count, g) => (
              <div className="settings-nav-group" key={g}>
                <div className="sng-label"><Bar width={40} height={11} /></div>
                {Array.from({ length: count }, (_, i) => (
                  <div className="settings-nav-item" key={i}>
                    <Bar width={18} height={18} radius={5} />
                    <Bar width={`${56 + (i % 3) * 8}%`} height={12} />
                  </div>
                ))}
              </div>
            ))}
          </div>
        </aside>
        <div className="settings-stage">
          <header className="settings-stage-head">
            <div className="ssh-crumbs"><Row gap={8}><Bar width={44} height={13} /><Bar width={88} height={20} /></Row></div>
            <Bar width={180} height={12} style={{ marginTop: 6 }} />
          </header>
          <div className="settings-main">
            <div className="settings-content-col">
              {[0, 1, 2].map((s) => (
                <section className="settings-section" key={s}>
                  <div className="settings-section-head">
                    <Bar width={96} height={13} />
                    <Bar width={260} height={11} style={{ marginTop: 5 }} />
                  </div>
                  <div className="settings-section-grid">
                    {[0, 1, 2].map((j) => tile(s, j))}
                  </div>
                </section>
              ))}
            </div>
          </div>
          <footer className="settings-foot">
            <Bar width={220} height={12} />
            <Bar width={104} height={32} radius={8} />
          </footer>
        </div>
      </div>
    </div>
  );
}

export function AboutRouteSkeleton() {
  return (
    <div className="about-page">
      <PageHead icon={<InfoCircleOutlined />} title="关于" sub="留下每天的轨迹 · 本地优先的效率工具箱" />
      <div className="card about-hero-card">
        <div className="about-hero-top">
          <Row gap={8}>{bars([96, 64, 72, 56], 24, 999)}</Row>
          <Row gap={8}>{bars([84, 72, 68], 28, 8)}</Row>
        </div>
        <div className="about-pillars">
          {[0, 1, 2].map((i) => (
            <div className="about-pillar" key={i}>
              <IconTile size={32} radius={9} />
              <Col gap={6} style={{ flex: 1 }}><Bar width={88} height={13} /><Bar width="88%" height={11} /></Col>
            </div>
          ))}
        </div>
      </div>
      <section className="about-feat-wrap">
        <div className="about-feat-bar">
          <Bar width={140} height={15} />
          <Bar width={220} height={30} radius={999} />
        </div>
        <div className="about-feat-groups">
          {[0, 1].map((g) => (
            <div className="about-feat-section" key={g}>
              <div className="about-feat-group-head"><Bar width={112} height={14} /></div>
              <div className="card about-feat-card">
                <div className="about-feat-grid">
                  {[0, 1, 2, 3].map((i) => (
                    <div className="about-feat-item" key={i}>
                      <Col gap={7}><Bar width={110} height={13} /><Bar width="90%" height={11} /></Col>
                    </div>
                  ))}
                </div>
              </div>
            </div>
          ))}
        </div>
      </section>
    </div>
  );
}
