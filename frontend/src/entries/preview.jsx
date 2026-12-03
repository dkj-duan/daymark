/* Quick Look 预览小窗：资源管理器选中文件按空格呼出。
   数据只有一条：GET /api/peek/current（桌面壳按 Space 时写入目标，载荷
   是 file_manager.path_info 形状）。渲染复用文件页的 FmPreview（chrome
   模式关掉底部按钮条——预览窗只要看，操作回资源管理器做）。
   vigil-reshow 事件 = 重新取当前目标（换文件刷新）。 */
import React, { useCallback, useEffect, useState } from 'react';
import { createRoot } from 'react-dom/client';
import { message } from 'antd';
import { LeftOutlined, RightOutlined } from '@ant-design/icons';
import 'antd/dist/reset.css';
import '../styles/scrollbar.css';
import '../styles/motion.css';
import '../styles/files.css';
import '../preview.css';
import FmPreview from '../features/files/FmPreview.jsx';
import ThemeRoot from '../components/ThemeRoot.jsx';
import { startPopupWindowDrag } from '../lib/popupWindow.js';
import { api } from '../lib/api.js';

const fmtSize = (n) => {
  if (n == null) return '';
  if (n < 1024) return `${n} B`;
  if (n < 1024 ** 2) return `${(n / 1024).toFixed(1)} KB`;
  if (n < 1024 ** 3) return `${(n / 1024 ** 2).toFixed(1)} MB`;
  return `${(n / 1024 ** 3).toFixed(2)} GB`;
};

const KIND_LABEL = {
  image: '图片', video: '视频', audio: '音频', pdf: 'PDF',
  text: '文本', markdown: 'Markdown', office: 'Office', table: '表格',
  archive: '压缩包', unknown: '文件',
};

function PreviewApp() {
  const [state, setState] = useState({ loading: true });
  const [idle, setIdle] = useState(false);
  const idleTimer = React.useRef(null);
  const openCurrent = useCallback(async () => {
    if (!state.info?.path) return;
    try {
      await api('POST', '/api/files/open', { path: state.info.path });
      fetch('/api/peek/dismiss?src=open', { method: 'POST' }).catch(() => {});
    } catch (error) {
      message.error(error.message || '无法打开文件');
    }
  }, [state.info]);

  const step = useCallback(async (direction) => {
    try {
      const result = await fetch(`/api/peek/step?dir=${direction}`).then((r) => r.json());
      if (result.ok && !result.edge) setState({ info: result });
    } catch {
      message.error('切换文件失败，请稍后重试');
    }
  }, []);

  const load = useCallback(async () => {
    // 后台刷新（focus / visibilitychange / reshow）绝不能先置 loading：
    // 那会把 FmPreview 整个卸载、数据回来再重挂，滚动位置被拍回顶部
    // （用户实测：预览文本滚到一半，点一下窗口就跳回最顶）。已有内容时
    // 保留旧内容继续显示，新数据到了再换；刷新失败也不炸掉已显示的内容。
    setState((s) => (s.info ? s : { ...s, loading: true }));
    try {
      const d = await fetch('/api/peek/current').then((r) => r.json());
      setState((s) => {
        if (s.info) {
          // 窗口存续期目标不变是常态（点击窗口的 focus 每次都触发一轮）：
          // 同文件连对象身份都不换，下游零重渲染、滚动原样；←/→ 换文件
          // 走 path 变化，key={info.path} 随之变 → 正常重挂、从顶部看新文件
          return !d.ok || (d.path === s.info.path
            && d.position === s.info.position && d.total === s.info.total) ? s : { info: d };
        }
        return d.ok ? { info: d } : { empty: true };
      });
    } catch {
      setState((s) => (s.info ? s : { empty: true }));
    }
  }, []);

  /* 顶栏 2.5s 无操作隐去（界面让位给内容）；动鼠标立即回来 */
  useEffect(() => {
    const wake = () => {
      setIdle(false);
      clearTimeout(idleTimer.current);
      idleTimer.current = setTimeout(() => setIdle(true), 2500);
    };
    wake();
    window.addEventListener('mousemove', wake);
    window.addEventListener('mousedown', wake);
    window.addEventListener('keydown', wake);
    return () => {
      clearTimeout(idleTimer.current);
      window.removeEventListener('mousemove', wake);
      window.removeEventListener('mousedown', wake);
      window.removeEventListener('keydown', wake);
    };
  }, []);

  useEffect(() => {
    load();
    // 启动静默期：开窗瞬间用户往往还按着空格（触发开窗的那一下），键盘
    // 自动连发会在新窗抢到焦点后涌进来——600ms 内的按键一律忽略，不然
    // 「按空格开预览」会被自己的连发立刻关掉（2026-10-25 真机时序：
    // 日志 吞键→show→1s 内 dismiss）
    const bornAt = Date.now();
    // Esc 走 HTTP（fetch 不经过 WebView 输入焦点，是独立通道）；src 标记
    // 供服务端日志区分来源。空格放行：视频/音频的原生播放暂停、文本的
    // 向下翻页都在这里发生（探针 k=space 供日志对账）
    const close = (src) => {
      fetch(`/api/peek/dismiss?src=${src}`, { method: 'POST' }).catch(() => {});
    };
    const onKey = (e) => {
      if (Date.now() - bornAt < 600) return;
      if (e.key === 'Escape') { close('esc'); return; }
      if (e.key === ' ') {
        fetch('/api/peek/note?k=space', { method: 'POST' }).catch(() => {});
        return;                       // 空格放行：媒体播放暂停 / 文本翻页
      }
      const interactive = e.target?.closest?.('button, a, input, textarea, select, [contenteditable="true"]');
      if (e.key === 'Enter' && !interactive) {
        e.preventDefault();
        openCurrent();
        return;
      }
      // Alt+←/→ 始终浏览文件；普通方向键留给 PDF、文本和媒体内容滚动/控制。
      if ((e.altKey || !e.target?.closest?.('.fm-prev-body'))
          && (e.key === 'ArrowLeft' || e.key === 'ArrowRight')) {
        e.preventDefault();
        step(e.key === 'ArrowRight' ? 'next' : 'prev');
      }
    };
    window.addEventListener('keydown', onKey, true);
    window.addEventListener('vigil-reshow', load);
    // WebView2 复用显示时 evaluate_js 派发的 reshow 可能丢包（丢包家族）：
    // 浏览器层的 focus/visibilitychange 是可靠信号——重显即重取当前目标，
    // 换文件显示旧内容的问题一并兜住
    const onWake = () => load();
    const onVis = () => { if (!document.hidden) onWake(); };
    window.addEventListener('focus', onWake);
    document.addEventListener('visibilitychange', onVis);
    return () => {
      window.removeEventListener('keydown', onKey, true);
      window.removeEventListener('vigil-reshow', load);
      window.removeEventListener('focus', onWake);
      document.removeEventListener('visibilitychange', onVis);
    };
  }, [load, openCurrent, step]);

  const info = state.info;
  let body;
  if (state.loading) {
    body = <div className="pk-empty">加载中…</div>;
  } else if (state.empty) {
    body = (
      <div className="pk-empty">
        <div>没有可预览的文件</div>
        <div className="pk-empty-hint">在资源管理器里选中一个文件后按空格</div>
      </div>
    );
  } else {
    body = <FmPreview key={info.path} file={info} large chrome={false} showMeta={false} />;
  }

  return (
    <div className={`pk-root${idle ? ' pk-idle' : ''}`}>
      {/* 顶栏：悬浮渐隐信息条（文件名 + 类型 · 大小 + 键位提示），压在内容上 */}
      <header className="pk-bar" onMouseDown={(event) => startPopupWindowDrag('peek', event)}>
        <span className="pk-name" title={info?.path || ''}>
          {info?.name || '预览'}
        </span>
        {info && (
          <span className="pk-dim">
            {KIND_LABEL[info.kind] || '文件'} · {fmtSize(info.size)}
          </span>
        )}
        {info?.total > 1 && (
          <span className="pk-count" aria-label={`第 ${info.position} 个，共 ${info.total} 个`}>
            {info.position} / {info.total}
          </span>
        )}
        <span className="pk-tip">
          {info?.kind === 'video' || info?.kind === 'audio'
            ? '空格 播放/暂停 · Alt ← → 浏览'
            : 'Alt ← → 浏览 · Enter 打开'}
        </span>
      </header>
      {info?.total > 1 && (
        <>
          <button className="pk-nav pk-nav-prev" type="button" title="上一个文件（Alt+←）"
            aria-label="上一个文件" disabled={info.position <= 1}
            onClick={() => step('prev')}><LeftOutlined /></button>
          <button className="pk-nav pk-nav-next" type="button" title="下一个文件（Alt+→）"
            aria-label="下一个文件" disabled={info.position >= info.total}
            onClick={() => step('next')}><RightOutlined /></button>
        </>
      )}
      {body}
    </div>
  );
}

createRoot(document.getElementById('root')).render(
  <ThemeRoot>
    <PreviewApp />
  </ThemeRoot>,
);
