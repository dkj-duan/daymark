/* 文件库 · 在线预览弹窗：支持 image / video / audio / pdf / text，
   提供 ← / → 切换上/下一个文件、一键复制链接、下载与新窗口打开。 */
import React, { useEffect, useState } from 'react';
import { App as AntApp, Button, Modal, Spin, Tooltip } from 'antd';
import {
  CheckOutlined, CopyOutlined, DownloadOutlined, ExportOutlined,
  LeftOutlined, RightOutlined, SoundOutlined,
} from '@ant-design/icons';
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

export default function FilePreviewModal({ file, onClose, hasPrev, hasNext, onPrev, onNext }) {
  const { message } = AntApp.useApp();
  const [copied, setCopied] = useState(false);
  const kind = previewKindOf(file);

  useEffect(() => { setCopied(false); }, [file?.id]);

  useEffect(() => {
    if (!file) return undefined;
    const onKey = (e) => {
      if (e.target && ['INPUT', 'TEXTAREA'].includes(e.target.tagName)) return;
      if (e.key === 'ArrowLeft' && hasPrev) { e.preventDefault(); onPrev?.(); }
      if (e.key === 'ArrowRight' && hasNext) { e.preventDefault(); onNext?.(); }
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [file, hasPrev, hasNext, onPrev, onNext]);

  const copyLink = async () => {
    if (!file?.url) return;
    try {
      await navigator.clipboard.writeText(file.url);
      setCopied(true);
      setTimeout(() => setCopied(false), 1600);
      message.success('已复制 24 小时直链');
    } catch {
      message.warning('复制失败');
    }
  };

  return (
    <Modal
      open={!!file}
      title={file ? (
        <div className="fl-preview-head">
          <span className="fl-preview-title" title={file.name}>{file.name}</span>
          {(hasPrev || hasNext) && (
            <span className="fl-preview-nav">
              <Tooltip title="上一个 (←)">
                <Button size="small" icon={<LeftOutlined />} disabled={!hasPrev} onClick={onPrev} />
              </Tooltip>
              <Tooltip title="下一个 (→)">
                <Button size="small" icon={<RightOutlined />} disabled={!hasNext} onClick={onNext} />
              </Tooltip>
            </span>
          )}
        </div>
      ) : ''}
      width={880}
      onCancel={onClose}
      footer={file ? (
        <>
          <span className="fl-preview-meta">{fmtBytes(file.size)}</span>
          <Button icon={copied ? <CheckOutlined /> : <CopyOutlined />} onClick={copyLink}>
            {copied ? '已复制' : '复制链接'}
          </Button>
          <Button icon={<DownloadOutlined />} href={file.download_url || file.url} target="_blank">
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
        <video src={file.url} controls autoPlay style={{ width: '100%', maxHeight: '64vh', borderRadius: 8 }} />
      ) : kind === 'audio' ? (
        <div className="fl-preview-audio">
          <span className="fl-preview-audio-ico"><SoundOutlined /></span>
          <div className="fl-preview-audio-name">{file.name}</div>
          <audio src={file.url} controls autoPlay style={{ width: '100%', maxWidth: 480 }} />
        </div>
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
