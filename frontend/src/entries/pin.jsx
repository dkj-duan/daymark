/* WebView2 硬件加速钉图窗：GPU 等比缩放、精确光标锚点、四角等比拉伸、无锯齿 HTML 右键菜单。
 * 刻意不引入 Ant Design 与中文语言包，保证钉图小窗毫秒级冷启动。 */
import React, { useCallback, useEffect, useRef, useState } from 'react';
import { createRoot } from 'react-dom/client';
import {
  applyTheme, getStoredTheme, watchTheme,
  applyPalette, getStoredPalette, watchPalette,
  applyDarkPalette, getStoredDarkPalette, watchDarkPalette,
} from '../lib/util.js';
import '../styles/palettes.css';
import '../styles/scrollbar.css';
import '../styles/pin.css';

function PinIcon({ name }) {
  const p = { width: 13, height: 13, viewBox: '0 0 24 24', fill: 'none', stroke: 'currentColor', strokeWidth: 2, strokeLinecap: 'round', strokeLinejoin: 'round' };
  if (name === 'copy') return <svg {...p}><rect x="9" y="9" width="13" height="13" rx="2" /><path d="M5 15H4a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2v1" /></svg>;
  if (name === 'save') return <svg {...p}><path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4" /><polyline points="7 10 12 15 17 10" /><line x1="12" y1="15" x2="12" y2="3" /></svg>;
  if (name === 'ocr') return <svg {...p}><path d="M3 7V5a2 2 0 0 1 2-2h2" /><path d="M17 3h2a2 2 0 0 1 2 2v2" /><path d="M21 17v2a2 2 0 0 1-2 2h-2" /><path d="M7 21H5a2 2 0 0 1-2-2v-2" /><line x1="7" y1="12" x2="17" y2="12" /></svg>;
  if (name === 'ai') return <svg {...p}><path d="M12 3l2.2 6.8L21 12l-6.8 2.2L12 21l-2.2-6.8L3 12l6.8-2.2z" /></svg>;
  if (name === 'reset') return <svg {...p}><polyline points="15 3 21 3 21 9" /><polyline points="9 21 3 21 3 15" /><line x1="21" y1="3" x2="14" y2="10" /><line x1="3" y1="21" x2="10" y2="14" /></svg>;
  return <svg {...p}><line x1="18" y1="6" x2="6" y2="18" /><line x1="6" y1="6" x2="18" y2="18" /></svg>;
}

const bridge = () => window.pywebview?.api || null;
const ALPHA_OPTIONS = [1, 0.85, 0.7, 0.5, 0.35];

async function waitBridge(timeoutMs = 5000) {
  const end = Date.now() + timeoutMs;
  while (Date.now() < end) {
    const a = bridge();
    if (a?.get_meta) return a;
    await new Promise((r) => setTimeout(r, 40));
  }
  return bridge();
}

function PinApp() {
  const [meta, setMeta] = useState(null);
  const [alpha, setAlpha] = useState(1);
  const [menu, setMenu] = useState(null); // { x, y }
  const [toast, setToast] = useState('');
  const [scalePct, setScalePct] = useState(100);
  const [showHud, setShowHud] = useState(false);

  const hudTimer = useRef(null);
  const toastTimer = useRef(null);
  const dragRef = useRef(null);
  const wheelQueue = useRef({ factor: 1, timer: null, sx: 0, sy: 0 });
  const aspectRef = useRef(1);

  const flashToast = useCallback((text) => {
    setToast(text);
    clearTimeout(toastTimer.current);
    toastTimer.current = setTimeout(() => setToast(''), 1400);
  }, []);

  const flashHud = useCallback((pct) => {
    setScalePct(pct);
    setShowHud(true);
    clearTimeout(hudTimer.current);
    hudTimer.current = setTimeout(() => setShowHud(false), 900);
  }, []);

  useEffect(() => {
    let alive = true;
    waitBridge().then(async (api) => {
      if (!api?.get_meta || !alive) return;
      const m = await api.get_meta();
      if (!alive || !m) return;
      aspectRef.current = (m.natW || 1) / Math.max(1, m.natH || 1);
      setMeta(m);
      setAlpha(m.alpha ?? 1);
    });
    return () => {
      alive = false;
      clearTimeout(hudTimer.current);
      clearTimeout(toastTimer.current);
    };
  }, []);

  const close = useCallback(() => { bridge()?.close?.(); }, []);

  useEffect(() => {
    const onKey = (e) => {
      if (e.key === 'Escape') {
        if (menu) setMenu(null);
        else close();
      } else if (e.ctrlKey && e.key.toLowerCase() === 'c') {
        bridge()?.copy_image?.().then((r) => flashToast(r?.ok ? '已复制图片' : '复制失败'));
      } else if (e.ctrlKey && e.key.toLowerCase() === 's') {
        e.preventDefault();
        bridge()?.save_image?.();
      }
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [menu, close, flashToast]);

  const flushWheel = useCallback(async () => {
    const q = wheelQueue.current;
    q.timer = null;
    const f = q.factor;
    q.factor = 1;
    if (Math.abs(f - 1) < 1e-4) return;
    const res = await bridge()?.zoom_at?.(f, q.sx, q.sy);
    if (res?.ok && res.scale) flashHud(Math.round(res.scale * 100));
  }, [flashHud]);

  const onWheel = useCallback((e) => {
    e.preventDefault();
    if (menu) setMenu(null);
    const dir = e.deltaY < 0 ? 1 : -1;
    if (e.ctrlKey) {
      setAlpha((cur) => {
        const next = Math.round(Math.max(0.25, Math.min(1, cur + dir * 0.08)) * 100) / 100;
        bridge()?.set_alpha?.(next);
        flashToast(`透明度 ${Math.round(next * 100)}%`);
        return next;
      });
      return;
    }
    const q = wheelQueue.current;
    q.factor *= dir > 0 ? 1.12 : 1 / 1.12;
    q.sx = e.screenX;
    q.sy = e.screenY;
    if (!q.timer) q.timer = requestAnimationFrame(flushWheel);
  }, [menu, flushWheel, flashToast]);

  const onPointerDown = async (e, corner = '') => {
    if (e.button !== 0) return;
    if (e.target.closest('.pin-menu')) return;
    if (menu) setMenu(null);
    const api = bridge();
    if (!api?.begin_drag) return;
    const res = await api.begin_drag();
    const [bx, by, bw, bh] = res?.box || [0, 0, window.innerWidth, window.innerHeight];
    dragRef.current = {
      corner, startSX: e.screenX, startSY: e.screenY, bx, by, bw, bh,
      dpr: window.devicePixelRatio || 1,
    };
  };

  useEffect(() => {
    const onMove = (e) => {
      const d = dragRef.current;
      if (!d) return;
      const dx = (e.screenX - d.startSX) * d.dpr;
      const dy = (e.screenY - d.startSY) * d.dpr;
      const api = bridge();
      if (!d.corner) {
        api?.move_to?.(d.bx + dx, d.by + dy);
        return;
      }
      const asp = aspectRef.current;
      let nw = d.bw;
      if (d.corner.includes('e')) nw = d.bw + dx;
      else if (d.corner.includes('w')) nw = d.bw - dx;
      nw = Math.max(48, nw);
      const nh = Math.max(28, nw / asp);
      let nx = d.bx;
      let ny = d.by;
      if (d.corner.includes('w')) nx = d.bx + (d.bw - nw);
      if (d.corner.includes('n')) ny = d.by + (d.bh - nh);
      api?.resize_to?.(nx, ny, nw, nh);
    };
    const onUp = () => { dragRef.current = null; };
    window.addEventListener('pointermove', onMove);
    window.addEventListener('pointerup', onUp);
    window.addEventListener('blur', onUp);
    return () => {
      window.removeEventListener('pointermove', onMove);
      window.removeEventListener('pointerup', onUp);
      window.removeEventListener('blur', onUp);
    };
  }, []);

  const onContextMenu = (e) => {
    e.preventDefault();
    const mw = 232;
    const mh = 232;
    const x = Math.max(6, Math.min(e.clientX, Math.max(6, window.innerWidth - mw - 6)));
    const y = Math.max(6, Math.min(e.clientY, Math.max(6, window.innerHeight - mh - 6)));
    setMenu({ x, y });
  };

  const applyAlpha = (val) => {
    setAlpha(val);
    bridge()?.set_alpha?.(val);
    flashToast(`透明度 ${Math.round(val * 100)}%`);
  };

  const runAction = async (act) => {
    setMenu(null);
    const api = bridge();
    if (act === 'copy') {
      const r = await api?.copy_image?.();
      flashToast(r?.ok ? '已复制图片' : '复制失败');
    } else if (act === 'save') {
      api?.save_image?.();
    } else if (act === 'ocr') {
      api?.run_ocr?.();
      flashToast('正在识别文字…');
    } else if (act === 'ask_ai') {
      api?.ask_ai?.();
      flashToast('已发给 AI 助手…');
    } else if (act === 'reset') {
      await api?.reset_scale?.();
      flashHud(100);
    } else if (act === 'close') {
      close();
    }
  };

  return (
    <div
      className="pin-root"
      onWheel={onWheel}
      onContextMenu={onContextMenu}
      onPointerDown={(e) => onPointerDown(e, '')}
      onDoubleClick={(e) => {
        if (!e.target.closest('.pin-menu')) close();
      }}
    >
      {meta?.dataUrl && (
        <img className="pin-img" src={meta.dataUrl} alt="" draggable={false} />
      )}

      {/* 四角等比缩放热区 */}
      <div className="pin-corner nw" onPointerDown={(e) => { e.stopPropagation(); onPointerDown(e, 'nw'); }} />
      <div className="pin-corner ne" onPointerDown={(e) => { e.stopPropagation(); onPointerDown(e, 'ne'); }} />
      <div className="pin-corner sw" onPointerDown={(e) => { e.stopPropagation(); onPointerDown(e, 'sw'); }} />
      <div className="pin-corner se" onPointerDown={(e) => { e.stopPropagation(); onPointerDown(e, 'se'); }} />

      {(showHud || toast) && (
        <div className="pin-hud">{toast || `${scalePct}%`}</div>
      )}

      {menu && (
        <div
          className="pin-menu"
          style={{ left: menu.x, top: menu.y }}
          onPointerDown={(e) => e.stopPropagation()}
        >
          <button type="button" className="pin-menu-row" onClick={() => runAction('copy')}>
            <PinIcon name="copy" /><span>复制图片</span><kbd>Ctrl+C</kbd>
          </button>
          <button type="button" className="pin-menu-row" onClick={() => runAction('save')}>
            <PinIcon name="save" /><span>另存为 PNG…</span><kbd>Ctrl+S</kbd>
          </button>
          <button type="button" className="pin-menu-row" onClick={() => runAction('ocr')}>
            <PinIcon name="ocr" /><span>OCR 识字</span>
          </button>
          <button type="button" className="pin-menu-row" onClick={() => runAction('ask_ai')}>
            <PinIcon name="ai" /><span>发给 AI 分析</span>
          </button>
          <button type="button" className="pin-menu-row" onClick={() => runAction('reset')}>
            <PinIcon name="reset" /><span>重置 1:1</span>
          </button>
          <div className="pin-menu-sep" />
          <div className="pin-menu-alpha">
            <span>透明度（Ctrl+滚轮）</span>
            <div className="pin-alpha-chips">
              {ALPHA_OPTIONS.map((v) => (
                <button
                  key={v}
                  type="button"
                  className={Math.abs(alpha - v) < 0.04 ? 'on' : ''}
                  onClick={() => applyAlpha(v)}
                >
                  {Math.round(v * 100)}%
                </button>
              ))}
            </div>
          </div>
          <div className="pin-menu-sep" />
          <button type="button" className="pin-menu-row danger" onClick={() => runAction('close')}>
            <PinIcon name="close" /><span>关闭钉图</span><kbd>Esc</kbd>
          </button>
        </div>
      )}
    </div>
  );
}

applyTheme(getStoredTheme(), { persist: false });
applyPalette(getStoredPalette(), { persist: false });
applyDarkPalette(getStoredDarkPalette(), { persist: false });
watchTheme((mode) => applyTheme(mode, { persist: false }));
watchPalette((p) => applyPalette(p, { persist: false }));
watchDarkPalette((dp) => applyDarkPalette(dp, { persist: false }));
createRoot(document.getElementById('root')).render(<PinApp />);
