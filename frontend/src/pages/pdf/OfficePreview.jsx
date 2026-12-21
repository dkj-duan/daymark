import React, { useEffect, useRef, useState } from 'react';
import { Button, Spin } from 'antd';
import { SaveOutlined } from '@ant-design/icons';
import { fileUrl, fmtBytes } from './constants.js';

const MAX_OFFICE_PREVIEW = 30 * 1024 * 1024;

/** 复用项目已装的 docx-preview / pptx-preview，在右舞台直接预览转出的 Word / PPT。 */
export default function OfficePreview({ file, onSave }) {
  const hostRef = useRef(null);
  const [state, setState] = useState({ loading: true, error: '' });
  const ext = String(file?.name || '').toLowerCase().split('.').pop();
  const isDocx = ext === 'docx';
  const isPptx = ext === 'pptx';
  const tooBig = Number(file?.size || 0) > MAX_OFFICE_PREVIEW;

  useEffect(() => {
    if ((!isDocx && !isPptx) || tooBig) return undefined;
    let alive = true;
    const ctrl = new AbortController();
    const host = hostRef.current;
    if (host) host.innerHTML = '';
    setState({ loading: true, error: '' });
    (async () => {
      try {
        const res = await fetch(`${fileUrl(file.path)}&preview=office`, { signal: ctrl.signal });
        if (!res.ok) throw new Error(`读取文件失败（HTTP ${res.status}）`);
        const buf = await res.arrayBuffer();
        if (!alive || !host) return;
        if (isDocx) {
          const { renderAsync } = await import('docx-preview');
          await renderAsync(buf, host, host, {
            className: 'pdfs-docx-doc',
            inWrapper: true,
            ignoreWidth: true,
            ignoreHeight: true,
            breakPages: false,
            ignoreLastRenderedPageBreak: true,
          });
        } else {
          const { init } = await import('pptx-preview');
          const viewer = init(host, {
            width: Math.max(360, host.clientWidth - 20),
            mode: 'list',
          });
          await viewer.preview(buf);
        }
        if (alive) setState({ loading: false, error: '' });
      } catch (e) {
        if (alive && e.name !== 'AbortError') {
          setState({ loading: false, error: e.message || '预览渲染失败' });
        }
      }
    })();
    return () => { alive = false; ctrl.abort(); };
  }, [file.path, isDocx, isPptx, tooBig]);

  if (tooBig || state.error) {
    return (
      <div className="pdfs-idle">
        <div className="t1">{tooBig ? '文件超过 30MB，已跳过页内预览' : `暂无法页内预览：${state.error}`}</div>
        <div className="t2">{file.name} · {fmtBytes(file.size)}</div>
        <Button size="small" type="primary" icon={<SaveOutlined />} onClick={() => onSave(file)}>
          保存到本地查看
        </Button>
      </div>
    );
  }

  return (
    <div className="pdfs-office-wrap">
      <div className="pdfs-office-body pdfs-scroll" ref={hostRef} />
      {state.loading && (
        <div className="pdfs-office-loading">
          <Spin size="small" /> 正在渲染 {isDocx ? 'Word' : 'PPT'} 预览…
        </div>
      )}
    </div>
  );
}
