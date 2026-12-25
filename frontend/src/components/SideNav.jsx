import React from 'react';
import { Dropdown, Tooltip } from 'antd';
import {
  CheckSquareOutlined, DownOutlined, EditOutlined, FileTextOutlined,
  MenuFoldOutlined, MenuUnfoldOutlined, PlusOutlined, RightOutlined,
} from '@ant-design/icons';
import { PAGES, NAV_GROUPS, BOTTOM_NAV_EXTRA } from '../lib/routes.js';

/* 侧栏「新建」的三个去向。待办复用 #/todo?new=1（页面已有入口），
   笔记走 #/notes?new=1（NotesTab 进页即建），记录落到日报标签页。 */
const NEW_ACTIONS = [
  { key: 'todo', label: '新建待办', icon: <CheckSquareOutlined />, hash: '#/todo?new=1' },
  { key: 'note', label: '新建笔记', icon: <EditOutlined />, hash: '#/notes?new=1' },
  { key: 'entry', label: '记一笔', icon: <FileTextOutlined />, hash: '#/records?tab=daily' },
];

export default function SideNav({ route, profile, badges = {}, go, collapsed, onToggleSide }) {
  const name = profile?.name || '本地用户';
  const bottomNav = [...BOTTOM_NAV_EXTRA];
  const badgeFor = (key) => {
    if (key === 'inbox' && badges.inbox_pending > 0) {
      return { count: badges.inbox_pending, tone: 'primary' };
    }
    if (key === 'todo') {
      const total = (badges.todo_overdue || 0) + (badges.todo_today || 0);
      if (total > 0) return { count: total, tone: badges.todo_overdue > 0 ? 'danger' : 'muted' };
    }
    if (key === 'sites' && badges.incidents > 0) {
      return { count: badges.incidents, tone: 'danger' };
    }
    if (key === 'mediaTasks' && badges.media_active > 0) {
      return { count: badges.media_active, tone: 'live' };
    }
    return null;
  };
  /* 菜单项常驻包一层 Tooltip，折叠/展开只改 title：节点类型不变。
     以前折叠才包 Tooltip、展开退回裸 button——React 会把整棵按钮重建一遍，
     展开瞬间 12 个菜单项闪一下（2026-10 真实反馈）。
     title 规则：有全称（tip）就常显全称（标签缩成 2 字后补语义）；
     没全称的只在折叠（纯图标）时显示标签，展开后不打扰。 */
  const item = (it) => {
    const b = badgeFor(it.key);
    return (
      <Tooltip key={it.key} title={it.tip || (collapsed ? it.label : '')} placement="right">
        <button
          type="button"
          className={`nav-item${route.page === it.key ? ' active' : ''}`}
          onClick={() => go(it.hash)}
          aria-current={route.page === it.key ? 'page' : undefined}
        >
          {it.icon}
          <span className="nav-label">{it.label}</span>
          {b && (
            <span className={`nav-badge is-${b.tone}`} aria-label={`${b.count} 项`}>
              {b.count > 99 ? '99+' : b.count}
            </span>
          )}
        </button>
      </Tooltip>
    );
  };

  const onNew = ({ key }) => {
    const hit = NEW_ACTIONS.find((a) => a.key === key);
    if (hit) go(hit.hash);
  };

  return (
    <aside className={`app-side${collapsed ? ' collapsed' : ''}`}>
      {/* 品牌区已上移到自定义标题栏（TitleBar），侧栏不再画第二份「日迹」——
          回首页点标题栏品牌即可。这里直接从「新建」行开始。 */}

      {/* 折叠开关与「新建」同行收尾（2026-10-20 四轮反馈后的定稿）：
          两者都是侧栏级动作，聚在一行既贴近菜单；收起时头部转竖排，
          开关掉到「新建」图标正下方，仍在菜单本体上。 */}
      <div className="side-actions">
        <Dropdown
          trigger={['click']}
          placement="bottomLeft"
          menu={{
            items: NEW_ACTIONS.map((a) => ({ key: a.key, icon: a.icon, label: a.label })),
            onClick: onNew,
          }}
        >
          <button
            type="button"
            className="nav-new"
            title={collapsed ? '新建' : undefined}
            aria-label="新建"
            aria-haspopup="menu"
          >
            <span className="nav-new-ico"><PlusOutlined /></span>
            <span className="nav-new-label">新建</span>
            <DownOutlined className="nav-new-caret" />
          </button>
        </Dropdown>
        <button
          type="button"
          className="side-toggle"
          onClick={onToggleSide}
          title={collapsed ? '展开侧栏' : '收起侧栏'}
          aria-label={collapsed ? '展开侧栏' : '收起侧栏'}
          aria-expanded={!collapsed}
        >
          {collapsed ? <MenuUnfoldOutlined /> : <MenuFoldOutlined />}
        </button>
      </div>

      <div className="nav-scroll">
        {NAV_GROUPS.map((group) => (
          <div className="nav-group" key={group.title}>
            <div className="nav-group-title">{group.title}</div>
            {group.keys.map((key) => item({ key, ...PAGES[key] }))}
          </div>
        ))}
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
    </aside>
  );
}
