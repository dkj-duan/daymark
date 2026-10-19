import React from 'react';
import NotesTab from './NotesTab.jsx';

/**
 * 笔记独立菜单页：page-screen 撑满内容区。
 * #/notes 列表页 / #/notes/<uid> 全屏编辑页，由 App 路由解析出 uid 传入。
 * 未保存守卫接在 App 级导航（go）上：守卫拦下后弹窗三选一，确认后回放目标 hash。
 */
export default function NotesPage({ uid = null, focus = null, hl = '', isNew = false, themeMode = 'light', setPageGuard, go }) {
  return (
    <div className="page-screen has-back-top">
      <NotesTab
        openUid={uid}
        focus={focus}
        hl={hl}
        isNew={isNew}
        themeMode={themeMode}
        setGuard={setPageGuard}
        onProceed={(hash) => go(hash)}
      />
    </div>
  );
}
