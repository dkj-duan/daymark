import React, { useMemo } from 'react';
import { Alert, Button, Empty, Space, Tooltip } from 'antd';
import {
  BarChartOutlined, CodeOutlined, DownloadOutlined, EyeOutlined,
  LinkOutlined, ReloadOutlined, StarOutlined, TeamOutlined,
} from '@ant-design/icons';
import dayjs from 'dayjs';
import { langColor } from './langColors.js';
import { RepoOverviewSkeleton, WorkspaceState } from './RepoWorkspaceParts.jsx';
import { useRepoData } from './repoWorkspace.js';

function MiniBars({ points, tone = 'primary' }) {
  const max = useMemo(() => Math.max(1, ...points.map((p) => p.count || 0)), [points]);
  if (!points.length) return <span className="repo-work-muted">近 14 天暂无数据</span>;
  return (
    <div className={`repo-work-mini-bars is-${tone}`} role="img" aria-label="14 天趋势图">
      {points.map((p) => {
        const pct = Math.max(4, Math.round(((p.count || 0) / max) * 100));
        const label = p.timestamp ? p.timestamp.slice(5, 10) : '';
        return (
          <Tooltip key={p.timestamp || label} title={`${label}：${p.count ?? 0}（独立 ${p.uniques ?? 0}）`}>
            <span className="repo-work-mini-bar-col">
              <i style={{ height: `${pct}%` }} />
            </span>
          </Tooltip>
        );
      })}
    </div>
  );
}

function CommitHeatmap({ weeks }) {
  const max = useMemo(() => {
    let m = 0;
    for (const w of weeks) {
      for (const d of w.days || []) {
        if (d > m) m = d;
      }
    }
    return m || 1;
  }, [weeks]);

  return (
    <div className="repo-work-heatmap" role="img" aria-label="52 周提交活跃度">
      {weeks.map((w, wi) => (
        <div className="repo-work-heat-col" key={w.week || wi}>
          {(w.days || []).map((cnt, di) => {
            const level = cnt === 0 ? 0 : Math.min(4, Math.ceil((cnt / max) * 4));
            const dayStr = w.week ? new Date((w.week + di * 86400) * 1000).toISOString().slice(0, 10) : '';
            return (
              <Tooltip key={di} title={`${dayStr}：${cnt} 次提交`}>
                <span className={`repo-work-heat-cell lv-${level}`} />
              </Tooltip>
            );
          })}
        </div>
      ))}
    </div>
  );
}

export default function RepoInsights() {
  const insights = useRepoData('insights');

  return (
    <div className="repo-work-stack">
      <div className="repo-work-view-bar">
        <span className="repo-work-view-label"><BarChartOutlined /> 仓库洞察与流量（近 14 天 / 52 周）</span>
        <Button size="small" type="text" icon={<ReloadOutlined spin={insights.pending} />} onClick={insights.reload}>
          刷新
        </Button>
      </div>

      <WorkspaceState request={insights} skeleton={<RepoOverviewSkeleton />}>{(data) => {
        const errors = data.errors || {};
        const views = data.views || {};
        const clones = data.clones || {};
        const referrers = Array.isArray(data.referrers) ? data.referrers : [];
        const languages = Array.isArray(data.languages) ? data.languages : [];
        const contributors = Array.isArray(data.contributors) ? data.contributors : [];
        const stargazers = Array.isArray(data.stargazers) ? data.stargazers : [];
        const stargazersTotal = Number(data.stargazers_total ?? stargazers.length) || 0;
        const activity = Array.isArray(data.activity) ? data.activity : [];
        const errMsgs = Object.entries(errors);

        return (
          <div className="repo-work-overview">
            {errMsgs.length > 0 && (
              <Alert
                type="info"
                showIcon
                message="部分洞察受权限或统计延迟影响暂不可用"
                description={errMsgs.map(([k, v]) => `${k}: ${v}`).join(' · ')}
              />
            )}

            <div className="repo-work-summary-grid is-2">
              <section className="repo-work-section repo-work-insight-card">
                <div className="repo-work-section-head">
                  <h3><EyeOutlined />浏览量 (Views)</h3>
                  <span className="repo-work-insight-nums">
                    <strong>{views.count ?? '—'}</strong>
                    <span className="repo-work-muted">独立 {views.uniques ?? '—'}</span>
                  </span>
                </div>
                <div className="repo-work-insight-pad">
                  {errors.views ? <span className="repo-work-muted">需要仓库推送权限才能查看流量</span>
                    : <MiniBars points={views.views || []} tone="primary" />}
                </div>
              </section>

              <section className="repo-work-section repo-work-insight-card">
                <div className="repo-work-section-head">
                  <h3><DownloadOutlined />克隆量 (Clones)</h3>
                  <span className="repo-work-insight-nums">
                    <strong>{clones.count ?? '—'}</strong>
                    <span className="repo-work-muted">独立 {clones.uniques ?? '—'}</span>
                  </span>
                </div>
                <div className="repo-work-insight-pad">
                  {errors.clones ? <span className="repo-work-muted">需要仓库推送权限才能查看克隆</span>
                    : <MiniBars points={clones.clones || []} tone="purple" />}
                </div>
              </section>
            </div>

            <section className="repo-work-section">
              <div className="repo-work-section-head">
                <h3><StarOutlined />最新 Stargazers</h3>
                <span className="repo-work-insight-nums">
                  <strong>{stargazersTotal}</strong>
                  <span className="repo-work-muted">
                    {stargazersTotal > stargazers.length ? `展示最新 ${stargazers.length} 位 · 含精确 Star 时间` : '含精确 Star 时间'}
                  </span>
                </span>
              </div>
              <div className="repo-work-insight-pad">
                {stargazers.length ? (
                  <div className="repo-work-star-grid">
                    {stargazers.map((g) => (
                      <a
                        key={`${g.login}:${g.starred_at}`}
                        href={g.html_url}
                        target="_blank"
                        rel="noreferrer"
                        className="repo-work-star-card"
                      >
                        {g.avatar_url && <img src={g.avatar_url} alt="" referrerPolicy="no-referrer" />}
                        <span className="repo-work-star-meta">
                          <strong>{g.login}</strong>
                          <small>{g.starred_at ? dayjs(g.starred_at).format('YYYY-MM-DD HH:mm') : '时间未知'}</small>
                        </span>
                      </a>
                    ))}
                  </div>
                ) : (
                  <span className="repo-work-muted">
                    {errors.stargazers ? errors.stargazers : '暂无 Star 记录，快去分享你的仓库吧'}
                  </span>
                )}
              </div>
            </section>

            <section className="repo-work-section">
              <div className="repo-work-section-head">
                <h3><BarChartOutlined />52 周提交活跃度</h3>
                {data.activity_computing && <span className="repo-work-muted">GitHub 正在计算统计，稍后刷新即可</span>}
              </div>
              <div className="repo-work-insight-pad">
                {activity.length > 0 ? <CommitHeatmap weeks={activity} /> : (
                  <Empty image={Empty.PRESENTED_IMAGE_SIMPLE}
                    description={data.activity_computing ? '统计计算中，请稍后点刷新' : '暂无提交活跃数据'} />
                )}
              </div>
            </section>

            <div className="repo-work-summary-grid is-2">
              <section className="repo-work-section">
                <div className="repo-work-section-head"><h3><CodeOutlined />语言占比</h3></div>
                <div className="repo-work-insight-pad">
                  {languages.length ? (
                    <>
                      <div className="repo-work-lang-bar">
                        {languages.map((l) => (
                          <Tooltip key={l.name} title={`${l.name} ${l.pct}%`}>
                            <span style={{ width: `${Math.max(1.5, l.pct)}%`, background: langColor(l.name) }} />
                          </Tooltip>
                        ))}
                      </div>
                      <div className="repo-work-lang-legend">
                        {languages.slice(0, 8).map((l) => (
                          <span key={l.name} className="repo-work-lang-item">
                            <i style={{ background: langColor(l.name) }} />
                            <span>{l.name}</span>
                            <em>{l.pct}%</em>
                          </span>
                        ))}
                      </div>
                    </>
                  ) : <span className="repo-work-muted">暂无语言统计</span>}
                </div>
              </section>

              <section className="repo-work-section">
                <div className="repo-work-section-head"><h3><LinkOutlined />热门来源 (Referrers)</h3></div>
                <div className="repo-work-insight-pad">
                  {referrers.length ? (
                    <div className="repo-work-ref-list">
                      {referrers.slice(0, 8).map((r) => (
                        <div className="repo-work-row" key={r.referrer}>
                          <span>{r.referrer}</span>
                          <span className="repo-work-muted">{r.count} 次 · 独立 {r.uniques}</span>
                        </div>
                      ))}
                    </div>
                  ) : <span className="repo-work-muted">{errors.referrers ? '需要仓库推送权限' : '暂无来源统计'}</span>}
                </div>
              </section>
            </div>

            <section className="repo-work-section">
              <div className="repo-work-section-head"><h3><TeamOutlined />主要贡献者</h3></div>
              <div className="repo-work-insight-pad">
                {contributors.length ? (
                  <Space size={[10, 10]} wrap>
                    {contributors.map((c) => (
                      <a key={c.login} href={c.html_url} target="_blank" rel="noreferrer" className="repo-work-contrib">
                        {c.avatar_url && <img src={c.avatar_url} alt="" referrerPolicy="no-referrer" />}
                        <strong>{c.login}</strong>
                        <span>{c.contributions} 次</span>
                      </a>
                    ))}
                  </Space>
                ) : <span className="repo-work-muted">暂无贡献者数据</span>}
              </div>
            </section>
          </div>
        );
      }}</WorkspaceState>
    </div>
  );
}
