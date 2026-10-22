import React from 'react';
import { MenuFoldOutlined, MenuUnfoldOutlined, SettingOutlined } from '@ant-design/icons';
import { useSkeleton } from '../../lib/ui.jsx';
import {
  KIND_META, REPORT_KINDS, currentPeriod, periodAnchor,
  periodShortLabel, periodSubLabel,
} from '../../lib/reportPeriod.js';

function sourceLabel(report) {
  const meta = report?.meta || {};
  const mode = meta.scope?.mode;
  if (mode === 'custom') return '自选';
  if (mode === 'all') return '含个人';
  if (meta.source === 'llm') return 'AI';
  if (meta.source === 'template') return '模板';
  return '';
}

function sortByPeriod(kind, rows) {
  return [...rows].sort((a, b) => (
    periodAnchor(kind, b.period).valueOf() - periodAnchor(kind, a.period).valueOf()
  ));
}

/** 报告库：收起/展开用同一棵 DOM 做宽度过渡。
 *  全量内容层保持固定宽（裁切 + 淡出），窄轨按钮层淡入——
 *  两套 DOM 直接换会让右栏瞬间跳一下（2026-10-23 反馈）。 */
export default function ReportLibrary({
  reports = [], counts = {}, kind, period, loading, open, onToggleOpen,
  onKind, onSelect,
}) {
  const showLoading = useSkeleton(loading && !reports.length, { delay: 160, minShow: 260 });
  const current = currentPeriod(kind);
  const rows = sortByPeriod(kind, reports.filter((r) => r.kind === kind));
  const currentSaved = rows.find((r) => r.period === current);
  const history = rows.filter((r) => r.period !== current);

  return (
    <aside className={`reports-lib${open ? '' : ' is-collapsed'}`} aria-label="报告库">
      <div className="rlib-full" aria-hidden={!open}>
        <div className="rlib-head">
          <div>
            <div className="rlib-title">报告库</div>
            <div className="rlib-sub">周 / 月 / 季 / 年归档</div>
          </div>
          <button type="button" className="rlib-collapse" onClick={onToggleOpen}
                  title="收起报告库" aria-label="收起报告库">
            <MenuFoldOutlined />
          </button>
        </div>

        <div className="rlib-kinds">
          {REPORT_KINDS.map((k) => {
            const n = counts[k] ?? reports.filter((r) => r.kind === k).length;
            return (
              <button
                key={k}
                type="button"
                className={`rlib-kind${kind === k ? ' on' : ''}`}
                onClick={() => onKind(k)}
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
            <span>归档</span>
            <span>{history.length} 份</span>
          </div>
          {showLoading ? (
            <div className="rlib-skel" aria-label="加载中">
              <i /><i /><i />
            </div>
          ) : (
            <>
              <button
                type="button"
                role="listitem"
                className={`rlib-item is-current${period === current ? ' on' : ''}`}
                onClick={() => onSelect(current)}
              >
                <span className="rlib-item-main">
                  <span className="rlib-item-title">本期 · {periodShortLabel(kind, current)}</span>
                  <span className="rlib-item-sub">{periodSubLabel(kind, current)}</span>
                </span>
                <span className={`rlib-tag${currentSaved ? '' : ' muted'}`}>
                  {currentSaved ? (sourceLabel(currentSaved) || '已存档') : '未生成'}
                </span>
              </button>
              {history.map((r) => (
                <button
                  key={`${r.kind}-${r.period}`}
                  type="button"
                  role="listitem"
                  className={`rlib-item${period === r.period ? ' on' : ''}`}
                  onClick={() => onSelect(r.period)}
                >
                  <span className="rlib-item-main">
                    <span className="rlib-item-title">{periodShortLabel(kind, r.period)}</span>
                    <span className="rlib-item-sub">{periodSubLabel(kind, r.period)}</span>
                  </span>
                  {sourceLabel(r) && <span className="rlib-tag">{sourceLabel(r)}</span>}
                </button>
              ))}
              {!history.length && !currentSaved && (
                <div className="rlib-empty">还没有历史{kind === 'weekly' ? '周报' : KIND_META[kind].label}，点上方「生成」开始。</div>
              )}
              {!history.length && currentSaved && (
                <div className="rlib-empty">还没有更早的归档。</div>
              )}
            </>
          )}
        </div>

        <div className="rlib-foot">
          <button type="button" className="rlib-settings" onClick={() => { location.hash = '#/settings?section=reports'; }}>
            <SettingOutlined /> 报告设置
          </button>
        </div>
      </div>

      <div className="rlib-mini" aria-hidden={open}>
        <button type="button" className="rlib-collapse" onClick={onToggleOpen}
                title="展开报告库" aria-label="展开报告库">
          <MenuUnfoldOutlined />
        </button>
        {REPORT_KINDS.map((k) => (
          <button
            key={k}
            type="button"
            className={`rlib-glyph${kind === k ? ' on' : ''}`}
            onClick={() => { onKind(k); if (!open) onToggleOpen(); }}
            title={KIND_META[k].label}
          >
            {KIND_META[k].glyph}
          </button>
        ))}
        <button type="button" className="rlib-collapse rlib-gear" title="报告设置"
                onClick={() => { location.hash = '#/settings?section=reports'; }}>
          <SettingOutlined />
        </button>
      </div>
    </aside>
  );
}
