import React, { useEffect, useRef, useState } from 'react';
import { Button, Slider, Tag } from 'antd';
import { PauseOutlined, PlayCircleOutlined } from '@ant-design/icons';
import WaveSurfer from 'wavesurfer.js';
import TimelinePlugin from 'wavesurfer.js/dist/plugins/timeline.esm.js';
import RegionsPlugin from 'wavesurfer.js/dist/plugins/regions.esm.js';
import { allowUserPath } from '../../lib/util.js';
import { fileUrl, loadWaveform, fmtTime, selKeyOf, SPEED_OPTIONS } from './audioUtils.js';
import WaveOverview from './WaveOverview.jsx';

const SEL_COLOR_KEEP = 'rgba(37, 99, 235, 0.16)';
const SEL_COLOR_CUT = 'rgba(229, 72, 77, 0.20)';
const WAVE_HEIGHT = 128;
const TIMELINE_HEIGHT = 22;

/** 波形编辑器：波形 + 时间轴 + 拖拽选区 + 播放/缩放/音量 */
export default function WaveEditor({ path, selection, onSelection, cutMode, speed = 1, onSpeedChange }) {
  const [playablePath, setPlayablePath] = useState('');
  const url = path && path === playablePath ? new URL(fileUrl(path), window.location.origin).href : '';
  const mediaRef = useRef(null);
  const [wave, setWave] = useState(null);
  useEffect(() => {
    if (!path) return undefined;
    let alive = true;
    allowUserPath(path).then(() => {
      if (alive) setPlayablePath(path);
      if (alive) return loadWaveform(path);
      return null;
    }).then((data) => { if (alive) setWave({ path, data }); })
      .catch(() => { if (alive) setWave({ path, data: null }); });
    return () => { alive = false; };
  }, [path]);
  const envelope = wave?.path === path ? wave.data : null;
  const missing = !!path && wave?.path === path && !envelope;
  const frameRef = useRef(null);
  const holderRef = useRef(null);
  const wsRef = useRef(null);
  const regionsRef = useRef(null);
  const appliedKey = useRef('');
  const cutModeRef = useRef(cutMode);
  cutModeRef.current = cutMode;
  const selRef = useRef(selection);
  selRef.current = selection;
  const onSelRef = useRef(onSelection);
  onSelRef.current = onSelection;
  const loopRef = useRef(false);
  const selColor = () => (cutModeRef.current === 'cut' ? SEL_COLOR_CUT : SEL_COLOR_KEEP);
  const [playing, setPlaying] = useState(false);
  const [loopSel, setLoopSel] = useState(false);
  const [cur, setCur] = useState(0);
  const [duration, setDuration] = useState(0);
  const [volume, setVolume] = useState(1);
  const [zoom, setZoom] = useState(1);
  const [viewport, setViewport] = useState(null);
  const [failed, setFailed] = useState(false);
  const [hasSel, setHasSel] = useState(false);
  const showOverview = !!viewport && duration > 0 && !!envelope && !failed;
  loopRef.current = loopSel;

  useEffect(() => {
    setFailed(false);
    setPlaying(false);
    setCur(0);
    setDuration(0);
    setHasSel(false);
    setViewport(null);
    setZoom(1);
    appliedKey.current = '';
    if (!url || !envelope || !mediaRef.current) return undefined;
    const ws = WaveSurfer.create({
      container: holderRef.current,
      url,
      media: mediaRef.current,
      peaks: [envelope.peaks],
      duration: envelope.duration,
      height: WAVE_HEIGHT,
      hideScrollbar: true,
      waveColor: 'rgba(16, 185, 129, 0.55)',
      progressColor: 'rgba(16, 185, 129, 0.92)',
      cursorColor: '#2563eb',
      cursorWidth: 2,
      normalize: true,
      barWidth: 2,
      barGap: 1,
      barRadius: 2,
    });
    const regions = RegionsPlugin.create();
    ws.registerPlugin(regions);
    ws.registerPlugin(TimelinePlugin.create({
      height: TIMELINE_HEIGHT, style: { fontSize: '11px', color: 'var(--text3)' },
    }));
    wsRef.current = ws;
    regionsRef.current = regions;

    const syncViewport = () => {
      const length = ws.getDuration();
      const width = ws.getWrapper().clientWidth;
      const visible = ws.getWidth();
      if (!length || !visible || width - visible < 2) {
        setViewport(null);
        return;
      }
      const span = length * visible / width;
      const start = Math.max(0, Math.min(length - span, length * ws.getScroll() / width));
      setViewport((prev) => prev?.span === span && prev?.start === start ? prev : { start, span });
    };

    regions.enableDragSelection({ color: SEL_COLOR_KEEP });
    const keepSingle = (r) => {
      regions.getRegions().forEach((other) => { if (other !== r) other.remove(); });
    };
    const subs = [
      regions.on('region-created', (r) => {
        keepSingle(r);
        r.setOptions?.({ color: selColor() });
        appliedKey.current = selKeyOf(r);
        setHasSel(r.end > r.start);
        onSelRef.current({ start: r.start, end: r.end });
      }),
      regions.on('region-updated', (r) => {
        appliedKey.current = selKeyOf(r);
        setHasSel(r.end > r.start);
        onSelRef.current({ start: r.start, end: r.end });
      }),
      regions.on('region-removed', () => {
        appliedKey.current = '';
        setHasSel(false);
        onSelRef.current(null);
      }),
      ws.on('ready', () => {
        setDuration(ws.getDuration());
        setCur(ws.getCurrentTime());
        setPlaying(ws.isPlaying());
        ws.setVolume(volume);
        try { ws.setPlaybackRate(Number(speed) || 1); } catch { /* ignore */ }
      }),
      ws.on('timeupdate', (t) => {
        setCur(t);
        const s = selRef.current;
        if (loopRef.current && s && s.end > s.start && t >= s.end) {
          ws.setTime(s.start);
        }
      }),
      ws.on('play', () => setPlaying(true)),
      ws.on('pause', () => setPlaying(false)),
      ws.on('finish', () => setPlaying(false)),
      ws.on('scroll', syncViewport),
      ws.on('redrawcomplete', syncViewport),
      ws.on('zoom', syncViewport),
      ws.on('error', () => setFailed(true)),
    ];
    return () => {
      subs.forEach((un) => un());
      regions.destroy();
      ws.destroy();
      wsRef.current = null;
      regionsRef.current = null;
    };
  }, [url, envelope]);  // eslint-disable-line react-hooks/exhaustive-deps

  const selKey = selKeyOf(selection);
  useEffect(() => {
    const regions = regionsRef.current;
    if (!regions || !duration) return;
    if (selKey === appliedKey.current) return;
    appliedKey.current = selKey;
    regions.getRegions().forEach((r) => r.remove());
    if (selection && selection.end > selection.start) {
      regions.addRegion({
        start: selection.start, end: selection.end,
        color: selColor(), drag: true, resize: true,
      });
    }
  }, [selKey, duration]);  // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => {
    const regions = regionsRef.current;
    if (!regions) return;
    const color = cutMode === 'cut' ? SEL_COLOR_CUT : SEL_COLOR_KEEP;
    regions.getRegions().forEach((r) => r.setOptions?.({ color }));
  }, [cutMode, selKey, duration]);

  useEffect(() => { wsRef.current?.setVolume?.(volume); }, [volume]);
  useEffect(() => {
    try { wsRef.current?.setPlaybackRate?.(Number(speed) || 1); } catch { /* ignore */ }
  }, [speed]);
  useEffect(() => {
    const ws = wsRef.current;
    const frame = frameRef.current;
    if (!ws || !frame || !duration) return;
    let previousWidth = -1;
    let previousHeight = -1;
    const fitWaveform = () => {
      const width = ws.getWidth();
      const guide = frame.querySelector('.aud-wave-overview');
      const guideSpace = guide ? guide.offsetHeight + (parseFloat(getComputedStyle(frame).rowGap) || 0) : 0;
      const height = Math.min(WAVE_HEIGHT, Math.max(48, Math.floor(frame.clientHeight - guideSpace - TIMELINE_HEIGHT)));
      if (!width || (width === previousWidth && height === previousHeight)) return;
      previousWidth = width;
      previousHeight = height;
      ws.setOptions({ height, minPxPerSec: zoom === 1 ? 0 : width * zoom / duration });
    };
    fitWaveform();
    const resize = new ResizeObserver(fitWaveform);
    resize.observe(frame);
    return () => resize.disconnect();
  }, [zoom, duration, showOverview]);

  useEffect(() => {
    if (!duration) return undefined;
    const onKey = (e) => {
      const tag = (e.target && e.target.tagName) || '';
      if (tag === 'INPUT' || tag === 'TEXTAREA' || e.target?.isContentEditable) return;
      const ws = wsRef.current;
      if (!ws) return;
      if (e.code === 'Space') {
        e.preventDefault();
        ws.playPause();
      } else if (e.key === 'ArrowLeft') {
        e.preventDefault();
        ws.setTime(Math.max(0, ws.getCurrentTime() - (e.shiftKey ? 10 : 2)));
      } else if (e.key === 'ArrowRight') {
        e.preventDefault();
        ws.setTime(Math.min(duration, ws.getCurrentTime() + (e.shiftKey ? 10 : 2)));
      } else if (cutModeRef.current && (e.key === 'i' || e.key === 'I')) {
        e.preventDefault();
        const t = ws.getCurrentTime();
        const end = selRef.current?.end > t ? selRef.current.end : Math.min(duration, t + 5);
        onSelRef.current({ start: Math.max(0, t), end });
      } else if (cutModeRef.current && (e.key === 'o' || e.key === 'O')) {
        e.preventDefault();
        const t = ws.getCurrentTime();
        const start = selRef.current && selRef.current.start < t ? selRef.current.start : Math.max(0, t - 5);
        if (t > start) onSelRef.current({ start, end: t });
      }
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [duration]);

  const togglePlay = () => wsRef.current?.playPause?.();
  const scrollWaveform = (time) => {
    const ws = wsRef.current;
    if (ws && duration) ws.setScroll(time / duration * ws.getWrapper().clientWidth);
  };
  const playSelection = () => {
    const ws = wsRef.current;
    if (!ws || !selection || selection.end <= selection.start) return;
    const end = selection.end;
    ws.setTime(selection.start);
    ws.play();
    const un = ws.on('timeupdate', (t) => {
      if (t >= end) {
        ws.pause();
        un();
      }
    });
  };

  return (
    <div className="card aud-wave-card">
      <div ref={frameRef} className={`aud-wave-frame${showOverview ? ' has-overview' : ''}`}>
        <div className="aud-wave-holder" ref={holderRef}>
          {failed && <div className="aud-wave-failed">波形加载失败：文件可能不存在或无法解码</div>}
          {!url && <div className="aud-wave-failed">正在准备音频…</div>}
          {url && !envelope && !missing && <div className="aud-wave-failed">正在生成波形…</div>}
          {missing && <div className="aud-wave-failed">波形加载失败，可直接试听</div>}
        </div>
        {showOverview && (
          <WaveOverview peaks={envelope.peaks} duration={duration} start={viewport.start}
            span={viewport.span} playhead={cur} onScroll={scrollWaveform} />
        )}
      </div>
      {url && <audio key={url} ref={mediaRef} controls={!envelope || failed}
        hidden={!!envelope && !failed} preload="metadata" src={url} />}
      {envelope && !failed && <div className="aud-wave-ctrl">
        <Button type="primary" shape="circle" icon={playing ? <PauseOutlined /> : <PlayCircleOutlined />}
          onClick={togglePlay} disabled={!duration} title="播放 / 暂停 (Space)" />
        {hasSel && (
          <>
            <Button size="small" icon={<PlayCircleOutlined />} onClick={playSelection}
              title="只播放选区">播放选区</Button>
            <Button size="small" type={loopSel ? 'primary' : 'default'}
              ghost={loopSel}
              onClick={() => setLoopSel((v) => !v)}
              title="循环试听选区">
              循环
            </Button>
          </>
        )}
        <Tag color="blue" className="aud-wave-time">{fmtTime(cur)}</Tag>
        <Tag color="default">{fmtTime(duration)}</Tag>
        <div className="spacer" />
        {onSpeedChange && (
          <div className="aud-speed-pills" role="group" aria-label="播放倍速">
            {SPEED_OPTIONS.map((s) => (
              <button
                key={s}
                type="button"
                className={Math.abs(speed - s) < 0.01 ? 'on' : ''}
                onClick={() => onSpeedChange(s)}
              >
                {s}×
              </button>
            ))}
          </div>
        )}
        <Button size="small" disabled={zoom === 1 || !duration} onClick={() => setZoom((z) => (z <= 1.61 ? 1 : z / 1.6))}
          title="缩小">−</Button>
        <Button size="small" disabled={!duration || zoom >= 256} onClick={() => setZoom((z) => Math.min(256, z * 1.6))}
          title="放大">＋</Button>
        {zoom > 1 && (
          <Button size="small" type="text" onClick={() => setZoom(1)} title="适配宽度">适配</Button>
        )}
        <Slider min={0} max={1} step={0.05} value={volume} style={{ width: 76 }}
          tooltip={{ open: false }} onChange={setVolume} />
      </div>}
      {duration > 0 && (
        <div className="aud-wave-kbd">
          <span>Space 播放/暂停</span>
          <span>←/→ 快退快进</span>
          {cutMode && <span>I / O 标记选区起止 · 拖拽波形框选区间</span>}
        </div>
      )}
    </div>
  );
}
