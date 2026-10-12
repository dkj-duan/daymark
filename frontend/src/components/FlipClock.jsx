/**
 * 翻页时钟（首页日期徽章用）。
 *
 * 做法：每个数字单独成格，值一变就换 key → 该格重挂 → CSS 播一次"翻页"
 * （transform-origin 在上沿，rotateX 从 -88° 落下来，像翻页钟的页片）。
 *
 * 为什么独立成组件：它每秒都要走。挂在 HomePage 里会让整页（轨迹图、提交列表、
 * 待办列表）每秒重渲染一轮；这里自己持有定时器，每秒只重渲染这 6 个格。
 */
import React, { useEffect, useState } from 'react';
import dayjs from 'dayjs';

const pad = (n) => String(n).padStart(2, '0');

function FlipPair({ value }) {
  return (
    <span className="fc-pair">
      {pad(value).split('').map((ch, i) => (
        /* key 里带字符：只有真变了的那一格才重挂、才翻页 */
        <span className="fc-digit" key={`${i}-${ch}`} aria-hidden="true">
          <span className="fc-digit-n">{ch}</span>
        </span>
      ))}
    </span>
  );
}

export default function FlipClock({ className = '' }) {
  const [now, setNow] = useState(() => dayjs());

  useEffect(() => {
    const t = setInterval(() => setNow(dayjs()), 1000);
    return () => clearInterval(t);
  }, []);

  const text = `${pad(now.hour())}:${pad(now.minute())}:${pad(now.second())}`;

  return (
    <div className={`fc${className ? ` ${className}` : ''}`} role="timer" aria-label={`当前时间 ${text}`}>
      <FlipPair value={now.hour()} />
      <span className="fc-colon" aria-hidden="true">:</span>
      <FlipPair value={now.minute()} />
      <span className="fc-colon" aria-hidden="true">:</span>
      <FlipPair value={now.second()} />
    </div>
  );
}
