/** 每秒（或每分钟）跳一次的「现在」。
 *
 *  只给**显示**用：走秒的时钟、以及把后端给的秒数往前推（只做加减，
 *  不碰任何日历逻辑——日期口径仍在 vigil/life.py 一处）。
 *  每个用到它的组件各自持有一个定时器，页面不会整棵重渲染。
 */
import { useEffect, useState } from 'react';

export function useNow(intervalMs = 1000) {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    const t = setInterval(() => setNow(Date.now()), intervalMs);
    return () => clearInterval(t);
  }, [intervalMs]);
  return now;
}
