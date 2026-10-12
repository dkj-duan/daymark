import React, { useEffect, useState } from 'react';
import { App as AntApp, Button, Input } from 'antd';
import { ScanOutlined } from '@ant-design/icons';

/* 识别结果窗（pywebview 无边框小窗加载，入口 ocr-panel.html，desktop_ocr_panel
   摆位）。识别文字经 window.pywebview.api.get_result() 取——不塞 URL，识别
   文字可能很长；「复制全部」走 js_api.copy_text → 后端剪贴板（WebView2 的
   clipboard API 权限不可控）；「关闭」/Esc 走 js_api.close()。
   按钮语义（AGENTS.md）：主操作「复制全部」primary 实心、轻操作「关闭」text
   幽灵按钮——与 Tk 兜底面板同款布局。pywebview 不可用时该入口根本不会被打开
   （ocr_tools 自动回退 Tk 面板）；浏览器直开仅供调试（URL ?text= 传文字）。 */

const bridge = () => window.pywebview?.api || null;

async function fetchResult() {
  const a = bridge();
  if (a?.get_result) {
    try {
      const r = await a.get_result();
      return { text: String(r?.text || ''), err: String(r?.err || '') };
    } catch {
      /* 桥不可用：降级 URL 参数 */
    }
  }
  return {
    text: new URLSearchParams(window.location.search).get('text') || '',
    err: '',
  };
}

export default function OcrResultPanel() {
  const { message } = AntApp.useApp();
  const [value, setValue] = useState('');
  const [dim, setDim] = useState(false);   // 空态/失败态占位文字（次级文字色）

  const close = () => {
    const a = bridge();
    if (a?.close) a.close();
    else window.close();
  };

  const copyAll = async () => {
    const a = bridge();
    const text = (value || '').trim();
    try {
      if (a?.copy_text) await a.copy_text(text);
      else await navigator.clipboard.writeText(text);
      message.success('识别文字已复制');
    } catch {
      message.error('复制失败，可在文本区 Ctrl+A / Ctrl+C 手动复制');
    }
  };

  // 取识别结果：桥在就绪后是一次性拉取（pywebviewready 晚于 React 挂载时靠事件补）
  useEffect(() => {
    let alive = true;
    const load = async () => {
      const r = await fetchResult();
      if (!alive) return;
      setValue(r.text || (r.err ? `[识别失败] ${r.err}` : '未识别到文字'));
      setDim(!r.text);
    };
    if (bridge()) load();
    else window.addEventListener('pywebviewready', load, { once: true });
    return () => {
      alive = false;
      window.removeEventListener('pywebviewready', load);
    };
  }, []);

  useEffect(() => {
    const onKey = (e) => { if (e.key === 'Escape') close(); };
    document.addEventListener('keydown', onKey);
    return () => document.removeEventListener('keydown', onKey);
  }, []);

  return (
    <div className="ocrp">
      <div className="ocrp-head">
        <span className="ocrp-ico"><ScanOutlined /></span>
        <span className="ocrp-title">识别文字</span>
        <span className="ocrp-spacer" />
        <Button type="text" size="small" onClick={close}>关闭</Button>
        <Button type="primary" onClick={copyAll}>复制全部</Button>
      </div>
      <div className="ocrp-sep" />
      <div className="ocrp-body">
        <Input.TextArea
          className={`ocrp-ta${dim ? ' dim' : ''}`}
          variant="borderless"
          value={value}
          onChange={(e) => setValue(e.target.value)}
          autoFocus
        />
      </div>
      <div className="ocrp-sep" />
      <div className="ocrp-foot">Ctrl+A 全选 · Ctrl+C 复制所选</div>
    </div>
  );
}
