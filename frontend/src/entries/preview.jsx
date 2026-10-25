/* Quick Look 预览小窗：资源管理器选中文件按空格呼出。
   数据只有一条：GET /api/peek/current（桌面壳按 Space 时写入目标）。
   隐藏复用小窗的 vigil-reshow 事件 = 重新取当前目标（换文件刷新）。 */
import React, { useCallback, useEffect, useState } from 'react';
import { createRoot } from 'react-dom/client';
import '../styles/scrollbar.css';
import '../preview.css';
import Markdown from '../lib/markdown.jsx';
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
  text: '文本', office: 'Office 文档', other: '文件',
};

function Body({ info }) {
  const { kind, url, text, ext, name, size } = info;
  if (kind === 'image') {
    return <div className="pk-stage"><img src={url} alt={name} /></div>;
  }
  if (kind === 'video') {
    return <div className="pk-stage"><video src={url} controls preload="metadata" /></div>;
  }
  if (kind === 'audio') {
    return (
      <div className="pk-stage pk-audio">
        <div className="pk-audio-name">{name}</div>
        <audio src={url} controls autoPlay={false} />
      </div>
    );
  }
  if (kind === 'pdf') {
    return <iframe className="pk-pdf" src={url} title={name} />;
  }
  if (kind === 'text') {
    if (ext === '.md' || ext === '.markdown') {
      return <div className="pk-md"><Markdown text={text || ''} /></div>;
    }
    if (text == null) {
      return (
        <div className="pk-empty">
          <div className="pk-empty-title">{name}</div>
          <div>文本超过 512KB，只显示文件信息</div>
        </div>
      );
    }
    return <pre className="pk-pre">{text}</pre>;
  }
  return (
    <div className="pk-empty">
      <div className="pk-empty-title">{name}</div>
      <div>{KIND_LABEL[kind] || '文件'} · {fmtSize(size)} · 暂不支持预览该格式</div>
      <div className="pk-empty-hint">Esc 关闭预览；到资源管理器双击可打开</div>
    </div>
  );
}

function PreviewApp() {
  const [state, setState] = useState({ loading: true });

  const load = useCallback(async () => {
    setState({ loading: true });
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
    window.addEventListener('vigil-reshow', onReshow);
    const onKey = (e) => {
      if (e.key === 'Escape') window.close();
    };
    window.addEventListener('keydown', onKey);
    return () => {
      window.removeEventListener('vigil-reshow', onReshow);
      window.removeEventListener('keydown', onKey);
    };
  }, [load]);

  let main;
  if (state.loading) main = <div className="pk-empty">加载中…</div>;
  else if (state.empty) {
    main = (
      <div className="pk-empty">
        <div>没有可预览的文件</div>
        <div className="pk-empty-hint">在资源管理器里选中一个文件后按空格</div>
      </div>
    );
  } else main = <Body info={state.info} />;

  return (
    <div className="pk-root">
      <div className="pk-bar">
        <span className="pk-name" title={state.info?.path || ''}>
          {state.info?.name || '预览'}
        </span>
        {state.info && (
          <span className="pk-meta">
            {KIND_LABEL[state.info.kind] || '文件'} · {fmtSize(state.info.size)}
          </span>
        )}
        <span className="pk-tip">空格 收起 · Esc 关闭</span>
      </div>
      <div className="pk-main">{main}</div>
    </div>
  );
}

createRoot(document.getElementById('root')).render(
  <ThemeRoot>
    <PreviewApp />
  </ThemeRoot>,
);
