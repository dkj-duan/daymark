/* Quick Look 预览小窗：资源管理器选中文件按空格呼出。
   数据只有一条：GET /api/peek/current（桌面壳按 Space 时写入目标，载荷
   是 file_manager.path_info 形状）。渲染直接复用文件页的 FmPreview——
   docx/pptx/xlsx/PDF/压缩包/文本/媒体全格式，与文件管理页同一套能力，
   不再各自维护一份。vigil-reshow 事件 = 重新取当前目标（换文件刷新）。 */
import React, { useCallback, useEffect, useState } from 'react';
import { createRoot } from 'react-dom/client';
import 'antd/dist/reset.css';
import '../styles/scrollbar.css';
import '../styles/files.css';
import '../preview.css';
import FmPreview from '../features/files/FmPreview.jsx';
import ThemeRoot from '../components/ThemeRoot.jsx';

function PreviewApp() {
  const [state, setState] = useState({ loading: true });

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

  useEffect(() => {
    load();
    const onReshow = () => load();
    const onKey = (e) => {
      if (e.key === 'Escape') window.close();
    };
    window.addEventListener('vigil-reshow', onReshow);
    window.addEventListener('keydown', onKey);
    return () => {
      window.removeEventListener('vigil-reshow', onReshow);
      window.removeEventListener('keydown', onKey);
    };
  }, [load]);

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
    body = (
      <FmPreview
        key={state.info.path}
        file={state.info}
        large
        onOpen={() => window.close()}
      />
    );
  }
  return <div className="pk-root pk-peek">{body}</div>;
}

createRoot(document.getElementById('root')).render(
  <ThemeRoot>
    <PreviewApp />
  </ThemeRoot>,
);
