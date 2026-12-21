import React, { useMemo, useRef, useState } from 'react';
import {
  CloseOutlined, DownOutlined, HistoryOutlined, SearchOutlined,
} from '@ant-design/icons';
import PageHead from '../components/PageHead.jsx';
import { BackToTop } from '../lib/ui.jsx';
import { CHANGELOG_START, RECENT_CHANGES, RELEASES } from '../features/changelog/releases.js';
import '../styles/changelog.css';

const KIND_META = {
  new: { label: '新增' },
  improve: { label: '优化' },
  fix: { label: '修复' },
};
const KIND_ORDER = ['new', 'improve', 'fix'];
const FILTERS = [
  { key: 'all', label: '全部' },
  { key: 'new', label: '新增' },
  { key: 'improve', label: '优化' },
  { key: 'fix', label: '修复' },
];
const DEFAULT_OPEN_HISTORY = 2;

const timeline = RECENT_CHANGES ? [RECENT_CHANGES, ...RELEASES] : RELEASES;
const relKey = (r) => r.version || `draft-${r.date}`;

function countByKind(r) {
  const counts = { new: 0, improve: 0, fix: 0 };
  for (const sec of r.sections) counts[sec.kind] = (counts[sec.kind] || 0) + sec.items.length;
  return counts;
}

export default function ChangelogPage({ version }) {
  const [kindFilter, setKindFilter] = useState('all');
  const [query, setQuery] = useState('');
  const [expanded, setExpanded] = useState(
    () => new Set(timeline.slice(1, 1 + DEFAULT_OPEN_HISTORY).map(relKey)),
  );
  const searchRef = useRef(null);
  const monthRefs = useRef(new Map());

  const normalizedQuery = query.trim().toLowerCase();
  const isFiltering = kindFilter !== 'all' || normalizedQuery.length > 0;

  const totalItems = useMemo(() => timeline.reduce(
    (n, r) => n + r.sections.reduce((m, sec) => m + sec.items.length, 0), 0), []);

  const filteredTimeline = useMemo(() => {
    const out = [];
    for (const r of timeline) {
      const verText = r.version ? `v${r.version} ${r.version}` : '未发布';
      const headHit = !normalizedQuery
        || verText.toLowerCase().includes(normalizedQuery)
        || r.title.toLowerCase().includes(normalizedQuery)
        || r.date.includes(normalizedQuery);
      const sections = r.sections
        .filter((sec) => kindFilter === 'all' || sec.kind === kindFilter)
        .map((sec) => ({
          ...sec,
          items: headHit
            ? sec.items
            : sec.items.filter((text) => text.toLowerCase().includes(normalizedQuery)),
        }))
        .filter((sec) => sec.items.length > 0);
      if (sections.length > 0) out.push({ ...r, sections });
    }
    return out;
  }, [kindFilter, normalizedQuery]);

  const latest = !isFiltering ? filteredTimeline[0] : null;
  const historyList = isFiltering ? filteredTimeline : filteredTimeline.slice(1);

  const monthGroups = useMemo(() => {
    const groups = [];
    for (const r of historyList) {
      const key = r.date.slice(0, 7);
      const prev = groups[groups.length - 1];
      if (prev && prev.key === key) prev.items.push(r);
      else groups.push({ key, items: [r] });
    }
    return groups;
  }, [historyList]);

  const matchedItemCount = useMemo(() => filteredTimeline.reduce(
    (n, r) => n + r.sections.reduce((m, sec) => m + sec.items.length, 0), 0), [filteredTimeline]);

  const allExpanded = !isFiltering && historyList.length > 0
    && historyList.every((r) => expanded.has(relKey(r)));

  const toggleOne = (key) => {
    if (isFiltering) return;
    setExpanded((prev) => {
      const next = new Set(prev);
      if (next.has(key)) next.delete(key);
      else next.add(key);
      return next;
    });
  };

  const toggleAll = () => {
    if (allExpanded) {
      setExpanded(new Set(timeline.slice(1, 1 + DEFAULT_OPEN_HISTORY).map(relKey)));
    } else {
      setExpanded(new Set(timeline.slice(1).map(relKey)));
    }
  };

  const jumpMonth = (key) => {
    const el = monthRefs.current.get(key);
    if (el) el.scrollIntoView({ behavior: 'smooth', block: 'start' });
  };

  const renderSections = (sections) => (
    <div className="clg-sections">
      {sections.map((sec) => (
        <section className={`clg-sec is-${sec.kind}`} key={sec.kind}>
          <div className="clg-sec-head">
            <span className={`clg-kind-pill ${sec.kind}`}>
              <i aria-hidden="true" />
              {KIND_META[sec.kind].label}
            </span>
            <span className="clg-sec-count">{sec.items.length}</span>
          </div>
          <ul className="clg-items">
            {sec.items.map((text) => (
              <li key={text}>{text}</li>
            ))}
          </ul>
        </section>
      ))}
    </div>
  );

  return (
    <div className="clg-page">
      <PageHead
        icon={<HistoryOutlined />}
        title="更新日志"
        sub={`${CHANGELOG_START} 至今 · ${RELEASES.length} 个版本 · ${totalItems} 条记录`}
      />

      {/* 顶部工具栏：分类筛选 + 月份跳转 + 搜索 */}
      <div className="clg-bar" role="region" aria-label="筛选与检索">
        <div className="clg-seg" role="tablist" aria-label="按类型筛选">
          {FILTERS.map((f) => (
            <button
              key={f.key}
              type="button"
              role="tab"
              aria-selected={kindFilter === f.key}
              className={`clg-seg-btn${kindFilter === f.key ? ' is-active' : ''}`}
              onClick={() => setKindFilter(f.key)}
            >
              {f.key !== 'all' && <span className={`clg-seg-dot ${f.key}`} aria-hidden="true" />}
              <span>{f.label}</span>
            </button>
          ))}
        </div>

        <div className="clg-bar-right">
          {!isFiltering && monthGroups.length > 1 && (
            <div className="clg-month-jumps" aria-label="按月份跳转">
              {monthGroups.map(({ key }) => (
                <button
                  key={key}
                  type="button"
                  className="clg-jump-chip"
                  onClick={() => jumpMonth(key)}
                >
                  {Number(key.slice(5))} 月
                </button>
              ))}
            </div>
          )}

          <label className="clg-search">
            <SearchOutlined aria-hidden="true" />
            <input
              ref={searchRef}
              type="text"
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === 'Escape' && query) {
                  e.preventDefault();
                  setQuery('');
                }
              }}
              placeholder="搜索版本或功能..."
              aria-label="搜索更新日志"
            />
            {query && (
              <button
                type="button"
                className="clg-search-clear"
                onClick={() => {
                  setQuery('');
                  searchRef.current?.focus();
                }}
                aria-label="清空搜索"
              >
                <CloseOutlined />
              </button>
            )}
          </label>

          {!isFiltering && historyList.length > 0 && (
            <button type="button" className="clg-action-btn" onClick={toggleAll}>
              {allExpanded ? '收起旧版' : '展开全部'}
            </button>
          )}
        </div>
      </div>

      {isFiltering && (
        <div className="clg-filter-tip">
          <span>
            找到 <b>{filteredTimeline.length}</b> 个版本，共 <b>{matchedItemCount}</b> 条记录
          </span>
          <button
            type="button"
            className="clg-reset-btn"
            onClick={() => {
              setKindFilter('all');
              setQuery('');
            }}
          >
            重置筛选
          </button>
        </div>
      )}

      {filteredTimeline.length === 0 ? (
        <div className="clg-empty">
          <p>没有匹配的更新记录</p>
          <button
            type="button"
            className="clg-action-btn"
            onClick={() => {
              setKindFilter('all');
              setQuery('');
            }}
          >
            清空筛选条件
          </button>
        </div>
      ) : (
        <>
          {/* 最新版本：简洁的置顶版本卡片 */}
          {latest && (() => {
            const counts = countByKind(latest);
            const isCurrent = Boolean(latest.version && latest.version === version);
            return (
              <article className="clg-featured" id={`rel-${relKey(latest)}`}>
                <header className="clg-featured-head">
                  <div className="clg-featured-meta">
                    <span className="clg-ver-pill">{latest.version ? `v${latest.version}` : '未发布'}</span>
                    {isCurrent && <span className="clg-status-pill">当前版本</span>}
                    {latest.milestone && <span className="clg-status-pill mile">里程碑</span>}
                    <time className="clg-featured-date" dateTime={latest.date}>{latest.date}</time>
                  </div>
                  <h2 className="clg-featured-title">{latest.title}</h2>
                  <div className="clg-mini-stats">
                    {KIND_ORDER.filter((k) => counts[k] > 0).map((k) => (
                      <span key={k} className={`clg-stat-chip ${k}`}>
                        <i aria-hidden="true" />
                        {KIND_META[k].label} {counts[k]}
                      </span>
                    ))}
                  </div>
                </header>
                <div className="clg-featured-body">
                  {renderSections(latest.sections)}
                </div>
              </article>
            );
          })()}

          {/* 历史版本：左日期版本 + 右圆角卡片 */}
          {monthGroups.map(({ key, items }) => {
            const [y, m] = key.split('-');
            return (
              <section
                className="clg-month"
                key={key}
                ref={(el) => {
                  if (el) monthRefs.current.set(key, el);
                  else monthRefs.current.delete(key);
                }}
              >
                <div className="clg-month-head">
                  <h3 className="clg-month-title">{y} 年 {Number(m)} 月</h3>
                  <span className="clg-month-count">{items.length} 个版本</span>
                  <span className="clg-month-line" aria-hidden="true" />
                </div>

                <div className="clg-rows">
                  {items.map((r) => {
                    const id = relKey(r);
                    const open = isFiltering || expanded.has(id);
                    const counts = countByKind(r);
                    const isCurrent = Boolean(r.version && r.version === version);
                    return (
                      <div className="clg-row" key={id} id={`rel-${id}`}>
                        <aside className="clg-row-meta">
                          <span className="clg-row-ver">{r.version ? `v${r.version}` : '未发布'}</span>
                          <time className="clg-row-date" dateTime={r.date}>{r.date}</time>
                          {isCurrent && <span className="clg-meta-tag now">当前</span>}
                          {r.milestone && <span className="clg-meta-tag mile">里程碑</span>}
                        </aside>

                        <article className={`clg-card${open ? ' is-open' : ''}`}>
                          <div
                            className="clg-card-head"
                            role={isFiltering ? undefined : 'button'}
                            tabIndex={isFiltering ? undefined : 0}
                            aria-expanded={isFiltering ? undefined : open}
                            onClick={isFiltering ? undefined : () => toggleOne(id)}
                            onKeyDown={isFiltering ? undefined : (e) => {
                              if (e.key === 'Enter' || e.key === ' ') {
                                e.preventDefault();
                                toggleOne(id);
                              }
                            }}
                          >
                            <div className="clg-card-title-wrap">
                              <h4 className="clg-card-title">{r.title}</h4>
                              <div className="clg-card-pills">
                                {KIND_ORDER.filter((k) => counts[k] > 0).map((k) => (
                                  <span key={k} className={`clg-stat-chip ${k}`}>
                                    <i aria-hidden="true" />
                                    {KIND_META[k].label} {counts[k]}
                                  </span>
                                ))}
                              </div>
                            </div>
                            {!isFiltering && (
                              <span className={`clg-toggle-icon${open ? ' is-open' : ''}`} aria-hidden="true">
                                <DownOutlined />
                              </span>
                            )}
                          </div>
                          {open && (
                            <div className="clg-card-body">
                              {renderSections(r.sections)}
                            </div>
                          )}
                        </article>
                      </div>
                    );
                  })}
                </div>
              </section>
            );
          })}

          <footer className="clg-foot">
            按版本人工维护 · 更早的原型阶段已并入 1.0.0
          </footer>
        </>
      )}

      <BackToTop fixed threshold={420} />
    </div>
  );
}
