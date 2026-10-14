import React from 'react';
import { Tooltip } from 'antd';
import { LeftOutlined, RightOutlined } from '@ant-design/icons';
import BrandMark from './BrandMark.jsx';
import { PAGES, MAIN_NAV_KEYS, BOTTOM_NAV_EXTRA } from '../lib/routes.js';

export default function SideNav({ route, profile, go, collapsed, onToggle }) {
  const name = profile?.name || '本地用户';
  const mainNav = MAIN_NAV_KEYS.map((key) => ({ key, ...PAGES[key] }));
  const bottomNav = [...BOTTOM_NAV_EXTRA];
  /* 菜单项常驻包一层 Tooltip，折叠/展开只改 title：节点类型不变。
     以前折叠才包 Tooltip、展开退回裸 button——React 会把整棵按钮重建一遍，
     展开瞬间 12 个菜单项闪一下（2026-10 真实反馈）。
     title 规则：有全称（tip）就常显全称（标签缩成 2 字后补语义）；
     没全称的只在折叠（纯图标）时显示标签，展开后不打扰。 */
  const item = (it) => (
    <Tooltip key={it.key} title={it.tip || (collapsed ? it.label : '')} placement="right">
      <button
        type="button"
        className={`nav-item${route.page === it.key ? ' active' : ''}`}
        onClick={() => go(it.hash)}
        aria-current={route.page === it.key ? 'page' : undefined}
      >
        {it.icon}<span className="nav-label">{it.label}</span>
      </button>
    </Tooltip>
  );
  return (
    <aside className={`app-side${collapsed ? ' collapsed' : ''}`}>
      <button type="button" className="nav-brand" onClick={() => go('#/')}>
        <BrandMark />
        <div className="brand-text">
          <div className="brand-name">日迹</div>
          <div className="brand-sub">Daymark · 记录每一天</div>
        </div>
      </button>

      <div className="nav-group">
        {mainNav.map(item)}
      </div>

      <div className="nav-side-bottom">
        <div className="nav-group">{bottomNav.map(item)}</div>
        <button type="button" className="side-user" onClick={() => go('#/settings')}>
          <span className="avatar">
            {profile?.avatar_url ? (
              <img src={profile.avatar_url} alt="" />
            ) : (
              (name[0] || '本').toUpperCase()
            )}
          </span>
          <div className="u-info">
            <div className="u-name">{name}</div>
            <div className="u-sub">本地存储 · 数据保存在本机</div>
          </div>
          <RightOutlined className="chev" style={{ fontSize: 11 }} />
        </button>
      </div>

      <button
        type="button"
        className="side-toggle"
        onClick={onToggle}
        title={collapsed ? '展开侧边栏' : '收起侧边栏'}
        aria-label={collapsed ? '展开侧边栏' : '收起侧边栏'}
      >
        <LeftOutlined className={`side-toggle-ico${collapsed ? ' flip' : ''}`} style={{ fontSize: 10 }} />
      </button>
    </aside>
  );
}
