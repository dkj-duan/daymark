/* 文件库 · 分享链接弹窗：选时效（卡片选择器）→ 生成签名链接 → 一键复制。
   时效透传给后端（后端钳制 1 分钟 ~ 30 天），未来加提取码/限次下载
   只改后端，协议不变。结果区带入场动画；链接只读可全选。 */
import React, { useEffect, useState } from 'react';
import { App as AntApp, Button, Input, Modal, Spin } from 'antd';
import { CheckOutlined, LinkOutlined, ShareAltOutlined } from '@ant-design/icons';
import dayjs from 'dayjs';
import { api } from '../../api.js';

const EXPIRY_OPTIONS = [
  { value: 3600, label: '1 小时', hint: '临时给同事看一眼' },
  { value: 86400, label: '24 小时', hint: '日常默认' },
  { value: 604800, label: '7 天', hint: '长期可用' },
];

export default function ShareModal({ file, onClose }) {
  const { message } = AntApp.useApp();
  const [expires, setExpires] = useState(86400);
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState(null);   // { url, expire_at }
  const [copied, setCopied] = useState(false);

  useEffect(() => {
    if (file) { setExpires(86400); setResult(null); setCopied(false); }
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

  const copy = async () => {
    try {
      await navigator.clipboard.writeText(result.url);
      setCopied(true);
      setTimeout(() => setCopied(false), 1600);
    } catch {
      message.warning('复制失败，请手动选中链接复制');
    }
  };

  return (
    <Modal
      open={!!file}
      title={file ? `分享「${file.name}」` : '分享'}
      width={480}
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
          <div className="fl-share-link">
            <Input
              readOnly
              value={result.url}
              onFocus={(e) => e.target.select()}
            />
            <Button
              type="primary"
              icon={copied ? <CheckOutlined /> : <LinkOutlined />}
              onClick={copy}
            >
              {copied ? '已复制' : '复制'}
            </Button>
          </div>
          <p className="fl-share-hint">
            链接将于 {dayjs(result.expireAt).format('M月D日 HH:mm')} 过期，届时需重新生成。
            在此之前，拿到链接的任何人都可直接下载该文件。
          </p>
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
