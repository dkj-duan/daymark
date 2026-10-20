/**
 * 槽式分段控件：全站「视图切换」的唯一实现（样式在 base.css 的 .seg-tabs）。
 *
 * 为什么不用 antd Segmented：
 * ① 页面级视图切换需要在标签里放计数徽标（待办的「逾期」红点），antd 的 label 撑不开；
 * ② 手写的分段控件（记忆/录制）原来只有换色、没有滑动，跟 antd 的滑块不是一套语言。
 * 动效这里刻意做成与 antd Segmented 完全一致（transform/width .3s easeInOut），
 * 因此「页面级用本组件、表单里继续用 antd Segmented」也是同一套动作语言。
 *
 * items: [{ value, label, icon?, badge?, warn?, disabled? }]
 */
import React from 'react';

export default function SegTabs({
  items = [], value, onChange, className = '', ariaLabel = '',
  size = 'md', badgeTitle = '',
}) {
  const n = Math.max(1, items.length);
  const idx = Math.max(0, items.findIndex((it) => it.value === value));
  return (
    <div
      className={`seg-tabs${size === 'sm' ? ' seg-sm' : ''}${className ? ` ${className}` : ''}`}
      role="tablist"
      aria-label={ariaLabel}
      style={{ '--seg-n': n, '--seg-i': idx }}
    >
      {items.map((it) => {
        const on = it.value === value;
        return (
          <button
            key={String(it.value)}
            type="button"
            role="tab"
            aria-selected={on}
            disabled={!!it.disabled}
            className={`seg-tab${on ? ' on' : ''}`}
            onClick={() => onChange(it.value)}
          >
            {it.icon ? <span className="seg-ico">{it.icon}</span> : null}
            {/* data-text 给 CSS 留一个「加粗后」的隐藏副本：选中项 font-weight 600
                会把标签撑宽，容器是内容驱动的 inline-grid，切一次 tab 整条就变长变短 */}
            <span className="seg-label" data-text={typeof it.label === 'string' ? it.label : undefined}>
              {it.label}
            </span>
            {it.badge != null ? (
              <i
                className={`seg-badge${it.warn ? ' warn' : ''}`}
                title={badgeTitle || undefined}
              >
                {it.badge}
              </i>
            ) : null}
          </button>
        );
      })}
      <i className="seg-ind" aria-hidden="true" />
    </div>
  );
}
