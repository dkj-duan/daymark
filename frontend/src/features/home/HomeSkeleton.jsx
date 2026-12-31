import React from 'react';

/* 与方案 A「冷静行动台」轮廓一致的骨架屏：零跳动、零滚动条 */
export default function HomeSkeleton() {
  return (
    <div className="home-v5 home-v6 hm-skel" aria-hidden="true">
      <div className="hm-skel-row head">
        <i className="hm-skel-blk" style={{ width: 224, height: 52, borderRadius: 16 }} />
        <div className="hm-skel-col">
          <i className="hm-skel-blk" style={{ width: 176, height: 22, borderRadius: 8 }} />
          <i className="hm-skel-blk" style={{ width: 280, height: 14, borderRadius: 6 }} />
        </div>
        <i className="hm-skel-blk" style={{ width: 168, height: 34, borderRadius: 10 }} />
      </div>
      <i className="hm-skel-blk" style={{ width: '100%', height: 48, borderRadius: 14 }} />
      <div className="hm6-body">
        <div className="hm6-col-action">
          <div className="hm6-action-split">
            <i className="hm-skel-blk" style={{ width: '100%', height: 240, borderRadius: 14 }} />
            <i className="hm-skel-blk" style={{ width: '100%', height: 240, borderRadius: 14 }} />
          </div>
          <i className="hm-skel-blk" style={{ width: '100%', flex: '1 1 0', minHeight: 160, borderRadius: 14 }} />
        </div>
        <div className="hm6-col-context">
          <i className="hm-skel-blk" style={{ width: '100%', height: 224, borderRadius: 14 }} />
          <i className="hm-skel-blk" style={{ width: '100%', height: 132, borderRadius: 14 }} />
          <i className="hm-skel-blk" style={{ width: '100%', height: 148, borderRadius: 14 }} />
        </div>
      </div>
    </div>
  );
}
