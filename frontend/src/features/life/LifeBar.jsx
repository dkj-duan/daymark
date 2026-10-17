/** 一条进度轨：人生页的节奏条、退休卡与首页迷你卡共用这一份实现。
 *
 *  填充右端骑着一枚百分比药丸；药丸位置两端各夹 26px，否则 0% / 100% 时会掉出轨道。
 *  进场动画走 @keyframes（lfGrow / lfRide）而不是 transition——首帧就是最终宽度，
 *  transition 没有「上一个状态」可插值，什么都播不出来。
 */
import React from 'react';
import { fmtPct } from './format.js';
import '../../styles/life-bar.css';

export default function LifeBar({ pct = 0, tone = 'primary', thin = false, showPct = true }) {
  const v = Math.max(0, Math.min(100, Number(pct) || 0));
  return (
    <div className={`lf-bar${thin ? ' thin' : ''} ${tone}`}>
      <i className="lf-bar-fill" style={{ width: `${v}%` }} />
      {showPct ? (
        <b className="lf-bar-pct" style={{ left: `clamp(26px, ${v}%, calc(100% - 26px))` }}>
          {fmtPct(v)}
        </b>
      ) : null}
    </div>
  );
}
