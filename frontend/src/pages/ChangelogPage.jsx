import React, { useMemo } from 'react';
import {
  HistoryOutlined, RocketOutlined, ThunderboltOutlined, ToolOutlined,
} from '@ant-design/icons';
import PageHead from '../components/PageHead.jsx';
import { BackToTop } from '../lib/ui.jsx';
import { CHANGELOG_START, RECENT_CHANGES, RELEASES } from '../features/changelog/releases.js';
import '../styles/changelog.css';

const KIND_META = {
  new: { label: '新增', icon: <RocketOutlined /> },
  improve: { label: '优化', icon: <ThunderboltOutlined /> },
  fix: { label: '修复', icon: <ToolOutlined /> },
};
const KIND_ORDER = ['new', 'improve', 'fix'];

const dayLabel = (iso) => iso.slice(5).replace('-', '/');
const timeline = RECENT_CHANGES ? [RECENT_CHANGES, ...RELEASES] : RELEASES;

export default function ChangelogPage({ version }) {
  const latest = timeline[0];
  const months = useMemo(() => {
    const out = [];
    for (const r of timeline) {
      const key = r.date.slice(0, 7);
      if (out.length && out[out.length - 1].key === key) out[out.length - 1].items.push(r);
      else out.push({ key, items: [r] });
    }
    return out;
  }, []);
  const totalItems = useMemo(() => timeline.reduce(
    (n, r) => n + r.sections.reduce((m, sec) => m + sec.items.length, 0), 0), []);
  /* 顶部分类数字对应首条记录。未发布的改动计入更新总数，不计入版本数。 */
  const latestCounts = useMemo(() => {
    const counts = { new: 0, improve: 0, fix: 0 };
    for (const sec of latest.sections) counts[sec.kind] += sec.items.length;
    return counts;
  }, [latest]);
  const spanDays = Math.max(1, Math.round(
    (new Date(`${latest.date}T00:00:00`) - new Date(`${CHANGELOG_START}T00:00:00`)) / 86400000));

  return (
    <div className="clg-page">
      <PageHead
        icon={<HistoryOutlined />}
        title="更新日志"
        sub={`从 ${CHANGELOG_START} 走到今天 · ${RELEASES.length} 个版本`}
      />

      <section className="clg-hero">
        <div className="clg-hero-main">
          <div className="clg-hero-kicker">{latest.version ? 'LATEST RELEASE' : 'WHAT’S NEW'}</div>
          <div className="clg-hero-line">
            <span className="clg-hero-ver">{latest.version ? `v${latest.version}` : '近期更新'}</span>
            <span className="clg-hero-date">{latest.date}</span>
            {latest.version && version === latest.version ? <span className="clg-badge now">当前版本</span> : null}
          </div>
          <h2 className="clg-hero-title">{latest.title}</h2>
          <div className="clg-hero-counts">
            {KIND_ORDER.filter((k) => latestCounts[k] > 0).map((k) => (
              <span key={k} className={`clg-sec-tag ${k}`}>
                {KIND_META[k].icon}{KIND_META[k].label} {latestCounts[k]}
              </span>
            ))}
          </div>
        </div>
        <div className="clg-hero-side">
          <div className="clg-stat"><b>{RELEASES.length}</b><span>个版本</span></div>
          <div className="clg-stat"><b>{spanDays}</b><span>天迭代</span></div>
          <div className="clg-stat"><b>{totalItems}</b><span>条更新</span></div>
        </div>
      </section>

      {months.map(({ key, items }) => {
        const [y, m] = key.split('-');
        const releases = items.filter(r => r.version).length;
        return (
          <section className="clg-month" key={key}>
            <div className="clg-month-head">
              <span className="clg-month-num" aria-hidden="true">{m}</span>
              <span className="clg-month-title">{y} 年 {Number(m)} 月</span>
              {releases > 0 && <span className="clg-month-count">{releases} 个版本</span>}
              <i />
            </div>
            <div className="clg-list">
              {items.map((r) => (
                <article
                  key={r.version || r.date}
                  className={`clg-rel${r.milestone ? ' is-milestone' : ''}${!r.version || r.version === version ? ' is-current' : ''}`}
                >
                  <div className="clg-rail">
                    <time className="clg-rel-date" dateTime={r.date}>{dayLabel(r.date)}</time>
                    <span className="clg-rel-dot" aria-hidden="true" />
                  </div>
                  <div className="clg-rel-body">
                    <header className="clg-rel-head">
                      <span className="clg-rel-ver">{r.version ? `v${r.version}` : '未发布'}</span>
                      <h3 className="clg-rel-title">{r.title}</h3>
                      {r.version && r.version === version ? <span className="clg-badge now">当前版本</span> : null}
                      {r.milestone ? <span className="clg-badge mile">里程碑</span> : null}
                    </header>
                    {r.sections.map((sec) => (
                      <div className="clg-sec" key={sec.kind}>
                        <span className={`clg-sec-tag ${sec.kind}`}>
                          {KIND_META[sec.kind].icon}{KIND_META[sec.kind].label}
                        </span>
                        <ul className="clg-items">
                          {sec.items.map((text) => <li key={text}>{text}</li>)}
                        </ul>
                      </div>
                    ))}
                  </div>
                </article>
              ))}
            </div>
          </section>
        );
      })}

      <div className="clg-foot">更新日志按版本人工维护 · 更早的原型阶段已并入 1.0.0</div>
      <BackToTop fixed threshold={400} />
    </div>
  );
}
