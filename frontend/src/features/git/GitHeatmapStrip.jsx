import React, { useMemo, useState } from 'react';
import { Tooltip } from 'antd';
import { DownOutlined, FireOutlined } from '@ant-design/icons';
import dayjs from 'dayjs';
import { COMMIT_TYPES, heatLevel } from './gitUtils.js';

const TYPE_ITEMS = COMMIT_TYPES.filter((t) => t.key !== 'all');

/* 可折叠 91 天提交热力条 + 类型分布比例条：点击任意格子即刻筛选当天提交 */
export default function GitHeatmapStrip({
  data,
  selectedDay,
  activeType,
  onSelectDay,
  onSelectType,
}) {
  const [collapsed, setCollapsed] = useState(false);

  const weeks = useMemo(() => {
    const days = data?.days || [];
    if (!days.length) return [];
    const firstDow = (dayjs(days[0].day).day() + 6) % 7; // 周一=0 .. 周日=6
    const padded = [
      ...Array.from({ length: firstDow }, () => null),
      ...days,
    ];
    const cols = [];
    for (let i = 0; i < padded.length; i += 7) {
      cols.push(padded.slice(i, i + 7));
    }
    return cols;
  }, [data]);

  const monthLabels = useMemo(() => {
    const out = [];
    let lastMonth = '';
    weeks.forEach((col, ci) => {
      const firstReal = col.find(Boolean);
      if (!firstReal) {
        out.push('');
        return;
      }
      const m = firstReal.day.slice(0, 7);
      if (m !== lastMonth) {
        lastMonth = m;
        out.push(`${Number(firstReal.day.slice(5, 7))}月`);
      } else {
        out.push('');
      }
    });
    return out;
  }, [weeks]);

  const types = data?.types || {};
  const typeTotal = Object.values(types).reduce((s, n) => s + (Number(n) || 0), 0);
  const maxDay = data?.max || 0;
  const loading = !data;

  return (
    <section className={`gt-heat-card${collapsed ? ' is-collapsed' : ''}${loading ? ' is-loading' : ''}`}>
      <div className="gt-heat-head">
        <div className="gt-heat-summary">
          <span className="gt-heat-title">
            <FireOutlined />
            <span>近一年活跃度</span>
          </span>
          {loading ? (
            <span className="gt-skel-bar" style={{ width: 148, height: 14 }} />
          ) : (
            <span className="gt-heat-kpi">
              <b>{data?.total ?? 0}</b> 提交
              <em>·</em>
              <b>{data?.active_days ?? 0}</b> 活跃天
              {(data?.streak ?? 0) > 0 && (
                <>
                  <em>·</em>
                  <span className="gt-streak">连续 {data.streak} 天</span>
                </>
              )}
            </span>
          )}
        </div>

        {loading ? (
          <div className="gt-type-dist" aria-hidden="true">
            <span className="gt-skel-bar" style={{ flex: 1, minWidth: 84, maxWidth: 240, height: 7, borderRadius: 999 }} />
            <div className="gt-type-legend">
              {[52, 46, 44, 44, 48].map((w, i) => (
                <span key={i} className="gt-skel-pill" style={{ width: w, height: 18 }} />
              ))}
            </div>
          </div>
        ) : typeTotal > 0 && (
          <div className="gt-type-dist" aria-label="提交类型分布">
            <div className="gt-type-bar">
              {TYPE_ITEMS.map((t) => {
                const n = Number(types[t.key] || 0);
                if (!n) return null;
                const pct = Math.max(4, Math.round((n / typeTotal) * 100));
                const on = activeType === t.key;
                return (
                  <Tooltip key={t.key} title={`${t.label}：${n} 条（${pct}%）· 点击筛选`}>
                    <button
                      type="button"
                      className={`gt-type-seg tone-${t.key}${on ? ' on' : ''}`}
                      style={{ flexGrow: n }}
                      onClick={() => onSelectType(on ? 'all' : t.key)}
                    />
                  </Tooltip>
                );
              })}
            </div>
            <div className="gt-type-legend">
              {TYPE_ITEMS.map((t) => {
                const n = Number(types[t.key] || 0);
                if (!n) return null;
                const on = activeType === t.key;
                return (
                  <button
                    key={t.key}
                    type="button"
                    className={`gt-type-chip${on ? ' on' : ''}`}
                    onClick={() => onSelectType(on ? 'all' : t.key)}
                  >
                    <i className={`commit-dot commit-dot-${t.key}`} />
                    <span>{t.label}</span>
                    <b>{n}</b>
                  </button>
                );
              })}
            </div>
          </div>
        )}

        <button
          type="button"
          className="gt-heat-toggle"
          onClick={() => setCollapsed((v) => !v)}
          aria-expanded={!collapsed}
          title={collapsed ? '展开热力图' : '收起热力图'}
        >
          <span>{collapsed ? '展开' : '收起'}</span>
          <DownOutlined className="gt-heat-arrow" />
        </button>
      </div>

      <div className="gt-heat-collapse">
        <div className="gt-heat-inner">
          <div className="gt-heat-grid-wrap">
            <div className="gt-heat-weekdays" aria-hidden="true">
              <span>一</span>
              <span />
              <span>三</span>
              <span />
              <span>五</span>
              <span />
              <span>日</span>
            </div>
            <div className="gt-heat-scroll">
              <div className="gt-heat-months" aria-hidden="true">
                {monthLabels.map((lbl, ci) => (
                  <span key={ci} className="gt-heat-month">{lbl}</span>
                ))}
              </div>
              <div className="gt-heat-grid" role="grid" aria-label="近一年每日提交热力图">
                {loading ? Array.from({ length: 53 }, (_, ci) => (
                  <div key={`sk-${ci}`} className="gt-heat-col">
                    {Array.from({ length: 7 }, (__, ri) => (
                      <span key={ri} className="gt-heat-cell gt-skel-cell" />
                    ))}
                  </div>
                )) : weeks.map((col, ci) => (
                  <div key={ci} className="gt-heat-col">
                    {col.map((cell, ri) => {
                      if (!cell) return <span key={`e-${ci}-${ri}`} className="gt-heat-cell empty" />;
                      const lv = heatLevel(cell.n, maxDay);
                      const on = selectedDay === cell.day;
                      return (
                        <Tooltip
                          key={cell.day}
                          title={`${cell.day} · ${cell.n} 次提交${on ? '（点击取消筛选）' : '（点击查看当天）'}`}
                        >
                          <button
                            type="button"
                            className={`gt-heat-cell lv-${lv}${on ? ' on' : ''}`}
                            onClick={() => onSelectDay(on ? null : cell.day)}
                            aria-label={`${cell.day} ${cell.n} 次提交`}
                          />
                        </Tooltip>
                      );
                    })}
                  </div>
                ))}
              </div>
            </div>
            <div className="gt-heat-scale" aria-hidden="true">
              <span>少</span>
              {[0, 1, 2, 3, 4].map((lv) => (
                <i key={lv} className={`gt-heat-cell lv-${lv}`} />
              ))}
              <span>多</span>
            </div>
          </div>
        </div>
      </div>
    </section>
  );
}
