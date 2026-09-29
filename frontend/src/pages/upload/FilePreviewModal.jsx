/* 文件库 · 在线预览弹窗：按 previewKindOf 的 kind 分派渲染
   （image 直显 / video 播放器 / pdf 内嵌 / text 拉取文本）。
   链接过期或跨域受限时给出降级提示；页脚提供 下载（签名 disposition
   链接）与 打开 两个出口。新预览类型在 constants.jsx 的
   previewKindOf 加判定、这里加一个分支。 */
import React, { useEffect, useState } from 'react';
import { Button, Modal, Spin } from 'antd';
import { DownloadOutlined, ExportOutlined } from '@ant-design/icons';
import { fmtBytes, previewKindOf } from './constants.jsx';

function TextPreview({ url }) {
  const [state, setState] = useState({ loading: true, text: '', error: '' });
  useEffect(() => {
    let alive = true;
    setState({ loading: true, text: '', error: '' });
    fetch(url)
      .then((r) => {
        if (!r.ok) throw new Error(`HTTP ${r.status}`);
        return r.text();
      })
      .then((t) => { if (alive) setState({ loading: false, text: t, error: '' }); })
      .catch((e) => {
        if (alive) setState({ loading: false, text: '', error: e.message || '加载失败' });
      });
    return () => { alive = false; };
  }, [url]);
  if (state.loading) return <div className="fl-preview-loading"><Spin /></div>;
  if (state.error) {
    return (
      <div className="fl-preview-fallback">
        文本内容加载失败（{state.error}）：可能是链接过期或跨域限制，点下方「打开」查看。
      </div>
    );
  }
  return <pre className="fl-preview-text">{state.text}</pre>;
}

function ImagePreview({ url, name }) {
  const [failed, setFailed] = useState(false);
  useEffect(() => { setFailed(false); }, [url]);
  if (failed) {
    return (
      <div className="fl-preview-fallback">
        图片加载失败：可能是链接过期或跨域限制，点下方「打开」查看。
      </div>
    );
  }
  return (
    <div className="fl-preview-center">
      <img src={url} alt={name} onError={() => setFailed(true)} />
    </div>
  );
}

export default function FilePreviewModal({ file, onClose }) {
  const kind = previewKindOf(file);
  return (
    <Modal
      open={!!file}
      title={file ? file.name : ''}
      width={860}
      onCancel={onClose}
      footer={file ? (
        <>
          <span className="fl-preview-meta">{fmtBytes(file.size)}</span>
          <Button icon={<DownloadOutlined />} href={file.download_url || file.url}
            target="_blank">
            下载
          </Button>
          <Button type="primary" icon={<ExportOutlined />} href={file.url} target="_blank">
            打开
          </Button>
        </>
      ) : null}
    >
      {!file ? null : kind === 'image' ? (
        <ImagePreview url={file.url} name={file.name} />
      ) : kind === 'video' ? (
        <video src={file.url} controls autoPlay style={{ width: '100%', borderRadius: 8 }} />
      ) : kind === 'pdf' ? (
        <iframe title={file.name} src={file.url} className="fl-preview-frame" />
      ) : kind === 'text' ? (
        <TextPreview url={file.url} />
      ) : (
        <div className="fl-preview-fallback">
          该文件类型暂不支持在线预览，点下方「打开」在新窗口查看。
        </div>
      )}
    </Modal>
  );
}
