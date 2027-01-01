import React, { createContext, useCallback, useContext, useEffect, useLayoutEffect, useRef, useState } from 'react';

const PagePendingContext = createContext(null);

export function usePagePreparing() {
  return useContext(PagePendingContext) !== null;
}

// 页面声明首屏需要的数据。后续刷新、轮询和用户主动打开的内容由页内处理。
export function usePagePending(pending) {
  const hold = useContext(PagePendingContext);
  useLayoutEffect(() => pending && hold ? hold() : undefined, [hold, pending]);
}

// 接管原本就在挂载时执行的一组加载函数，等各自的成功或失败状态落定。
export function usePageInitialLoads(...loads) {
  const [settled, setSettled] = useState(false);
  usePagePending(!settled);
  useEffect(() => {
    let active = true;
    Promise.allSettled(loads.map((load) => Promise.resolve().then(() => active && load())))
      .then(() => { if (active) setSettled(true); });
    return () => { active = false; };
  }, loads);
}

export default function PagePreparation({ children, rootRef, onReady }) {
  const count = useRef(0);
  const [revision, setRevision] = useState(0);
  const hold = useCallback(() => {
    count.current += 1;
    setRevision((value) => value + 1);
    return () => {
      count.current -= 1;
      setRevision((value) => value + 1);
    };
  }, []);

  useLayoutEffect(() => {
    if (!onReady || count.current) return undefined;
    let frame;
    let cancelled = false;
    let mediaTimer;
    // 给挂载后的初始化 effect 和布局一次提交机会，再检查首屏媒体。
    const check = () => {
      if (cancelled || count.current) return;
      const root = rootRef.current;
      const bounds = root?.getBoundingClientRect();
      const images = Array.from(root?.querySelectorAll('img[src]') || [])
        .filter((img) => {
          const rect = img.getBoundingClientRect();
          return rect.width > 0 && rect.height > 0 &&
            rect.top < Math.min(window.innerHeight, bounds.bottom) && rect.bottom > Math.max(0, bounds.top);
        });
      const media = images.map((img) => {
        // 只提前取首屏图片，列表下方仍保留原有懒加载。
        if (img.loading === 'lazy') img.loading = 'eager';
        return img.decode?.();
      });
      const finish = () => {
        if (cancelled || count.current) return;
        cancelled = true;
        clearTimeout(mediaTimer);
        for (const animation of root?.getAnimations?.({ subtree: true }) || []) {
          if (/^(?:pageIn|fadeIn|fadeUp|hmIn|hmDateSettle)$/.test(animation.animationName)
              && Number.isFinite(animation.effect?.getComputedTiming().endTime)) {
            animation.finish();
          }
        }
        onReady();
      };
      // 破损或慢速图片仍可使用原有占位，避免阻塞整页交接。
      mediaTimer = setTimeout(finish, 800);
      Promise.allSettled([document.fonts?.ready, ...media]).then(finish);
    };
    frame = requestAnimationFrame(() => { frame = requestAnimationFrame(check); });
    return () => {
      cancelled = true;
      cancelAnimationFrame(frame);
      clearTimeout(mediaTimer);
    };
  }, [onReady, rootRef, revision]);

  return (
    <PagePendingContext.Provider value={onReady ? hold : null}>
      {children}
    </PagePendingContext.Provider>
  );
}
