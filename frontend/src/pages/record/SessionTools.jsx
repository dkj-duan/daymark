import React, { useEffect, useState } from 'react';
import { App as AntApp, Button, Modal, Spin } from 'antd';
import { CheckCircleOutlined, InfoCircleOutlined, ReloadOutlined } from '@ant-design/icons';
import { useDialogEscape } from './useDialogEscape.js';
import { api } from '../../lib/api.js';

const SCENES = [
  { label: '教程', fps: 30, quality: 'high', show_click: true, zoom_percent: 150 },
  { label: '会议', fps: 24, quality: 'balanced', show_click: false, zoom_percent: 0 },
  { label: '游戏', fps: 60, quality: 'high', show_click: false, zoom_percent: 0 },
];

export function ScenePresets({ record, onChange, zoomAvailable }) {
  return (
    <div className="rec-seg" role="group" aria-label="场景预设">
      {SCENES.map(({ label, ...fields }) => {
        if (label === '游戏' && record.fps > 60) fields.fps = record.fps;
        if (zoomAvailable === false) fields.zoom_percent = 0;
        const selected = Object.entries(fields).every(([key, value]) => record[key] === value);
        return <button key={label} type="button" className={selected ? 'on' : ''}
          aria-pressed={selected} onClick={() => onChange(fields)}>{label}</button>;
      })}
    </div>
  );
}

export function DeviceCheck({ options }) {
  const [open, setOpen] = useState(false);
  const [checks, setChecks] = useState([]);
  const [busy, setBusy] = useState('');
  const [sample, setSample] = useState(null);
  const [error, setError] = useState('');

  const run = async (kind) => {
    if (busy) return;
    setOpen(true);
    setError('');
    setSample(null);
    setBusy(kind);
    try {
      if (kind === 'check') {
        setChecks([]);
        const result = await api('POST', '/api/record/preflight', options);
        setChecks(result.checks);
      } else {
        const result = await api('POST', '/api/record/audio-test', {
          kind, device: kind === 'mic' ? options.mic_device || '' : '',
        });
        setSample({ ...result, kind });
      }
    } catch (e) {
      setError(e.message || '设备检查失败');
    } finally {
      setBusy('');
    }
  };
  const testing = !!busy && busy !== 'check';
  const close = () => { setOpen(false); setSample(null); };
  useDialogEscape(open, testing, close);
  return (
    <>
      <Button size="small" onClick={() => run('check')}>设备检查与试音</Button>
      <Modal open={open} title="录制前检查" footer={null} onCancel={close}
        closable={!testing} keyboard={false} maskClosable={!testing}>
        <div className="rec-checks">
          {busy === 'check' && <Spin />}
          {checks.map(({ name, ok, detail }) => (
            <div key={name} className="rec-check">
              {ok ? <CheckCircleOutlined aria-label="通过" /> : <InfoCircleOutlined aria-label="需处理" />}
              <strong>{name}</strong><span>{detail}</span>
            </div>
          ))}
          <div className="rec-note">用合成画面测试编码，时长按当前画质估算。
            {options.fps > 60 && '编码速度仅供参考，实际录制还受屏幕刷新率和采集负载影响。'}
            {!options.width && '未确定尺寸时按 1920 × 1080 估算。'}</div>
          <div className="rec-tool-actions">
            <Button icon={<ReloadOutlined />} disabled={!!busy} onClick={() => run('check')}>重新检查</Button>
            {['mic', 'speaker'].filter((k) => options[k]).map((k) => (
              <Button key={k} disabled={!!busy} loading={busy === k} onClick={() => run(k)}>
                {busy === k ? '试录中…' : (k === 'mic' ? '试录麦克风' : '试录扬声器')}
              </Button>
            ))}
          </div>
          <div className="rec-note">{options.mic || options.speaker
            ? '点击试录后采集 3 秒，请说话或播放系统声音。关闭窗口后丢弃样本。'
            : '当前仅录画面。请先勾选麦克风或扬声器再试录。'}</div>
          {sample && <>
            <span>{sample.kind === 'mic' ? '麦克风' : '扬声器'} · {sample.peak_db <= -60
              ? '未检测到明显声音，请检查音量或重试' : `峰值 ${sample.peak_db} dB`}</span>
            <audio controls controlsList="nodownload" src={`data:audio/wav;base64,${sample.wav}`} />
          </>}
          {error && <div role="alert">{error}</div>}
        </div>
      </Modal>
    </>
  );
}

export function MuteButton({ track, refresh }) {
  const { message } = AntApp.useApp();
  const [busy, setBusy] = useState(false);
  const label = track.muted ? '取消静音' : '静音';
  const toggle = async () => {
    setBusy(true);
    try {
      await api('POST', '/api/record/mute', { kind: track.kind, muted: !track.muted });
      await refresh();
    } catch (e) {
      message.error(e.message || '切换静音失败');
    } finally {
      setBusy(false);
    }
  };
  return <Button size="small" loading={busy} disabled={track.state === 'failed'} onClick={toggle}
    aria-label={`${track.kind === 'mic' ? '麦克风' : '扬声器'}${label}`}>{label}</Button>;
}

export function LivePreview({ enabled, frameSize, viewport }) {
  const [jpeg, setJpeg] = useState(null);
  useEffect(() => {
    if (!enabled) { setJpeg(null); return; }
    const controller = new AbortController();
    let timer;
    const poll = async () => {
      let frame = null;
      if (!document.hidden) {
        try {
          frame = (await api('GET', '/api/record/preview', undefined, { signal: controller.signal })).jpeg;
        } catch { /* 预览中断时仍可查看取景框 */ }
      }
      if (controller.signal.aborted) return;
      setJpeg(frame);
      timer = setTimeout(poll, 500);
    };
    poll();
    return () => { controller.abort(); clearTimeout(timer); };
  }, [enabled]);
  const [width, height] = frameSize || [];
  const [left, top, size] = viewport || [0, 0, 1];
  const full = size >= 0.999;
  return (
    <div className="rec-framing">
      <div className="rec-view" style={width && height ? {
        aspectRatio: `${width} / ${height}`, maxWidth: Math.min(248, 150 * width / height),
      } : undefined}>
        {jpeg && <img src={`data:image/jpeg;base64,${jpeg}`} alt="采集画面" />}
        {(!jpeg || !full) && <div className="rec-view-box" style={{
          top: `${top * 100}%`, left: `${left * 100}%`, width: `${size * 100}%`, height: `${size * 100}%`,
        }}>{!jpeg && <span>+</span>}</div>}
      </div>
      <span>{jpeg ? '实时预览' : '取景示意'} · {full ? '全景' : `${(1 / size).toFixed(1)}×`}</span>
    </div>
  );
}
