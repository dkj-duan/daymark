import React, { useMemo, useState } from 'react';
import { Input, Tooltip } from 'antd';
import {
  MenuFoldOutlined, MenuUnfoldOutlined, SearchOutlined, SettingOutlined,
} from '@ant-design/icons';
import { useSkeleton } from '../../lib/ui.jsx';
import {
  KIND_META, REPORT_KINDS, currentPeriod, periodAnchor,
  periodShortLabel, periodSubLabel,
} from '../../lib/reportPeriod.js';

function sourceInfo(report) {
  const meta = report?.meta || {};
  const mode = meta.scope?.mode;
  if (meta.source === 'llm') return { label: 'AI', cls: 'ai' };
  if (mode === 'custom') return { label: '自选', cls: 'custom' };
  if (mode === 'all') return { label: '含个人', cls: 'custom' };
  if (meta.source === 'template') return { label: '模板', cls: 'tpl' };
  return { label: '', cls: '' };
}

function sortByPeriod(kind, rows) {
  return [...rows].sort((a, b) => (
    periodAnchor(kind, b.period).valueOf() - periodAnchor(kind, a.period).valueOf()
  ));
}

export default function ReportLibrary({
  reports = [], counts = {}, kind, period, loading, open, onToggleOpen,
  onKind, onSelect,
}) {
  const [filterText, setFilterText] = useState('');
  const showLoading = useSkeleton(loading && !reports.length, { delay: 160, minShow: 260 });
  const current = currentPeriod(kind);
  const rows = useMemo(() => sortByPeriod(kind, reports.filter((r) => r.kind === kind)), [kind, reports]);
  const currentSaved = rows.find((r) => r.period === current);
  const allHistory = useMemo(() => rows.filter((r) => r.period !== current), [rows, current]);

  const history = useMemo(() => {
    const kw = filterText.trim().toLowerCase();
    if (!kw) return allHistory;
    return allHistory.filter((r) => (
      String(r.period || '').toLowerCase().includes(kw)
      || String(periodShortLabel(kind, r.period) || '').toLowerCase().includes(kw)
      || String(r.excerpt || '').toLowerCase().includes(kw)
    ));
  }, [allHistory, filterText, kind]);

  return (
    <aside className={`reports-lib${open ? '' : ' is-collapsed'}`} aria-label="报告库">
      <div className="rlib-full" aria-hidden={!open}>
        <div className="rlib-head">
          <div>
            <div className="rlib-title">报告库</div>
            <div className="rlib-sub">周 / 月 / 季 / 年归档</div>
          </div>
          <Tooltip title="收起报告库">
            <button type="button" className="rlib-collapse" onClick={onToggleOpen} aria-label="收起报告库">
              <MenuFoldOutlined />
            </button>
          </Tooltip>
        </div>

        <div className="rlib-kinds">
          {REPORT_KINDS.map((k) => {
            const n = counts[k] ?? reports.filter((r) => r.kind === k).length;
            return (
              <button
                key={k}
                type="button"
                className={`rlib-kind${kind === k ? ' on' : ''}`}
                onClick={() => { setFilterText(''); onKind(k); }}
              >
                <span className="rlib-kind-glyph">{KIND_META[k].glyph}</span>
                <span className="rlib-kind-name">{KIND_META[k].label}</span>
                <span className="rlib-kind-n">{n}</span>
              </button>
            );
          })}
        </div>

        <div className="rlib-list fade-swap" role="list" key={kind}>
          <div className="rlib-list-head">
            <span>归档清单</span>
            <span>{allHistory.length} 份</span>
          </div>

          {allHistory.length > 5 && (
            <div className="rlib-filter">
              <Input
                size="small"
                allowClear
                prefix={<SearchOutlined style={{ color: 'var(--text3)', fontSize: 11 }} />}
                placeholder="筛选归档周期…"
                value={filterText}
                onChange={(e) => setFilterText(e.target.value)}
              />
            </div>
          )}

          {showLoading ? (
            <div className="rlib-skel" aria-label="加载中">
              <i /><i /><i /><i />
            </div>
          ) : (
            <>
              {!filterText.trim() && (
                <button
                  type="button"
                  role="listitem"
                  className={`rlib-item is-current${period === current ? ' on' : ''}`}
                  onClick={() => onSelect(current)}
                >
                  <span className={`rlib-dot${currentSaved ? ' saved' : ' draft'}`} />
                  <span className="rlib-item-main">
                    <span className="rlib-item-title">本期 · {periodShortLabel(kind, current)}</span>
                    <span className="rlib-item-sub">{periodSubLabel(kind, current)}</span>
                  </span>
                  <span className={`rlib-tag${currentSaved ? ` ${sourceInfo(currentSaved).cls}` : ' muted'}`}>
                    {currentSaved ? (sourceInfo(currentSaved).label || '已存档') : '未生成'}
                  </span>
                </button>
              )}

              {history.map((r) => {
                const src = sourceInfo(r);
                return (
                  <button
                    key={`${r.kind}-${r.period}`}
                    type="button"
                    role="listitem"
                    className={`rlib-item${period === r.period ? ' on' : ''}`}
                    onClick={() => onSelect(r.period)}
                  >
                    <span className={`rlib-dot ${src.cls === 'ai' ? 'ai' : 'saved'}`} />
                    <span className="rlib-item-main">
                      <span className="rlib-item-title">{periodShortLabel(kind, r.period)}</span>
                      <span className="rlib-item-sub">{periodSubLabel(kind, r.period)}</span>
                    </span>
                    {src.label && <span className={`rlib-tag ${src.cls}`}>{src.label}</span>}
                  </button>
                );
              })}

              {filterText.trim() && !history.length && (
                <div className="rlib-empty">没有匹配「{filterText.trim()}」的历史归档</div>
              )}
              {!filterText.trim() && !allHistory.length && !currentSaved && (
                <div className="rlib-empty">还没有历史{kind === 'weekly' ? '周报' : KIND_META[kind].label}，点右侧「生成」开始。</div>
              )}
              {!filterText.trim() && !allHistory.length && currentSaved && (
                <div className="rlib-empty">还没有更早的归档。</div>
              )}
            </>
          )}
        </div>

        <div className="rlib-foot">
          <button type="button" className="rlib-settings" onClick={() => { location.hash = '#/settings?section=reports'; }}>
            <SettingOutlined /> 报告模板与定时设置
          </button>
        </div>
      </div>

      <div className="rlib-mini" aria-hidden={open}>
        <Tooltip title="展开报告库" placement="right">
          <button type="button" className="rlib-collapse" onClick={onToggleOpen} aria-label="展开报告库">
            <MenuUnfoldOutlined />
          </button>
        </Tooltip>
        {REPORT_KINDS.map((k) => {
          const n = counts[k] ?? reports.filter((r) => r.kind === k).length;
          return (
            <Tooltip key={k} title={`${KIND_META[k].label}（${n} 份）`} placement="right">
              <button
                type="button"
                className={`rlib-glyph${kind === k ? ' on' : ''}`}
                onClick={() => { onKind(k); if (!open) onToggleOpen(); }}
              >
                {KIND_META[k].glyph}
                {n > 0 && <em className="rlib-glyph-n">{n > 99 ? '99+' : n}</em>}
              </button>
            </Tooltip>
          );
        })}
        <Tooltip title="报告设置" placement="right">
          <button type="button" className="rlib-collapse rlib-gear"
                  onClick={() => { location.hash = '#/settings?section=reports'; }}>
            <SettingOutlined />
          </button>
        </Tooltip>
      </div>
    </aside>
  );
}
