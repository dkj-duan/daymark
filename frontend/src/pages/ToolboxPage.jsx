import React from 'react';
import { ToolOutlined } from '@ant-design/icons';
import PageHead from '../components/PageHead.jsx';
import { PAGES, TOOLBOX_GROUPS } from '../lib/routes.js';
import '../styles/toolbox.css';

/* 分组、卡片标题、色调与描述全在 lib/routes.js 的 TOOLBOX_GROUPS（唯一真源），
   图标与 hash 取同一份 PAGES——这里只负责画，别再手写第二份清单。 */
export default function ToolboxPage({ go }) {
  return (
    <div className="page-toolbox">
      <PageHead
        icon={<ToolOutlined />}
        title="工具箱"
        sub="按用途分组 · 点击进入"
      />
      {/* 页头固定，只让分组区域滚动（与其他工具页一致） */}
      <div className="tb-scroll">
      {TOOLBOX_GROUPS.map(({ title, tools }) => (
        <section key={title} className="tb-group">
          <div className="tb-group-head">
            <span className="tb-group-title">{title}</span>
            <span className="tb-group-count">{tools.length}</span>
          </div>
          <div className="tb-grid">
            {tools.map((t) => {
              const page = PAGES[t.key];
              if (!page) return null;
              return (
                <button
                  key={t.key}
                  type="button"
                  className="tb-card"
                  onClick={() => go(`${page.hash}${page.hash.includes('?') ? '&' : '?'}from=toolbox`)}
                >
                  <span className={`tb-icon ${t.tone}`}>{page.icon}</span>
                  <span className="tb-body">
                    <span className="tb-title">{t.title}</span>
                    <span className="tb-desc" title={t.desc}>{t.desc}</span>
                  </span>
                  <span className="tb-arrow" aria-hidden>›</span>
                </button>
              );
            })}
          </div>
        </section>
      ))}
      </div>
    </div>
  );
}
