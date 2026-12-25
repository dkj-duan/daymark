import React, { useEffect, useRef, useState } from 'react';
import { App as AntApp, Button, Dropdown, InputNumber, Modal, Slider } from 'antd';
import { FolderOpenOutlined, ScissorOutlined, SendOutlined } from '@ant-design/icons';
import { useDialogEscape } from './useDialogEscape.js';
import { api } from '../../lib/api.js';

const seconds = (ms) => `${(ms / 1000).toFixed(2)} 秒`;
const MIN_CLIP = 100;

export default function RecordingReview({ file, onClose, onOpen, onReveal, onSaved, onSend }) {
  const { message } = AntApp.useApp();
  const player = useRef(null);
  const previewFrame = useRef(0);
  useEffect(() => () => cancelAnimationFrame(previewFrame.current), []);
  const duration = file.duration_ms || 0;
  const [[start, end], setRange] = useState([0, duration]);
  const [saving, setSaving] = useState(false);
  const [failed, setFailed] = useState(false);
  useDialogEscape(true, saving, onClose);
  const valid = end - start >= MIN_CLIP && (start > 0 || end < duration);

  const change = ([a, b]) => {
    if (a < 0 || b > duration || b - a < MIN_CLIP) return;
    cancelAnimationFrame(previewFrame.current);
    const video = player.current;
    if (video?.readyState) {
      video.pause();
      video.currentTime = (a !== start ? a : b) / 1000;
    }
    setRange([a, b]);
  };

  const preview = async () => {
    const video = player.current;
    video.currentTime = start / 1000;
    // timeupdate 在某些 WebView 上每 250 ms 才触发一次，短选段按屏幕刷新检查终点。
    const checkEnd = () => {
      if (video.paused) return;
      if (video.currentTime * 1000 >= end) {
        video.pause();
        video.currentTime = end / 1000;
      } else {
        previewFrame.current = requestAnimationFrame(checkEnd);
      }
    };
    try {
      await video.play();
      cancelAnimationFrame(previewFrame.current);
      checkEnd();
    } catch (e) {
      if (e.name !== 'AbortError') message.error('无法播放，请尝试用系统播放器打开');
    }
  };

  const trim = async () => {
    player.current?.pause();
    setSaving(true);
    try {
      const result = await api('POST', '/api/record/trim', { id: file.id, start_ms: start, end_ms: end });
      message.success('片段已另存，原片保留在录制文件中');
      onSaved(result);
    } catch (e) {
      message.error(e.message || '裁剪失败');
    } finally {
      setSaving(false);
    }
  };

  return (
    <Modal open width={760} title="预览与裁剪" onCancel={onClose} closable={!saving}
      maskClosable={!saving} keyboard={false} footer={null}>
      <div className="rec-review">
        <div className="rec-review-name" title={file.path}>{file.name}</div>
        {failed ? <div role="alert">内置播放器无法打开此录像，请使用系统播放器。</div> :
          <video ref={player} src={`/api/record/file?id=${encodeURIComponent(file.id)}`} controls
            preload="metadata" onError={() => setFailed(true)}
            onPause={() => cancelAnimationFrame(previewFrame.current)} />}
        {duration >= MIN_CLIP && <>
          <Slider range min={0} max={duration} step={1} value={[start, end]} onChange={change}
            allowCross={false} tooltip={{ formatter: seconds }} disabled={saving} />
          <div className="rec-tool-actions">
            {['起点', '终点'].map((label, i) => (
              <div key={label} className="rec-tool-actions">
                <InputNumber aria-label={`${label}秒数`} size="small" value={(i ? end : start) / 1000}
                  min={i ? (start + MIN_CLIP) / 1000 : 0} max={(i ? duration : end - MIN_CLIP) / 1000}
                  step={0.1} precision={3} disabled={saving}
                  onChange={(v) => {
                    if (v == null) return;
                    const ms = Math.round(v * 1000);
                    change(i ? [start, ms] : [ms, end]);
                  }} />
                <Button size="small" disabled={failed || saving} onClick={() => {
                  const ms = Math.round(player.current.currentTime * 1000);
                  change(i ? [start, Math.min(ms, duration)] : [ms, end]);
                }}>当前帧设为{label}</Button>
              </div>
            ))}
            <span className="rec-note">选段 {seconds(end - start)}</span>
          </div>
        </>}
        <div className="rec-tool-actions">
          <Button onClick={onOpen}>系统播放</Button>
          <Button icon={<FolderOpenOutlined />} onClick={onReveal}>定位文件</Button>
          {onSend && file?.path && (
            <Dropdown
              trigger={['click']}
              menu={{
                items: [
                  { key: '#/videos', label: '发往视频工具（压缩 / 剪辑）' },
                  { key: '#/audio', label: '发往音频工具（提音轨）' },
                  { type: 'divider' },
                  { key: '#/upload', label: '上传对象存储' },
                  { key: '#/mshare', label: '手机快传' },
                  { key: '#/lan', label: '局域网互传' },
                ],
                onClick: ({ key }) => onSend(key),
              }}
            >
              <Button icon={<SendOutlined />}>下一步</Button>
            </Dropdown>
          )}
          <Button disabled={failed || saving || !duration} onClick={preview}>预览选段</Button>
          <Button type="primary" loading={saving} disabled={!valid} icon={<ScissorOutlined />}
            onClick={trim}>{saving ? '正在裁剪…' : '另存片段'}</Button>
        </div>
      </div>
    </Modal>
  );
}
