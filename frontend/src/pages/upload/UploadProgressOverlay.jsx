/* 全局上传进度浮层：挂载在 App 级（切菜单不丢），订阅全局上传管理器。
   只展示「文件上传 OSS」这一段进度：后端本机接收阶段不显示百分比，
   仅给旋转指示（准备上传…），进入 OSS 转传后圆环从 0% 走到 100%。
   可最小化成右下角悬浮球，状态存在管理器里，切页面后依然保持。
   上传完成/失败/取消的提示也在这里统一弹（浮层常驻，不随页面卸载）。 */
import React, { useEffect, useRef, useState } from 'react';
import { App as AntApp, Button, Progress } from 'antd';
import { MinusOutlined } from '@ant-design/icons';
import {
  cancelUpload, getUploadState, setUploadMinimized, subscribeUpload,
} from './manager.js';
import { fmtBytes } from './constants.jsx';

export default function UploadProgressOverlay() {
  const { message } = AntApp.useApp();
  const [s, setS] = useState(getUploadState());
  const seen = useRef(getUploadState().event?.seq ?? 0);

  useEffect(() => subscribeUpload((st) => {
    setS(st);
    const ev = st.event;
    if (ev && ev.seq > seen.current) {
      seen.current = ev.seq;
      if (ev.type === 'done') message.success('上传完成');
      else if (ev.type === 'error') message.error(`上传失败：${ev.msg || '未知错误'}`);
      else if (ev.type === 'cancelled') message.info('已取消上传');
    }
  }), []);

  if (s.phase === 'idle') return null;

  const sending = s.stage === 'send';

  /* 收起到右下角悬浮球 */
  if (s.minimized) {
    return (
      <button
        type="button"
        className="fl-upl-pill"
        onClick={() => setUploadMinimized(false)}
        title="展开上传进度"
      >
        {sending ? (
          <span className="fl-upl-spin fl-upl-spin-sm" />
        ) : (
          <Progress
            type="circle"
            percent={s.pct}
            size={38}
            strokeWidth={12}
            status="active"
            showInfo={false}
          />
        )}
        <span className="fl-upl-pill-text">
          <span className="fl-upl-pill-name">{s.name}</span>
          <span className="fl-upl-pill-meta">
            {sending ? '准备上传…' : `上传中 ${s.pct}%`}
          </span>
        </span>
      </button>
    );
  }

  return (
    <div className="fl-upl-mask">
      <div className="fl-upl-card">
        <Button
          size="small"
          type="text"
          className="fl-upl-min"
          icon={<MinusOutlined />}
          onClick={() => setUploadMinimized(true)}
        >
          收到角落
        </Button>
        {sending ? (
          <span className="fl-upl-spin" />
        ) : (
          <Progress type="circle" percent={s.pct} size={132} status="active" />
        )}
        <div className="fl-upl-name" title={s.name}>{s.name}</div>
        <div className="fl-upl-size">{fmtBytes(s.size)}</div>
        <div className="fl-upl-stage">{sending ? '准备上传…' : '正在上传到云端'}</div>
        <Button danger type="text" onClick={cancelUpload}>取消上传</Button>
      </div>
    </div>
  );
}
