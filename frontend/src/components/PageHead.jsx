/**
 * 统一页头（全站唯一实现，样式在 base.css 的 .page-head）。
 *
 * 结构：
 *   [图标 32×32] 标题 20px/750 · 副标题 12.5px
 *                              右侧：[更新时间] 刷新 其它 主操作(primary，最右)
 *   第二行（可选）：左＝统计   右＝搜索 / 筛选 / Segmented
 *
 * 约定：
 * · 图标块一律实色（--primary-weak 底 + --primary 图标），不用渐变；
 * · 搜索/筛选放第二行，不要塞进标题行；
 * · 动作顺序固定：更新时间 → 刷新 → 其它 → 主操作；
 * · 首页是仪表盘（日期徽章 + 问候语），不套这套。
 */
import React from 'react';

export default function PageHead({
  icon = null, title, sub = null, acts = null, stats = null, tools = null,
  className = '', statsLabel = '',
}) {
  return (
    <header className={`page-head${className ? ` ${className}` : ''}`}>
      <div className="page-head-row">
        {icon ? <span className="page-head-ico">{icon}</span> : null}
        <div className="page-head-main">
          <h1 className="page-head-title">{title}</h1>
          {sub ? <span className="page-head-sub" title={typeof sub === 'string' ? sub : undefined}>{sub}</span> : null}
        </div>
        {acts ? <div className="page-head-acts">{acts}</div> : null}
      </div>
      {stats || tools ? (
        <div className="page-head-tools">
          {stats ? <div className="page-head-stats" aria-label={statsLabel || undefined}>{stats}</div> : null}
          {tools ? <div className="page-head-tools-r">{tools}</div> : null}
        </div>
      ) : null}
    </header>
  );
}
