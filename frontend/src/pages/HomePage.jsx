import React, { useCallback, useEffect, useState } from 'react';
import { App as AntApp, Button, Tooltip } from 'antd';
import {
  CalendarOutlined, CheckSquareOutlined, FileTextOutlined,
  GlobalOutlined, LinkOutlined, PaperClipOutlined, RightOutlined, SendOutlined,
  SnippetsOutlined, TeamOutlined,
} from '@ant-design/icons';
import dayjs from 'dayjs';
import { api } from '../api.js';
import { fmtAgo, fmtLatency, STATE_TEXT } from '../util.js';
import ReportPreviewModal from '../ReportPreviewModal.jsx';

const STATE_COLOR = { up: 'var(--green)', degraded: 'var(--orange)', down: 'var(--red)', paused: 'var(--text3)', pending: 'var(--primary)' };
const SITE_HUES = [230, 20, 160, 260, 190, 320, 45, 110];

function greeting() {
  const h = new Date().getHours();
  if (h < 6) return { text: '夜深了', icon: '🌙' };
  if (h < 12) return { text: '早上好', icon: '☀️' };
  if (h < 14) return { text: '中午好', icon: '🌤️' };
  if (h < 18) return { text: '下午好', icon: '🌤️' };
  return { text: '晚上好', icon: '🌙' };
}

/* 首页 · 按设计稿：Hero + 日报随手记/周边自动生成 + Git 记录/网站监听 + 右栏 */
export default function HomePage({ profile, go }) {
  const { message } = AntApp.useApp();
  const [home, setHome] = useState(null);
  const [monitors, setMonitors] = useState([]);
  const [gitCommits, setGitCommits] = useState([]);
  const [quick, setQuick] = useState('');
  const [preview, setPreview] = useState(null);

  const load = useCallback(async () => {
    try {
      const [h, ov, git] = await Promise.all([
        api('GET', '/api/home'),
        api('GET', '/api/overview'),
        api('GET', '/api/report/entries?source=git&order=desc&page_size=3'),
      ]);
      setHome(h);
      setMonitors(ov.monitors);
      setGitCommits(git.entries);
    } catch { /* 静默重试 */ }
  }, []);

  useEffect(() => {
    load();
    const t = setInterval(() => { if (!document.hidden) load(); }, 8000);
    return () => clearInterval(t);
  }, [load]);

  const saveQuick = async () => {
    const content = quick.trim();
    if (!content) return;
    try {
      await api('POST', '/api/report/entries', { content, day: dayjs().format('YYYY-MM-DD') });
      setQuick('');
      message.success('已记录');
      load();
    } catch (e) { message.error(e.message); }
  };

  if (!home) {
    return <div style={{ padding: 120, textAlign: 'center', color: '#8fa0b8' }}>加载中…</div>;
  }

  const g = greeting();
  const name = profile?.name || '';
  const todayCount = home.today.manual + home.today.git;
  const goal = Math.max(todayCount, 3);
  const m = home.monitors;
  const delta = (today, yest, unit) => {
    const d = today - yest;
    if (d > 0) return <span className="delta-up">较昨日 +{d}</span>;
    if (d < 0) return <span className="delta-down">较昨日 {d}</span>;
    return <span className="delta-flat">较昨日持平</span>;
  };

  return (
    <div className="home-screen">
      {/* Hero */}
      <div className="hero">
        <span className="sun">{g.icon}</span>
        <div>
          <h1>{g.text}{name ? `，${name}` : ''}</h1>
          <div className="quote">「记录工作、总结成长，让每一天都有价值。」</div>
        </div>
        <svg className="mountains" viewBox="0 0 340 92" preserveAspectRatio="none">
          <path d="M0 92 L60 38 L110 74 L170 20 L235 70 L290 42 L340 92 Z" fill="#d8e8fd" />
          <path d="M120 92 L200 34 L260 78 L310 50 L340 92 Z" fill="#c7ddf9" />
        </svg>
        <div className="hero-progress">
          <div className="hp-head">
            <b>今日已记录</b>
            <CalendarOutlined style={{ color: 'var(--primary)' }} />
          </div>
          <div className="hp-num">{todayCount} <span>/ {goal}</span></div>
          <div className="hp-bar"><i style={{ width: `${Math.min(100, (todayCount / goal) * 100)}%` }} /></div>
        </div>
      </div>

      <div className="home-body">
        <div className="home-left">
          {/* 第一行：日报随手记 + 周边自动生成 */}
          <div className="home-col2">
            <div className="card">
              <div className="card-head">
                <span className="card-title"><span className="ico ico-blue"><SendOutlined /></span>日报随手记</span>
              </div>
              <div className="quick-hint">今天做了什么？记录下来吧...</div>
              <div className="quick-area">
                <textarea
                  value={quick}
                  onChange={(e) => setQuick(e.target.value)}
                  placeholder="请输入今日工作内容、心得体会、遇到的问题等..."
                  maxLength={2000}
                />
                <div className="quick-foot">
                  <span className="tools">
                    <Tooltip title="更多格式即将上线"><PaperClipOutlined /></Tooltip>
                    <Tooltip title="更多格式即将上线"><LinkOutlined /></Tooltip>
                    <Tooltip title="更多格式即将上线"><TeamOutlined /></Tooltip>
                  </span>
                  <span className="count">{quick.length}/2000</span>
                  <Button type="primary" size="small" style={{ padding: '0 22px' }}
                    disabled={!quick.trim()} onClick={saveQuick}>保存</Button>
                </div>
              </div>
            </div>

            <div className="card">
              <div className="card-head">
                <span className="card-title"><span className="ico ico-purple">✦</span>周边自动生成</span>
                <span className="card-link" onClick={() => go('#/generate')}>一键生成</span>
              </div>
              <div className="gen-list">
                <div className="gen-item" onClick={async () => {
                  try {
                    await api('POST', '/api/report/generate', { kind: 'daily', period: dayjs().format('YYYY-MM-DD') });
                    message.success('今日工作总结已生成');
                    setPreview({ kind: 'daily', period: dayjs().format('YYYY-MM-DD') });
                  } catch (e) { message.error(e.message); }
                }}>
                  <span className="gi-ico ico-blue"><SnippetsOutlined /></span>
                  <div>
                    <div className="gi-title">工作总结</div>
                    <div className="gi-sub">基于今日记录，自动生成工作总结</div>
                  </div>
                  <RightOutlined className="gi-arrow" style={{ fontSize: 11 }} />
                </div>
                <div className="gen-item" onClick={() => message.info('待办事项功能即将上线，敬请期待')}>
                  <span className="gi-ico ico-green"><CheckSquareOutlined /></span>
                  <div>
                    <div className="gi-title">待办事项</div>
                    <div className="gi-sub">提取关键任务，生成待办清单</div>
                  </div>
                  <RightOutlined className="gi-arrow" style={{ fontSize: 11 }} />
                </div>
                <div className="gen-item" onClick={() => setPreview({
                  kind: 'weekly',
                  period: dayjs().startOf('week').add(1, 'day').format('YYYY-MM-DD'),
                })}>
                  <span className="gi-ico ico-purple"><FileTextOutlined /></span>
                  <div>
                    <div className="gi-title">周报预览</div>
                    <div className="gi-sub">根据本周记录，生成周报草稿</div>
                  </div>
                  <RightOutlined className="gi-arrow" style={{ fontSize: 11 }} />
                </div>
              </div>
            </div>
          </div>

          {/* 第二行：Git 项目记录 + 网站监听 */}
          <div className="home-row2">
            <div className="card">
              <div className="card-head">
                <span className="card-title"><span className="ico ico-orange"><GlobalOutlined /></span>Git 项目记录</span>
                <span className="card-link" onClick={() => go('#/git')}>查看全部</span>
              </div>
              <div className="commit-list">
                {gitCommits.length === 0 && (
                  <div style={{ padding: '22px 8px', color: 'var(--text3)', fontSize: 12.5 }}>
                    还没有收集到提交。到「Git 项目记录」添加本地仓库后自动收集。
                  </div>
                )}
                {gitCommits.map((c) => (
                  <div key={c.id} className="commit-item">
                    <span className="repo-avatar">
                      <GlobalOutlined />
                    </span>
                    <div style={{ minWidth: 0 }}>
                      <div className="c-repo">{c.project_name || '已删除项目'}</div>
                      <div className="c-msg">{c.content}<span className="hash">{(c.ref || '').slice(0, 7)}</span></div>
                      <div className="c-meta">
                        <span><i className="avatar-mini" />我</span>
                        <span>{c.detail?.split(' · ')[0] || ''} · {fmtAgo(c.created_at)}</span>
                      </div>
                    </div>
                    <div className="c-right">
                      <div className="c-hash">{(c.ref || '').slice(0, 7)}</div>
                    </div>
                  </div>
                ))}
              </div>
            </div>

            <div className="card">
              <div className="card-head">
                <span className="card-title"><span className="ico ico-cyan"><GlobalOutlined /></span>网站监听</span>
                <span className="card-link" onClick={() => go('#/sites')}>管理</span>
              </div>
              <div className="site-chips">
                <div className="site-chip">
                  <div className="sc-head"><span className="dot up" style={{ width: 7, height: 7 }} />正常</div>
                  <b>{m.up}</b>
                </div>
                <div className="site-chip">
                  <div className="sc-head"><span className="dot down" style={{ width: 7, height: 7 }} />异常</div>
                  <b>{m.down}</b>
                </div>
                <div className="site-chip">
                  <div className="sc-head"><span className="dot paused" style={{ width: 7, height: 7 }} />离线</div>
                  <b>{m.paused}</b>
                </div>
              </div>
              <div className="site-list">
                {monitors.length === 0 && (
                  <div style={{ padding: '18px 8px', color: 'var(--text3)', fontSize: 12.5 }}>
                    还没有监听的网站。到「网站监听」添加一个吧。
                  </div>
                )}
                {monitors.slice(0, 3).map((s, i) => {
                  const hue = SITE_HUES[i % SITE_HUES.length];
                  return (
                    <div key={s.id} className="site-row" onClick={() => go(`#/m/${s.id}`)}>
                      <span className="s-logo" style={{ background: `hsl(${hue} 70% 52%)` }}>
                        {(s.name || '?')[0].toUpperCase()}
                      </span>
                      <div style={{ minWidth: 0 }}>
                        <div className="s-name">{s.name}</div>
                        <div className="s-url">{s.target}</div>
                      </div>
                      <span className={`s-state st-${s.state}`}>
                        <span className={`dot ${s.state}`} style={{ width: 7, height: 7 }} />
                        {STATE_TEXT[s.state] || s.state}
                      </span>
                      <span className="s-lat">{s.state === 'down' ? '-' : fmtLatency(s.latency)}</span>
                    </div>
                  );
                })}
              </div>
            </div>
          </div>
        </div>

        {/* 右栏 */}
        <div className="home-right">
          <div className="card">
            <div className="card-head"><span className="card-title">今日概览</span></div>
            <div style={{ padding: '6px 0 8px' }}>
              <div className="ov-item">
                <span className="oi-ico ico-blue"><FileTextOutlined /></span>
                <div>
                  <div className="oi-label">日报记录</div>
                  <div className="oi-num">{home.today.manual}<small>篇</small></div>
                </div>
                <span className="oi-delta">{delta(home.today.manual, home.yesterday.manual)}</span>
              </div>
              <div className="ov-item">
                <span className="oi-ico ico-orange"><GlobalOutlined /></span>
                <div>
                  <div className="oi-label">Git 提交</div>
                  <div className="oi-num">{home.today.git}<small>次</small></div>
                </div>
                <span className="oi-delta">{delta(home.today.git, home.yesterday.git)}</span>
              </div>
              <div className="ov-item">
                <span className="oi-ico ico-cyan"><GlobalOutlined /></span>
                <div>
                  <div className="oi-label">网站监听</div>
                  <div className="oi-num">
                    <span style={{ color: 'var(--green)' }}>{m.up}</span>
                    <small> 正常 </small>
                    <span style={{ color: m.down ? 'var(--red)' : 'var(--text3)' }}>{m.down}</span>
                    <small> 异常</small>
                  </div>
                </div>
                <span className="oi-delta delta-flat">{m.total} 个站点</span>
              </div>
            </div>
          </div>

          <div className="card recent-card">
            <div className="card-head">
              <span className="card-title">最近记录</span>
              <span className="card-link" onClick={() => go('#/daily')}>查看更多 ›</span>
            </div>
            <div className="recent-list">
              {home.recent.length === 0 && (
                <div style={{ padding: '18px 8px', color: 'var(--text3)', fontSize: 12.5 }}>还没有任何记录</div>
              )}
              {home.recent.slice(0, 5).map((r, i) => {
                const icon = r.type === 'git' ? <GlobalOutlined style={{ color: 'var(--orange)' }} />
                  : r.type === 'incident' ? <GlobalOutlined style={{ color: 'var(--red)' }} />
                    : <FileTextOutlined style={{ color: 'var(--blue, var(--primary))' }} />;
                const cls = r.type === 'git' ? 'ico-orange' : r.type === 'incident' ? 'ico-red' : 'ico-blue';
                return (
                  <div key={i} className="recent-item" onClick={() => go(r.type === 'incident' ? '#/sites' : r.type === 'git' ? '#/git' : '#/daily')}>
                    <span className={`ri-ico ${cls}`}>{icon}</span>
                    <div style={{ minWidth: 0 }}>
                      <div className="ri-title" style={{ overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
                        {r.type === 'git' ? `${r.sub} - ${r.title.slice(0, 18)}` : r.title}
                      </div>
                      <div className="ri-time">{fmtAgo(r.time)}</div>
                    </div>
                  </div>
                );
              })}
            </div>
          </div>
        </div>
      </div>

      <ReportPreviewModal state={preview} onClose={() => { setPreview(null); load(); }} />
    </div>
  );
}
