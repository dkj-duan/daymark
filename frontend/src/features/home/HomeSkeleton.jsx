import React from 'react';

/* 与首页 Bento 网格轮廓一致的轻量骨架屏：零跳动、零滚动条 */
export default function HomeSkeleton() {
  return (
    <div className="home-v5 hm-skel" aria-hidden="true">
      <div className="hm-skel-row head">
        <i className="hm-skel-blk" style={{ width: 224, height: 52, borderRadius: 16 }} />
        <div className="hm-skel-col">
          <i className="hm-skel-blk" style={{ width: 176, height: 22, borderRadius: 8 }} />
          <i className="hm-skel-blk" style={{ width: 280, height: 14, borderRadius: 7 }} />
        </div>
        <i className="hm-skel-blk" style={{ width: 148, height: 34, borderRadius: 12 }} />
      </div>
      <i className="hm-skel-blk" style={{ width: '100%', height: 48, borderRadius: 14 }} />
      <div className="hm-body">
        <div className="hm-col-main">
          <i className="hm-skel-blk hm-track" style={{ width: '100%', height: 204, borderRadius: 16 }} />
          <i className="hm-skel-blk hm-cd" style={{ width: '100%', height: 204, borderRadius: 16 }} />
          <i className="hm-skel-blk hm-feed" style={{ width: '100%', height: '100%', minHeight: 160, borderRadius: 16 }} />
        </div>
        <div className="hm-col-side">
          <i className="hm-skel-blk hm-todo" style={{ width: '100%', flex: '1 1 0', minHeight: 140, borderRadius: 16 }} />
          <i className="hm-skel-blk hm-life" style={{ width: '100%', height: 112, borderRadius: 16 }} />
          <i className="hm-skel-blk hm-status" style={{ width: '100%', height: 132, borderRadius: 16 }} />
        </div>
      </div>
    </div>
  );
}
