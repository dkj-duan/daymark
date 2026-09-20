import React, { useCallback, useEffect, useState } from 'react';
import { App as AntApp, Button } from 'antd';
import {
  CalendarOutlined, CheckOutlined, CheckSquareOutlined, ClockCircleOutlined,
  FileTextOutlined, GlobalOutlined, GithubOutlined, SendOutlined,
  AlertOutlined, PauseOutlined,
} from '@ant-design/icons';
import dayjs from 'dayjs';
import isoWeek from 'dayjs/plugin/isoWeek';
import { api } from '../api.js';
import { fmtAgo, fmtLatency, STATE_TEXT } from '../util.js';
import { PageLoading, PageError, FreshAt } from '../ui.jsx';

dayjs.extend(isoWeek);

const SITE_HUES = [230, 20, 160, 260, 190, 320, 45, 110];

function greeting() {
  const h = new Date().getHours();
  if (h < 6) return { text: '夜深了', icon: '🌙' };
  if (h < 12) return { text: '早上好', icon: '☀️' };
  if (h < 14) return { text: '中午好', icon: '🌤️' };
  if (h < 18) return { text: '下午好', icon: '🌤️' };
  return { text: '晚上好', icon: '🌙' };
}

function Delta({ today, yest }) {
  const d = today - yest;
  if (d > 0) return <span className="delta-up">较昨日 +{d}</span>;
  if (d < 0) return <span className="delta-down">较昨日 {d}</span>;
  return <span className="delta-flat">较昨日持平</span>;
}

export default function HomePage({ profile, go }) {
  const { message } = AntApp.useApp();
  const [home, setHome] = useState(null);
  const [monitors, setMonitors] = useState([]);
  const [gitCommits, setGitCommits] = useState([]);
  const [todos, setTodos] = useState([]);
  const [todoCounts, setTodoCounts] = useState(null);
  const [removingTodoId, setRemovingTodoId] = useState(null);
  const [quick, setQuick] = useState('');
  const [freshAt, setFreshAt] = useState(null);
  const [loadError, setLoadError] = useState(false);

  const load = useCallback(async () => {
    try {
      const [h, ov, git, td] = await Promise.all([
        api('GET', '/api/home'),
        api('GET', '/api/overview'),
        api('GET', '/api/report/entries?source=git&order=desc&page_size=3'),
        api('GET', '/api/todos?view=today&page_size=6').catch(() => null),
      ]);
      setHome(h);
      setMonitors(ov.monitors);
      setGitCommits(git.entries);
      if (td) {
        setTodos(td.items || []);
        setTodoCounts(td.counts || null);
      }
      setFreshAt(Date.now());
      setLoadError(false);
    } catch {
      setLoadError(true);
    }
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

  const toggleHomeTodo = async (t) => {
    try {
      await api('POST', `/api/todos/${t.id}/toggle`, {});
      if (!t.done && t.repeat) message.success('已完成，已生成下一次待办');
      // 先播退场动画，动画结束后再刷新数据
      setRemovingTodoId(t.id);
      setTimeout(() => { setRemovingTodoId(null); load(); }, 380);
    } catch (e) { message.error(e.message); }
  };

  if (!home && loadError) return <PageError onRetry={load} />;
  if (!home) return <PageLoading minHeight={200} />;

  const g = greeting();
  const name = profile?.name || '';
  const todayCount = home.today.manual + home.today.git;
  const m = home.monitors;
  const siteCounts = [
    { key: 'up', label: '正常', cls: 'up', icon: <CheckSquareOutlined />, n: m.up ?? 0 },
    { key: 'degraded', label: '缓慢', cls: 'degraded', icon: <AlertOutlined />, n: m.degraded ?? 0 },
    { key: 'down', label: '异常', cls: 'down', icon: <AlertOutlined />, n: m.down ?? 0 },
    { key: 'paused', label: '离线', cls: 'paused', icon: <PauseOutlined />, n: m.paused ?? 0 },
  ];

  return (
    <div className="home-screen">
      <div className="hero">
        <span className="sun">{g.icon}</span>
        <div>
          <h1>{g.text}{name ? `，${name}` : ''}</h1>
          <div className="quote">「记录工作、总结成长，让每一天都有价值。」</div>
        </div>
        <svg className="mountains" viewBox="0 0 340 92" preserveAspectRatio="none" aria-hidden="true">
          <path d="M0 92 L60 38 L110 74 L170 20 L235 70 L290 42 L340 92 Z" fill="#d8e8fd" />
          <path d="M120 92 L200 34 L260 78 L310 50 L340 92 Z" fill="#c7ddf9" />
        </svg>
        <div className="hero-progress">
          <div className="hp-head">
            <b>今日已记录</b>
            <CalendarOutlined style={{ color: 'var(--primary)' }} />
          </div>
          <div className="hp-num">{todayCount}<span> 条</span></div>
          <div className="hp-sub">
            手动 {home.today.manual} · Git {home.today.git}
            <FreshAt time={freshAt} />
          </div>
        </div>
      </div>

      <div className="home-body">
        <div className="home-left">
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
                  <span className="count">{quick.length}/2000</span>
                  <Button type="primary" size="small" style={{ padding: '0 22px' }}
                    disabled={!quick.trim()} onClick={saveQuick}>保存</Button>
                </div>
              </div>
            </div>

            <div className="card home-todo-card">
              <div className="card-head">
                <span className="card-title">
                  <span className="ico ico-green"><CheckSquareOutlined /></span>今日待办
                  {todoCounts && todoCounts.today > 0 && (
                    <span className="ht-head-count">{todoCounts.today}</span>
                  )}
                  {todoCounts && todoCounts.overdue > 0 && (
                    <span className="ht-head-overdue">逾期 {todoCounts.overdue}</span>
                  )}
                </span>
                <span className="card-link" onClick={() => go('#/todo')}>管理待办</span>
              </div>
              <div className="ht-list">
                {todos.length === 0 && (
                  <div className="empty-hint">今天没有待办。到「待办」页规划一天吧。</div>
                )}
                {todos.slice(0, 6).map((t) => {
                  const overdue = !t.done && t.due_at && t.due_at < Date.now();
                  const d = t.due_at ? dayjs(t.due_at) : null;
                  const dueText = d
                    ? (d.isSame(dayjs(), 'day') ? `今天 ${d.format('HH:mm')}` : `${d.format('M月D日')} ${d.format('HH:mm')}`)
                    : '';
                  return (
                    <div key={t.id} className={`ht-row${t.done ? ' done' : ''}${removingTodoId === t.id ? ' is-out' : ''}`}>
                      <button
                        type="button"
                        className="todo-check-btn"
                        aria-label={t.done ? '标记未完成' : '标记完成'}
                        onClick={() => toggleHomeTodo(t)}
                      >
                        {t.done && <CheckOutlined />}
                      </button>
                      <div className="ht-body">
                        <div className="ht-title" title={t.title}>{t.title}</div>
                        <div className="ht-meta">
                          {t.priority === 2 && <span className="ht-pri">高</span>}
                          {t.repeat && <span className="ht-loop">循环</span>}
                          {t.due_at && (
                            <span className={`ht-due${overdue ? ' overdue' : ''}`}>
                              <ClockCircleOutlined /> {overdue ? '已逾期 · ' : ''}{dueText}
                            </span>
                          )}
                        </div>
                      </div>
                    </div>
                  );
                })}
              </div>
            </div>
          </div>

          <div className="home-row2">
            <div className="card">
              <div className="card-head">
                <span className="card-title"><span className="ico ico-orange"><GithubOutlined /></span>Git 项目记录</span>
                <span className="card-link" onClick={() => go('#/git')}>查看全部</span>
              </div>
              <div className="commit-list">
                {gitCommits.length === 0 && (
                  <div className="empty-hint">
                    还没有收集到提交。到「Git 记录」添加本地仓库后自动收集。
                  </div>
                )}
                {gitCommits.map((c) => (
                  <div key={c.id} className="commit-item">
                    <span className="repo-avatar"><GithubOutlined /></span>
                    <div style={{ minWidth: 0 }}>
                      <div className="c-repo">{c.project_name || '已删除项目'}</div>
                      <div className="c-msg">{c.content}</div>
                      <div className="c-meta">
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
              <div className="site-chips site-chips-4" role="list" aria-label="网站状态统计">
                {siteCounts.map((s) => (
                  <div className="site-chip" key={s.key} role="listitem">
                    <div className="sc-head">
                      <span className={`dot ${s.cls}`} style={{ width: 7, height: 7 }} />
                      <span className="sc-label">{s.label}</span>
                    </div>
                    <b>{s.n}</b>
                  </div>
                ))}
              </div>
              <div className="site-list">
                {monitors.length === 0 && (
                  <div className="empty-hint">还没有监听的网站。到「网站监听」添加一个吧。</div>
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
                <span className="oi-delta"><Delta today={home.today.manual} yest={home.yesterday.manual} /></span>
              </div>
              <div className="ov-item">
                <span className="oi-ico ico-orange"><GithubOutlined /></span>
                <div>
                  <div className="oi-label">Git 提交</div>
                  <div className="oi-num">{home.today.git}<small>次</small></div>
                </div>
                <span className="oi-delta"><Delta today={home.today.git} yest={home.yesterday.git} /></span>
              </div>
              <div className="ov-item">
                <span className="oi-ico ico-cyan"><GlobalOutlined /></span>
                <div>
                  <div className="oi-label">网站监听</div>
                  <div className="oi-num">
                    <span style={{ color: 'var(--green)' }}>{m.up}</span>
                    <small> 正常 </small>
                    <span style={{ color: m.degraded ? 'var(--orange)' : 'var(--text3)' }}>{m.degraded || 0}</span>
                    <small> 缓慢 </small>
                    <span style={{ color: m.down ? 'var(--red)' : 'var(--text3)' }}>{m.down || 0}</span>
                    <small> 异常</small>
                  </div>
                </div>
                <span className="oi-delta delta-flat">{m.total} 个站点</span>
              </div>
              <div className="ov-item">
                <span className="oi-ico ico-green"><CheckSquareOutlined /></span>
                <div>
                  <div className="oi-label">今日待办</div>
                  <div className="oi-num">
                    {todoCounts ? todoCounts.today : '-'}<small> 项</small>
                    {todoCounts && todoCounts.overdue > 0 && (
                      <span style={{ color: 'var(--red)' }}> · 逾期 {todoCounts.overdue}</span>
                    )}
                  </div>
                </div>
                <span className="oi-delta delta-flat">
                  {todoCounts ? `已完成 ${todoCounts.done}` : ''}
                </span>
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
                <div className="empty-hint">还没有任何记录</div>
              )}
              {home.recent.slice(0, 5).map((r, i) => {
                const isGit = r.type === 'git';
                const isIncident = r.type === 'incident';
                const icon = isGit ? <GithubOutlined style={{ color: 'var(--orange)' }} />
                  : isIncident ? <AlertOutlined style={{ color: 'var(--red)' }} />
                    : <FileTextOutlined style={{ color: 'var(--primary)' }} />;
                const cls = isGit ? 'ico-orange' : isIncident ? 'ico-red' : 'ico-blue';
                // Git：主行为仓库名，副行为提交信息（后端已拆开，避免「zhrc - zhrc」）
                const main = isGit ? (r.sub || 'Git 提交') : r.title;
                const sub = isGit ? r.title : null;
                return (
                  <div
                    key={`${r.type}-${i}`}
                    className="recent-item"
                    onClick={() => go(isIncident ? '#/sites' : isGit ? '#/git' : '#/daily')}
                    title={sub ? `${main}\n${sub}` : main}
                  >
                    <span className={`ri-ico ${cls}`}>{icon}</span>
                    <div style={{ minWidth: 0 }}>
                      <div className="ri-title">{main}</div>
                      {sub && <div className="ri-sub">{sub}</div>}
                      <div className="ri-time">{fmtAgo(r.time)}</div>
                    </div>
                  </div>
                );
              })}
            </div>
          </div>
        </div>
      </div>

    </div>
  );
}
