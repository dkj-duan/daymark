/* 文件库 · 分享链接弹窗：选时效（1小时 / 24小时 / 7天 / 30天）→ 生成签名链接
   → 二维码扫码下载 + 一键复制直链 / Markdown。时效透传后端（1 分钟 ~ 30 天）。 */
import React, { useEffect, useState } from 'react';
import { App as AntApp, Button, Input, Modal, QRCode, Spin } from 'antd';
import { CheckOutlined, CopyOutlined, LinkOutlined, ShareAltOutlined } from '@ant-design/icons';
import dayjs from 'dayjs';
import { api } from '../../lib/api.js';
import { rowType } from './constants.jsx';

const EXPIRY_OPTIONS = [
  { value: 3600, label: '1 小时', hint: '临时给同事看一眼' },
  { value: 86400, label: '24 小时', hint: '日常默认' },
  { value: 604800, label: '7 天', hint: '本周内有效' },
  { value: 2592000, label: '30 天', hint: '最长保留期' },
];

export default function ShareModal({ file, onClose }) {
  const { message } = AntApp.useApp();
  const [expires, setExpires] = useState(86400);
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState(null);
  const [copied, setCopied] = useState(''); // '' | 'url' | 'md'

  useEffect(() => {
    if (file) { setExpires(86400); setResult(null); setCopied(''); }
  }, [file]);

  const generate = async () => {
    if (!file) return;
    setBusy(true);
    try {
      const r = await api('POST', `/api/uploads/${file.id}/share`, { expires });
      setResult({ url: r.url, expireAt: r.expire_at });
    } catch (e) {
      message.error(e.message || '生成分享链接失败');
    } finally {
      setBusy(false);
    }
  };

  const copyText = async (text, kind) => {
    try {
      await navigator.clipboard.writeText(text);
      setCopied(kind);
      setTimeout(() => setCopied(''), 1600);
      message.success(kind === 'md' ? '已复制 Markdown 引用' : '已复制分享链接');
    } catch {
      message.warning('复制失败，请手动选中链接复制');
    }
  };

  const mdSnippet = result && file
    ? (rowType(file) === 'img'
      ? `![${file.name}](${result.url})`
      : `[${file.name}](${result.url})`)
    : '';

  return (
    <Modal
      open={!!file}
      title={file ? `分享「${file.name}」` : '分享'}
      width={500}
      onCancel={onClose}
      footer={result ? (
        <Button type="primary" onClick={onClose}>完成</Button>
      ) : (
        <>
          <Button onClick={onClose}>取消</Button>
          <Button type="primary" icon={<ShareAltOutlined />} loading={busy}
            onClick={generate}>
            生成分享链接
          </Button>
        </>
      )}
    >
      {!file ? null : result ? (
        <div className="fl-share-result">
          <div className="fl-share-ok"><CheckOutlined /> 链接已生成</div>
          <div className="fl-share-qr-row">
            <div className="fl-share-qr-box">
              <QRCode value={result.url} size={112} bordered={false} />
              <span>手机扫码打开</span>
            </div>
            <div className="fl-share-qr-side">
              <div className="fl-share-link">
                <Input
                  readOnly
                  value={result.url}
                  onFocus={(e) => e.target.select()}
                />
              </div>
              <div className="fl-share-acts">
                <Button
                  type="primary"
                  icon={copied === 'url' ? <CheckOutlined /> : <LinkOutlined />}
                  onClick={() => copyText(result.url, 'url')}
                >
                  {copied === 'url' ? '已复制' : '复制直链'}
                </Button>
                <Button
                  icon={copied === 'md' ? <CheckOutlined /> : <CopyOutlined />}
                  onClick={() => copyText(mdSnippet, 'md')}
                >
                  {copied === 'md' ? '已复制' : 'Markdown'}
                </Button>
              </div>
              <p className="fl-share-hint">
                将于 <b>{dayjs(result.expireAt).format('M月D日 HH:mm')}</b> 过期；
                失效前拿到链接的任何人均可直接访问。
              </p>
            </div>
          </div>
        </div>
      ) : (
        <div className="fl-share-body">
          <p className="fl-share-lead">选择链接有效期</p>
          <div className="fl-share-opts" role="radiogroup" aria-label="链接有效期">
            {EXPIRY_OPTIONS.map((o) => (
              <button
                key={o.value}
                type="button"
                role="radio"
                aria-checked={expires === o.value}
                className={`fl-share-opt${expires === o.value ? ' on' : ''}`}
                onClick={() => setExpires(o.value)}
              >
                <span className="fl-share-opt-t">{o.label}</span>
                <span className="fl-share-opt-h">{o.hint}</span>
              </button>
            ))}
          </div>
          {busy && <div className="fl-share-loading"><Spin /></div>}
        </div>
      )}
    </Modal>
  );
}
