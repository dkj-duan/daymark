/* Quick Look 预览小窗：资源管理器选中文件按空格呼出。
   数据只有一条：GET /api/peek/current（桌面壳按 Space 时写入目标，载荷
   是 file_manager.path_info 形状）。渲染复用文件页的 FmPreview（chrome
   模式关掉底部按钮条——预览窗只要看，操作回资源管理器做）。
   vigil-reshow 事件 = 重新取当前目标（换文件刷新）。 */
import React, { useCallback, useEffect, useState } from 'react';
import { createRoot } from 'react-dom/client';
import 'antd/dist/reset.css';
import '../styles/scrollbar.css';
import '../styles/files.css';
import '../preview.css';
import FmPreview from '../features/files/FmPreview.jsx';
import ThemeRoot from '../components/ThemeRoot.jsx';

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

  const load = useCallback(async () => {
    setState((s) => ({ ...s, loading: true }));
    try {
      const d = await fetch('/api/peek/current').then((r) => r.json());
      if (!d.ok) setState({ empty: true });
      else setState({ info: d });
    } catch {
      setState({ empty: true });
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
    // 关闭走 HTTP（fetch 不经过 WebView 输入焦点与 pywebview 桥——复用窗
    // 焦点丢失时桥整个失效，HTTP 是独立通道；dismiss 同时是日志探针）
    const close = () => {
      fetch('/api/peek/dismiss', { method: 'POST' }).catch(() => {});
    };
    const onKey = (e) => {
      if (e.key === 'Escape') { close(); return; }
      // 空格在本页只代表「收起」（与顶栏提示一致）：捕获级吃掉——
      // 可滚动区获得焦点后空格是浏览器原生「向下翻页」，会漏进来
      if (e.key === ' ') { e.preventDefault(); e.stopPropagation(); close(); }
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
  }, [load]);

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
    body = <FmPreview key={info.path} file={info} large chrome={false} />;
  }

  return (
    <div className={`pk-root${idle ? ' pk-idle' : ''}`}>
      {/* 顶栏：悬浮渐隐信息条（文件名 + 类型 · 大小 + 键位提示），压在内容上 */}
      <header className="pk-bar">
        <span className="pk-name" title={info?.path || ''}>
          {info?.name || '预览'}
        </span>
        {info && (
          <span className="pk-dim">
            {KIND_LABEL[info.kind] || '文件'} · {fmtSize(info.size)}
          </span>
        )}
        <span className="pk-tip">空格 播放/暂停 · Esc 关闭</span>
      </header>
      {body}
    </div>
  );
}

createRoot(document.getElementById('root')).render(
  <ThemeRoot>
    <PreviewApp />
  </ThemeRoot>,
);
