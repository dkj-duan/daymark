import React, { useEffect, useState, useCallback } from 'react';
import { MinusOutlined, CloseOutlined } from '@ant-design/icons';
import BrandMark from './BrandMark.jsx';

/* 无边框主窗的自定义标题栏（参考「灵动岛」顶栏）：
   左＝图标 + 「日迹 Daymark」品牌区，中＝拖动空档，右＝最小化/最大化/关闭。
   只在桌面桥就绪时渲染——浏览器模式仍有系统标签栏，不必再画一条。
   拖动与窗口控制走 jsapi（move_main_window / minimize_main / …），
   pywebview 自带 drag-region 在这版是断的，见 jsapi.move_main_window。 */

const MAX_KEY = 'vigil_titlebar_max';

function bridge() {
  return typeof window !== 'undefined' ? window.pywebview?.api : null;
}

/** 标题栏空白处拖窗：与 SshQuick 同款 rAF 合并位移，避免每像素跨一次桥。 */
function useTitlebarDrag() {
  return useCallback((e) => {
    const api = bridge();
    if (!api?.move_main_window || e.button !== 0) return;
    // 按钮/链接自己 stopPropagation；这里只处理空白与品牌区
    if (e.target.closest('button, a, .tt-ctl')) return;
    e.preventDefault();
    let lastX = e.screenX;
    let lastY = e.screenY;
    let dx = 0;
    let dy = 0;
    let raf = 0;
    const flush = () => {
      raf = 0;
      if (dx || dy) { api.move_main_window(dx, dy); dx = 0; dy = 0; }
    };
    const onMove = (ev) => {
      dx += ev.screenX - lastX;
      dy += ev.screenY - lastY;
      lastX = ev.screenX;
      lastY = ev.screenY;
      if (!raf) raf = requestAnimationFrame(flush);
    };
    const onUp = () => {
      if (raf) { cancelAnimationFrame(raf); raf = 0; flush(); }
      window.removeEventListener('mousemove', onMove);
      window.removeEventListener('mouseup', onUp);
    };
    window.addEventListener('mousemove', onMove);
    window.addEventListener('mouseup', onUp);
  }, []);
}

export default function TitleBar({ go }) {
  const [ready, setReady] = useState(false);
  const [maximized, setMaximized] = useState(false);
  const onDragStart = useTitlebarDrag();

  useEffect(() => {
    const check = () => setReady(!!bridge()?.move_main_window);
    check();
    window.addEventListener('pywebviewready', check);
    // 桥可能晚于首帧注入，轮询几拍兜住
    let n = 0;
    const t = setInterval(() => {
      check();
      if (++n >= 20) clearInterval(t);
    }, 250);
    return () => {
      window.removeEventListener('pywebviewready', check);
      clearInterval(t);
    };
  }, []);

  useEffect(() => {
    if (!ready) return undefined;
    const sync = async () => {
      try {
        const r = await bridge()?.main_window_state?.();
        if (r?.ok) setMaximized(!!r.maximized);
      } catch { /* ignore */ }
    };
    sync();
    const onFocus = () => sync();
    window.addEventListener('focus', onFocus);
    return () => window.removeEventListener('focus', onFocus);
  }, [ready]);

  const onMin = useCallback(() => { bridge()?.minimize_main?.(); }, []);
  const onMax = useCallback(async () => {
    try {
      const r = await bridge()?.toggle_max_main?.();
      if (r?.ok) setMaximized(!!r.maximized);
      else {
        // 乐观切换：接口失败时至少图标跟手，下次 focus 会校正
        setMaximized((v) => !v);
      }
    } catch { setMaximized((v) => !v); }
  }, []);
  const onClose = useCallback(() => { bridge()?.close_main?.(); }, []);
  const onBrand = useCallback(() => { go?.('#/'); }, [go]);

  if (!ready) return null;

  return (
    <div
      className="tt-bar"
      onMouseDown={onDragStart}
      onDoubleClick={(e) => {
        if (e.target.closest('button, a, .tt-ctl')) return;
        onMax();
      }}
      role="toolbar"
      aria-label="窗口标题栏"
    >
      <button type="button" className="tt-brand" onClick={onBrand} title="回到首页">
        <BrandMark size={16} />
        <span className="tt-name">
          <span className="tt-cn">日迹</span>
          {/* 收起侧栏时竖线在 64px，完整「日迹 Daymark」会被切断——
              collapsed 下隐藏英文段，品牌完整落在线左侧（见 layout.css） */}
          <span className="tt-en"> Daymark</span>
        </span>
      </button>
      {/* 中缝拖动区：空 span 必须 stretch，否则高度 0 命中不到（SSH 小窗同坑） */}
      <span className="tt-grip" />
      <div className="tt-ctl" onMouseDown={(e) => e.stopPropagation()}>
        <button type="button" className="tt-btn" onClick={onMin} aria-label="最小化" title="最小化">
          <MinusOutlined />
        </button>
        <button
          type="button"
          className="tt-btn"
          onClick={onMax}
          aria-label={maximized ? '还原' : '最大化'}
          title={maximized ? '还原' : '最大化'}
        >
          {maximized ? (
            /* 还原：双层方框 */
            <svg width="10" height="10" viewBox="0 0 10 10" aria-hidden="true">
              <rect x="0.5" y="2.5" width="7" height="7" fill="none" stroke="currentColor" strokeWidth="1" />
              <rect x="2.5" y="0.5" width="7" height="7" fill="var(--card, #fff)" stroke="currentColor" strokeWidth="1" />
            </svg>
          ) : (
            <svg width="10" height="10" viewBox="0 0 10 10" aria-hidden="true">
              <rect x="0.5" y="0.5" width="9" height="9" fill="none" stroke="currentColor" strokeWidth="1" />
            </svg>
          )}
        </button>
        <button type="button" className="tt-btn tt-close" onClick={onClose} aria-label="关闭" title="关闭">
          <CloseOutlined />
        </button>
      </div>
    </div>
  );
}
