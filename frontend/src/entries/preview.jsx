/* 空格预览：先显示当前文件，目录顺序独立加载。 */
import React, { useCallback, useEffect, useRef, useState } from 'react';
import { createRoot } from 'react-dom/client';
import { message } from 'antd';
import 'antd/dist/reset.css';
import '../styles/scrollbar.css';
import '../styles/motion.css';
import '../styles/files.css';
import '../styles/markdown.css';
import '../preview.css';
import PreviewFrame from '../features/files/PreviewFrame.jsx';
import ThemeRoot from '../components/ThemeRoot.jsx';
import { startPopupWindowDrag } from '../lib/popupWindow.js';
import { api } from '../lib/api.js';

const dismiss = src => api('POST', '/api/peek/dismiss?src=' + src).catch(() => message.error('无法关闭预览'));

function PreviewApp() {
  const [info, setInfo] = useState(undefined);
  const [expanded, setExpanded] = useState(false);
  const epoch = useRef(0);
  const pending = useRef(0);
  const switching = useRef(false);

  const load = useCallback(async (fast = false) => {
    if (switching.current) return;
    const stamp = ++epoch.current;
    const update = data => {
      if (stamp !== epoch.current) return;
      setInfo(prev => {
        if (!data.ok) return prev || null;
        if (prev?.path === data.path && prev.position === data.position && prev.total === data.total
          && prev.size === data.size && prev.mtime === data.mtime) return prev;
        return data;
      });
    };
    try {
      if (fast) update(await api('GET', '/api/peek/current?fast=1'));
      if (stamp === epoch.current) update(await api('GET', '/api/peek/current'));
    } catch {
      update({ ok: false });
    }
  }, []);

  // 服务端维护当前位置，切换必须串行。按键连发只请求累计偏移，防止乱序回包。
  const step = useCallback(async delta => {
    pending.current = Math.max(-100, Math.min(100, pending.current + delta));
    if (switching.current) return;
    switching.current = true;
    const stamp = ++epoch.current;
    try {
      while (pending.current && stamp === epoch.current) {
        const distance = pending.current;
        pending.current = 0;
        const dir = distance > 0 ? 'next' : 'prev';
        const data = await api('GET', '/api/peek/step?dir=' + dir + '&count=' + Math.abs(distance));
        if (stamp === epoch.current && data.ok && !data.edge) setInfo(data);
      }
    } catch {
      pending.current = 0;
      message.error('切换文件失败，请刷新后重试');
    } finally { switching.current = false; }
  }, []);

  useEffect(() => {
    load(true);
    const wake = () => { if (!document.hidden) load(); };
    const key = e => {
      if (e.defaultPrevented || e.isComposing) return;
      if (e.key === 'Escape' || (e.ctrlKey && e.key.toLowerCase() === 'w')) {
        e.preventDefault();
        dismiss('esc');
      } else if ((e.key === 'ArrowLeft' || e.key === 'ArrowRight')
        && (e.altKey || !e.target.closest?.('.fm-prev-body,input,textarea,select,[contenteditable=true]'))) {
        e.preventDefault();
        step(e.key === 'ArrowLeft' ? -1 : 1);
      }
    };
    window.addEventListener('keydown', key);
    window.addEventListener('vigil-reshow', wake);
    window.addEventListener('focus', wake);
    document.addEventListener('visibilitychange', wake);
    return () => {
      epoch.current++;
      window.removeEventListener('keydown', key);
      window.removeEventListener('vigil-reshow', wake);
      window.removeEventListener('focus', wake);
      document.removeEventListener('visibilitychange', wake);
    };
  }, [step, load]);

  const open = async (file, action) => {
    try {
      await api('POST', '/api/files/' + action, { path: file.path });
      dismiss(action);
    } catch (error) { message.error(error.message || '操作失败'); }
  };
  const copy = async file => {
    try { await navigator.clipboard.writeText(file.path); message.success('已复制路径'); }
    catch { message.error('复制失败，可从文件信息中手动复制路径'); }
  };

  const toggleExpand = useCallback(async () => {
    const fn = window.pywebview?.api?.toggle_feature_expand;
    if (!fn) return;
    try {
      const res = await fn('peek');
      if (res?.ok) setExpanded(Boolean(res.expanded));
    } catch { message.error('切换窗口大小失败'); }
  }, []);

  const canExpand = typeof window !== 'undefined' && Boolean(window.pywebview?.api?.toggle_feature_expand);

  return <div className="pk-root">
    {info ? <PreviewFrame popup file={info} position={info.position} total={info.total}
      onStep={step} onClose={() => dismiss('close')} onRefresh={() => load()}
      onDrag={event => startPopupWindowDrag('peek', event)}
      expanded={expanded} onExpand={canExpand ? toggleExpand : undefined}
      onOpen={file => open(file, 'open')} onReveal={file => open(file, 'reveal')} onCopyPath={copy} />
      : <div className="pv-empty">{info === null ? '没有可预览的文件' : '正在准备预览…'}
        <button type="button" onClick={() => dismiss('close')}>关闭</button>
      </div>}
  </div>;
}

createRoot(document.getElementById('root')).render(<ThemeRoot><PreviewApp /></ThemeRoot>);
