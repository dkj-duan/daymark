/* 小说（独立菜单页）：#/novel 书架 · #/novel/<uid> 工作台。 */
import React from 'react';
import NovelShelf from './NovelShelf.jsx';
import NovelWorkspace from './NovelWorkspace.jsx';

export default function NovelPage({ uid = null, go }) {
  return uid
    ? <NovelWorkspace uid={uid} go={go} />
    : <NovelShelf go={go} />;
}
