import { mediaTaskError, useMediaTaskPoll } from '../hooks/useMediaTaskPoll.js';
import { MEDIA_TOOL_LABELS } from '../features/media/toolLabels.js';
import React, { useEffect, useMemo, useRef, useState } from 'react';
import { App as AntApp, Button, Checkbox, Input, InputNumber, Progress, Radio, Select, Slider, Space, Tag, Tooltip } from 'antd';
import {
  AudioOutlined, BlockOutlined, CheckCircleFilled, ClearOutlined, CloudDownloadOutlined,
  CustomerServiceOutlined, DownloadOutlined, ExclamationCircleFilled, FileAddOutlined,
  FolderOpenOutlined, LoadingOutlined, PauseOutlined, PlayCircleOutlined, SaveOutlined,
  ScissorOutlined, SlidersOutlined, SwapOutlined, UndoOutlined, VideoCameraOutlined,
} from '@ant-design/icons';
import WaveSurfer from 'wavesurfer.js';
import TimelinePlugin from 'wavesurfer.js/dist/plugins/timeline.esm.js';
import RegionsPlugin from 'wavesurfer.js/dist/plugins/regions.esm.js';
import { api } from '../lib/api.js';
import { revealSavedPath } from '../lib/downloads.js';
import PageHead from '../components/PageHead.jsx';
import SegTabs from '../components/SegTabs.jsx';
import { useFfmpeg } from './videos/useFfmpeg.js';
import { useVideoSources } from './videos/useVideoSources.js';
import { stripInParam } from '../features/files/fmShared.jsx';
import '../styles/audio.css';

const baseName = (p) => String(p || '').split(/[\\/]/).pop();
const fileUrl = (p) => `/api/videos/file?path=${encodeURIComponent(p)}`;
const isNcm = (p) => String(p || '').toLowerCase().endsWith('.ncm');
const fmtTime = (s) => {
  const t = Math.max(0, Number(s) || 0);
  const m = Math.floor(t / 60);
  const sec = (t - m * 60).toFixed(3).padStart(6, '0');
  return `${String(m).padStart(2, '0')}:${sec}`;
};
const fmtSize = (n) => {
  if (n == null) return '计算中';
  if (n < 1024 * 1024) return `${(n / 1024).toFixed(0)} KB`;
  return `${(n / 1024 / 1024).toFixed(2)} MB`;
};
const selKeyOf = (s) => (s ? `${Number(s.start).toFixed(3)}-${Number(s.end).toFixed(3)}` : '');

const FORMATS = ['mp3', 'm4a', 'wav', 'opus', 'flac', 'aac'];
const BITRATES = ['320k', '256k', '192k', '128k', '96k'];
const LOSSLESS = new Set(['wav', 'flac']);
const SAMPLE_RATES = [
  { value: 0, label: '保留原采样率' }, { value: 48000, label: '48 kHz' },
  { value: 44100, label: '44.1 kHz' }, { value: 32000, label: '32 kHz' },
  { value: 22050, label: '22.05 kHz' },
];
const EQ_BANDS = ['60Hz', '150Hz', '400Hz', '1kHz', '2.4kHz', '6kHz'];
const EQ_PRESETS = [
  ['普通', [0, 0, 0, 0, 0, 0]],
  ['流行', [-1, 0, 2, 4, 3, 0]],
  ['摇滚', [5, 3, -1, -2, 3, 4]],
  ['古典', [3, 2, 0, 0, 2, 3]],
  ['舞曲', [6, 3, 1, 0, 3, 1]],
  ['民谣', [2, 3, 0, 2, 1, 2]],
  ['说唱', [5, 3, -2, 2, -1, 2]],
  ['爵士乐', [4, 2, -1, 1, 2, 3]],
  ['重低音', [9, 5, 0, -2, -1, 0]],
];

/* ---------- 音频解码 / 波峰提取（转换行信息与合并多轨预览共用，按路径缓存） ---------- */
let sharedCtx = null;
const decodeCache = new Map();

function decodeAudio(path) {
  if (decodeCache.has(path)) return decodeCache.get(path);
  const task = (async () => {
    const res = await fetch(fileUrl(path));
    if (!res.ok) throw new Error(`读取音频失败（HTTP ${res.status}）`);
    const buf = await res.arrayBuffer();
    sharedCtx = sharedCtx || new (window.AudioContext || window.webkitAudioContext)();
    const audio = await sharedCtx.decodeAudioData(buf);
    const ch0 = audio.getChannelData(0);
    const ch1 = audio.numberOfChannels > 1 ? audio.getChannelData(1) : null;
    const COLS = 900;
    const peaks = new Float32Array(COLS * 2);
    const step = Math.max(1, Math.floor(ch0.length / COLS));
    for (let c = 0; c < COLS; c += 1) {
      const head = c * step;
      const tail = Math.min(ch0.length, head + step);
      let lo = 0;
      let hi = 0;
      for (let i = head; i < tail; i += 1) {
        const v = ch1 ? (ch0[i] + ch1[i]) / 2 : ch0[i];
        if (v < lo) lo = v;
        if (v > hi) hi = v;
      }
      peaks[c * 2] = lo;
      peaks[c * 2 + 1] = hi;
    }
    return {
      peaks, duration: audio.duration, sampleRate: audio.sampleRate,
      channels: audio.numberOfChannels,
    };
  })();
  decodeCache.set(path, task);
  task.catch(() => decodeCache.delete(path));
  return task;
}

/* ---------- 波形编辑器：波形 + 时间轴 + 拖拽选区 + 播放/缩放/音量 ----------
   cutMode：'keep'（留中间，选区=蓝色保留区）| 'cut'（留两边，选区=红色待剪区）| null */
const SEL_COLOR_KEEP = 'rgba(37, 99, 235, 0.16)';
const SEL_COLOR_CUT = 'rgba(229, 72, 77, 0.20)';

function WaveEditor({ url, selection, onSelection, cutMode }) {
  const holderRef = useRef(null);
  const wsRef = useRef(null);
  const regionsRef = useRef(null);
  const appliedKey = useRef('');      // regions 里实际的选区指纹（防外部回写循环）
  // 主 effect 只挂一次（依赖 [url]），region 事件里读最新剪切方式经 ref
  const cutModeRef = useRef(cutMode);
  cutModeRef.current = cutMode;
  const selColor = () => (cutModeRef.current === 'cut' ? SEL_COLOR_CUT : SEL_COLOR_KEEP);
  const [playing, setPlaying] = useState(false);
  const [cur, setCur] = useState(0);
  const [duration, setDuration] = useState(0);
  const [volume, setVolume] = useState(1);
  const [zoom, setZoom] = useState(0);
  const [failed, setFailed] = useState(false);
  const [hasSel, setHasSel] = useState(false);

  useEffect(() => {
    setFailed(false);
    setPlaying(false);
    setCur(0);
    setDuration(0);
    setHasSel(false);
    appliedKey.current = '';
    // 还没有可播放地址（.ncm 要先解密）：先不建波形，等地址到了再建
    if (!url) return undefined;
    const ws = WaveSurfer.create({
      container: holderRef.current,
      url,
      height: 96,
      waveColor: 'rgba(16, 185, 129, 0.55)',
      progressColor: 'rgba(16, 185, 129, 0.9)',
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
      height: 22, style: { fontSize: '11px', color: 'var(--text3)' },
    }));
    wsRef.current = ws;
    regionsRef.current = regions;

    // 拖拽框选：任何新选区顶掉旧选区（本页 regions 只承担"选区"一个职责）
    regions.enableDragSelection({ color: 'rgba(37, 99, 235, 0.16)' });
    const keepSingle = (r) => {
      regions.getRegions().forEach((other) => { if (other !== r) other.remove(); });
    };
    const subs = [
      regions.on('region-created', (r) => {
        keepSingle(r);
        r.setOptions?.({ color: selColor() });   // 拖拽出来的新选区立即按当前剪切方式着色
        appliedKey.current = selKeyOf(r);
        setHasSel(r.end > r.start);
        onSelection({ start: r.start, end: r.end });
      }),
      regions.on('region-updated', (r) => {
        appliedKey.current = selKeyOf(r);
        setHasSel(r.end > r.start);
        onSelection({ start: r.start, end: r.end });
      }),
      regions.on('region-removed', () => {
        appliedKey.current = '';
        setHasSel(false);
        onSelection(null);
      }),
      ws.on('ready', () => {
        setDuration(ws.getDuration());
        ws.setVolume(volume);
      }),
      ws.on('timeupdate', (t) => setCur(t)),
      ws.on('play', () => setPlaying(true)),
      ws.on('pause', () => setPlaying(false)),
      ws.on('finish', () => setPlaying(false)),
      ws.on('error', () => setFailed(true)),
    ];
    return () => {
      subs.forEach((un) => un());
      regions.destroy();
      ws.destroy();
      wsRef.current = null;
      regionsRef.current = null;
    };
  }, [url]);  // eslint-disable-line react-hooks/exhaustive-deps

  /* 外部（数值输入）改选区：region 事件已回写同指纹时跳过，避免打断拖拽 */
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

  /* 剪切方式切换：已有选区立即换色（蓝=保留 / 红=待剪），给出即时反馈 */
  useEffect(() => {
    const regions = regionsRef.current;
    if (!regions) return;
    const color = cutMode === 'cut' ? SEL_COLOR_CUT : SEL_COLOR_KEEP;
    regions.getRegions().forEach((r) => r.setOptions?.({ color }));
  }, [cutMode, selKey, duration]);

  useEffect(() => { wsRef.current?.setVolume?.(volume); }, [volume]);
  useEffect(() => {
    const ws = wsRef.current;
    if (!ws || !duration) return;
    ws.zoom(zoom > 0 ? zoom : (holderRef.current?.clientWidth || 800) / duration);
  }, [zoom, duration]);

  const togglePlay = () => wsRef.current?.playPause?.();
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
      {/* 波形容器常驻 DOM：ref 一旦被卸载，之后换个地址重建波形就找不到容器了 */}
      <div className="aud-wave-holder" ref={holderRef}>
        {failed && <div className="aud-wave-failed">波形加载失败：文件可能不存在或无法解码</div>}
        {!url && <div className="aud-wave-failed">正在解密音频…</div>}
      </div>
      <div className="aud-wave-ctrl">
        <Button type="primary" shape="circle" icon={playing ? <PauseOutlined /> : <PlayCircleOutlined />}
          onClick={togglePlay} disabled={!duration} />
        {hasSel && (
          <Button size="small" icon={<PlayCircleOutlined />} onClick={playSelection}
            title="只播放选区">播放选区</Button>
        )}
        <Tag color="blue" className="aud-wave-time">{fmtTime(cur)}</Tag>
        <Tag color="default">{fmtTime(duration)}</Tag>
        <div className="spacer" />
        <span className="aud-param-label">缩放</span>
        <Button size="small" onClick={() => setZoom((z) => Math.max(0, Math.round(z / 1.6)))}
          title="缩小">−</Button>
        <Button size="small" onClick={() => setZoom((z) => Math.max(24, (z || 24) * 1.6))}
          title="放大">＋</Button>
        {zoom > 0 && (
          <Button size="small" type="text" onClick={() => setZoom(0)} title="适配宽度">适配</Button>
        )}
        <span className="aud-param-label">音量</span>
        <Slider min={0} max={1} step={0.05} value={volume} style={{ width: 90 }}
          tooltip={{ open: false }} onChange={setVolume} />
      </div>
    </div>
  );
}

/* ---------- 结果卡：mini 波形试听 + 下载 ---------- */
function ResultCard({ item, message, savedDir }) {
  const holderRef = useRef(null);
  const wsRef = useRef(null);
  const [playing, setPlaying] = useState(false);
  const [ready, setReady] = useState(false);
  const [saving, setSaving] = useState(false);
  const [savedPath, setSavedPath] = useState('');

  useEffect(() => {
    const ws = WaveSurfer.create({
      container: holderRef.current,
      url: fileUrl(item.path),
      height: 56,
      waveColor: 'rgba(16, 185, 129, 0.55)',
      progressColor: 'rgba(16, 185, 129, 0.9)',
      cursorColor: '#2563eb',
      normalize: true,
      barWidth: 2, barGap: 1, barRadius: 2,
    });
    wsRef.current = ws;
    const subs = [
      ws.on('ready', () => setReady(true)),
      ws.on('play', () => setPlaying(true)),
      ws.on('pause', () => setPlaying(false)),
      ws.on('finish', () => setPlaying(false)),
    ];
    return () => { subs.forEach((un) => un()); ws.destroy(); };
  }, [item.path]);

  /* 处理与保存分离：临时结果只在预览，点「保存」才写入数据目录 */
  const save = async () => {
    setSaving(true);
    try {
      const d = await api('POST', '/api/audio/save', { items: [item] });
      setSavedPath(d.saved?.[0]?.path || '');
      message.success(`已保存 → ${d.path}`);
      await revealSavedPath(d.saved[0]?.path || d.path, message);
    } catch (e) {
      message.error(e.message || '保存失败');
    } finally {
      setSaving(false);
    }
  };

  const openSaved = async () => {
    const apiObj = window.pywebview?.api;
    if (apiObj?.open_path && savedPath) await apiObj.open_path(savedPath);
    else if (savedPath) message.info(`已保存：${savedPath}`);
  };

  return (
    <div className="aud-result-card">
      <div className="aud-result-top">
        <span className="name" title={item.name}>{item.name}</span>
        <Space size={2}>
          <Button size="small" type="text" icon={playing ? <PauseOutlined /> : <PlayCircleOutlined />}
            disabled={!ready} onClick={() => wsRef.current?.playPause()} title="试听" />
          {savedPath ? (
            <Tooltip title={savedPath}>
              <Button size="small" type="text" icon={<FolderOpenOutlined />}
                onClick={openSaved} title="打开已保存文件">已保存</Button>
            </Tooltip>
          ) : (
            <Button size="small" type="text" icon={<SaveOutlined />} loading={saving}
              onClick={save} title={savedDir ? `保存到 ${savedDir}` : '保存到数据目录'}>保存</Button>
          )}
        </Space>
      </div>
      <div ref={holderRef} className="aud-result-wave" />
    </div>
  );
}

/* ---------- 合并页：多轨时间线（波形块可横向拖动，重叠 = 混音） ---------- */
const MERGE_ROW_H = 72;
const MERGE_PAD = 6;
const MERGE_SNAP_PX = 8;

function MergeTimeline({ tracks, onMoveTrack }) {
  const canvasRef = useRef(null);
  const dragRef = useRef(null);     // {idx, grabOffset, baseTotal, frozenTotal}
  const geomRef = useRef({ width: 600, total: 0.001, frozen: null });
  // 指针事件处理器读 ref：监听器只挂一次，拖动帧不重挂（tracks/onMoveTrack 最新值经 ref 取）
  const tracksRef = useRef(tracks);
  tracksRef.current = tracks;
  const moveRef = useRef(onMoveTrack);
  moveRef.current = onMoveTrack;
  // draw 同理必须走 ref：监听器捕获的首帧 draw 闭包里 tracks 是空数组，
  // 直接调用会把画布擦回空白（拖动后"没数据"的根因）
  const drawRef = useRef(null);
  const total = useMemo(
    () => Math.max(0.001, ...tracks.map((t) => (t.start || 0) + (t.duration || 0))),
    [tracks]);

  const draw = () => {
    const canvas = canvasRef.current;
    if (!canvas) return;
    const dpr = window.devicePixelRatio || 1;
    const width = canvas.clientWidth || 600;
    const scale = geomRef.current.frozen || geomRef.current.total;
    const height = Math.max(1, tracks.length) * MERGE_ROW_H + 26;
    if (canvas.width !== Math.round(width * dpr)
        || canvas.height !== Math.round(height * dpr)) {
      canvas.width = Math.round(width * dpr);
      canvas.height = Math.round(height * dpr);
      canvas.style.height = `${height}px`;
    }
    const ctx = canvas.getContext('2d');
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.clearRect(0, 0, width, height);
    const x = (t) => (t / scale) * (width - MERGE_PAD * 2) + MERGE_PAD;
    geomRef.current.width = width;

    const drag = dragRef.current;
    tracks.forEach((t, i) => {
      const dragging = drag && drag.idx === i;
      ctx.fillStyle = dragging
        ? 'rgba(37, 99, 235, 0.14)'
        : i % 2 ? 'rgba(128,128,128,0.05)' : 'rgba(128,128,128,0.09)';
      ctx.fillRect(MERGE_PAD, i * MERGE_ROW_H + 3, width - MERGE_PAD * 2, MERGE_ROW_H - 6);
    });
    tracks.forEach((t, i) => {
      if (!t.peaks || !t.duration) return;
      const top = i * MERGE_ROW_H + 8;
      const h = MERGE_ROW_H - 16;
      const mid = top + h / 2;
      const dragging = drag && drag.idx === i;
      ctx.fillStyle = dragging ? 'rgba(37, 99, 235, 0.85)' : 'rgba(16, 185, 129, 0.75)';
      const cols = t.peaks.length / 2;
      const x0 = x(t.start);
      const x1 = Math.min(width - 1, x(t.start + t.duration));
      for (let px = 0; px < x1 - x0; px += 1) {
        const c = Math.min(cols - 1, Math.floor((px / (x1 - x0)) * cols));
        const lo = t.peaks[c * 2] || 0;
        const hi = t.peaks[c * 2 + 1] || 0;
        ctx.fillRect(x0 + px, mid - hi * (h / 2), 1,
          Math.max(1, (hi - lo) * (h / 2)));
      }
    });
    // 拖动中：起始位置参考线 + 时间气泡
    if (drag) {
      const t = tracks[drag.idx];
      if (t) {
        const gx = x(t.start || 0);
        ctx.fillStyle = 'rgba(37, 99, 235, 0.5)';
        ctx.fillRect(gx, 0, 1, height);
        const label = fmtTime(t.start || 0);
        ctx.font = '12px system-ui';
        const tw = ctx.measureText(label).width + 12;
        const bx = Math.min(width - tw - 2, Math.max(2, gx + 6));
        ctx.fillStyle = 'rgba(37, 99, 235, 0.92)';
        ctx.fillRect(bx, 4, tw, 18);
        ctx.fillStyle = '#fff';
        ctx.fillText(label, bx + 6, 17);
      }
    }
    // 时间刻度
    ctx.fillStyle = 'rgba(128,128,128,0.9)';
    ctx.font = '11px system-ui';
    const secStep = scale > 300 ? 60 : scale > 60 ? 10 : 5;
    for (let t = 0; t <= scale; t += secStep) {
      const px = x(t);
      ctx.fillRect(px, height - 16, 1, 6);
      ctx.fillText(fmtTime(t).replace(/^00:/, ''), px + 2, height - 4);
    }
  };
  drawRef.current = draw;

  useEffect(() => {
    geomRef.current.total = total;
    if (!dragRef.current) geomRef.current.frozen = null;
    draw();
  }, [tracks, total]);  // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas) return undefined;
    const pxToTime = (px, scale) => {
      const width = geomRef.current.width;
      return ((px - MERGE_PAD) / Math.max(1, width - MERGE_PAD * 2)) * scale;
    };
    const timeToPx = (t, scale) => {
      const width = geomRef.current.width;
      return (t / scale) * (width - MERGE_PAD * 2) + MERGE_PAD;
    };
    const snap = (value, idx, scale) => {
      // 吸附到 0 与其它轨的头/尾，MERGE_SNAP_PX 内生效
      const width = geomRef.current.width;
      const threshold = (MERGE_SNAP_PX / Math.max(1, width - MERGE_PAD * 2)) * scale;
      let best = value;
      let bestD = threshold;
      const cands = [0];
      tracksRef.current.forEach((t, i) => {
        if (i === idx) return;
        cands.push(t.start || 0, (t.start || 0) + (t.duration || 0));
      });
      for (const cand of cands) {
        const d = Math.abs(value - cand);
        if (d < bestD) {
          bestD = d;
          best = cand;
        }
      }
      return Math.max(0, best);
    };

    const onPointerDown = (e) => {
      const rect = canvas.getBoundingClientRect();
      const px = e.clientX - rect.left;
      const py = e.clientY - rect.top;
      const idx = Math.floor(py / MERGE_ROW_H);
      const t = tracksRef.current[idx];
      if (!t || !t.duration) return;
      const scale = geomRef.current.frozen || geomRef.current.total;
      const x0 = timeToPx(t.start || 0, scale);
      const x1 = timeToPx((t.start || 0) + t.duration, scale);
      if (px < x0 - 5 || px > x1 + 5) return;   // 只认抓在波形块上
      dragRef.current = {
        idx,
        grabOffset: pxToTime(px, scale) - (t.start || 0),
        baseTotal: geomRef.current.total,
        frozenTotal: geomRef.current.total,
      };
      canvas.setPointerCapture(e.pointerId);
      e.preventDefault();
    };

    const onPointerMove = (e) => {
      const drag = dragRef.current;
      const rect = canvas.getBoundingClientRect();
      const px = e.clientX - rect.left;
      if (!drag) {
        // 悬停提示：抓在波形块上才显示拖动光标
        const py = e.clientY - rect.top;
        const idx = Math.floor(py / MERGE_ROW_H);
        const t = tracksRef.current[idx];
        if (t && t.duration) {
          const scale = geomRef.current.frozen || geomRef.current.total;
          const inside = px >= timeToPx(t.start || 0, scale) - 5
            && px <= timeToPx((t.start || 0) + t.duration, scale) + 5;
          canvas.style.cursor = inside ? 'ew-resize' : 'default';
        } else {
          canvas.style.cursor = 'default';
        }
        return;
      }
      const t = tracksRef.current[drag.idx];
      if (!t) return;
      const raw = Math.max(0, pxToTime(px, drag.frozenTotal) - drag.grabOffset);
      const next = Math.round(snap(raw, drag.idx, drag.frozenTotal) * 1000) / 1000;
      // 拖出右侧时按需扩展冻结标尺，松手后重新适配
      drag.frozenTotal = Math.max(drag.baseTotal, next + (t.duration || 0) + 0.5);
      if (Math.abs(next - (t.start || 0)) < 0.0005) return;
      moveRef.current(t.path, next);
      drawRef.current?.();
    };

    const onPointerUp = (e) => {
      if (dragRef.current) {
        dragRef.current = null;
        geomRef.current.frozen = null;
        drawRef.current?.();
        try { canvas.releasePointerCapture(e.pointerId); } catch { /* ignore */ }
      }
    };

    canvas.addEventListener('pointerdown', onPointerDown);
    canvas.addEventListener('pointermove', onPointerMove);
    canvas.addEventListener('pointerup', onPointerUp);
    canvas.addEventListener('pointercancel', onPointerUp);
    return () => {
      canvas.removeEventListener('pointerdown', onPointerDown);
      canvas.removeEventListener('pointermove', onPointerMove);
      canvas.removeEventListener('pointerup', onPointerUp);
      canvas.removeEventListener('pointercancel', onPointerUp);
    };
  }, []);  // 指针事件只挂一次；tracks/onMoveTrack 经 ref 取最新

  return <canvas ref={canvasRef} className="aud-merge-canvas" />;
}

/* ---------- 页面 ---------- */
const TABS = [
  { key: 'edit', icon: <ScissorOutlined /> },
  { key: 'convert', icon: <SwapOutlined /> },
  { key: 'merge', icon: <BlockOutlined /> },
  { key: 'separate', icon: <CustomerServiceOutlined /> },
  { key: 'denoise', icon: <SlidersOutlined /> },
].map((tab) => ({ ...tab, label: MEDIA_TOOL_LABELS.audio[tab.key] }));
const SINGLE_TABS = ['edit', 'separate', 'denoise'];

export default function AudioPage({ initialIns }) {
  const { message, modal } = AntApp.useApp();
  const { ffmpeg, installing, installFfmpeg, pickFfmpegLocal } = useFfmpeg({ message, modal });
  const {
    srcs, setSrcs, activeIdx, setActiveIdx, dragOver, setDragOver,
    addPaths, importDroppedFile, onFiles, pickFiles, inputRef,
  } = useVideoSources({ message, setResults: () => {} });

  /* 文件管理「发去音频处理」交棒：?in=<路径>（可多条，多选发送）→ 直接进源列表
     （addPaths 自带白名单登记与按路径去重，和拖放/对话框同一条入列链） */
  useEffect(() => {
    if (!initialIns || !initialIns.length) return undefined;
    addPaths(initialIns);
    stripInParam();
    return undefined;
  }, [initialIns]);  // eslint-disable-line react-hooks/exhaustive-deps

  /* 从视频提取音频：全程留在本页，提取产物作为新的源直接可处理（不落用户输出目录） */
  const videoInputRef = useRef(null);
  const [extracting, setExtracting] = useState(false);

  const [tab, setTab] = useState('edit');
  const [running, setRunning] = useState(false);
  const [percent, setPercent] = useState(0);
  const [results, setResults] = useState(null);
  const [busyLabel, setBusyLabel] = useState('处理中');

  // 编辑
  const [sel, setSel] = useState(null);
  const [keep, setKeep] = useState('middle');
  const [gain, setGain] = useState(0);
  const [gains, setGains] = useState([0, 0, 0, 0, 0, 0]);
  const [eqPreset, setEqPreset] = useState('普通');
  const [fmt, setFmt] = useState('mp3');
  const [bitrate, setBitrate] = useState('192k');

  // 转换 / 合并
  const [convTargets, setConvTargets] = useState({});
  const [convInfo, setConvInfo] = useState({});
  const [starts, setStarts] = useState({});
  const [tracks, setTracks] = useState([]);

  // 降噪 / 分离
  const [dnStrength, setDnStrength] = useState(24);
  const [dnRumble, setDnRumble] = useState(true);
  const [sepMode, setSepMode] = useState('both');
  // 分离方式：model = 本地 AI 源分离（真的拆人声/伴奏）；phase = 快速相位抵消兜底
  const [sepMethod, setSepMethod] = useState('model');
  const [sepModel, setSepModel] = useState({ installed: false, engine: true, size: 0, download: {} });
  const [sepDlBusy, setSepDlBusy] = useState(false);

  // 分离模型状态：装没装、引擎在不在、下载到哪
  useEffect(() => {
    let alive = true;
    api('GET', '/api/audio/separate/status')
      .then((d) => { if (alive) setSepModel(d || {}); })
      .catch(() => { /* 状态拿不到不挡页面 */ });
    return () => { alive = false; };
  }, []);

  // 分离模型状态轮询。**不能只看"点下载那次的返回快照"**——那是进程级状态，
  // 可能还停在上一轮的 idle，据此决定要不要轮询就会整个不轮询（用户点了下载
  // 看不到进度，后台却在下）。所以：开着分离页签就定期看，下载中再加密。
  useEffect(() => {
    const downloading = sepModel.download?.status === 'downloading';
    if (!downloading && tab !== 'separate') return undefined;
    const t = setInterval(() => {
      api('GET', '/api/audio/separate/status')
        .then((d) => setSepModel(d || {}))
        .catch(() => { /* 轮询失败下次再说 */ });
    }, downloading ? 1000 : 2000);
    return () => clearInterval(t);
  }, [sepModel.download?.status, sepModel.installed, tab]);

  const downloadSepModel = async () => {
    setSepDlBusy(true);
    try {
      const d = await api('POST', '/api/audio/separate/download', {});
      if (d?.download) setSepModel((prev) => ({ ...prev, ...d }));
      message.success(d?.message || '开始下载分离模型…');
    } catch (e) {
      message.error(e.message || '下载失败');
    } finally {
      setSepDlBusy(false);
    }
  };

  // 合并轨试听（共享一个 Audio，切轨即停上一轨）
  const [playingTrack, setPlayingTrack] = useState('');
  const trackAudioRef = useRef(null);
  const toggleTrackPlay = (path) => {
    if (playingTrack === path) {
      trackAudioRef.current?.pause();
      setPlayingTrack('');
      return;
    }
    if (!trackAudioRef.current) trackAudioRef.current = new Audio();
    const el = trackAudioRef.current;
    el.pause();
    el.src = fileUrl(convInfo[path]?.playPath || path);
    el.onended = () => setPlayingTrack('');
    el.play().catch(() => message.warning('试听失败：文件无法解码'));
    setPlayingTrack(path);
  };
  useEffect(() => () => { trackAudioRef.current?.pause(); }, []);

  // 输出目录（与视频/图片处理统一）：localStorage 记忆 + 设置域持久化 + 默认数据目录
  const [targetDir, setTargetDir] = useState('');
  const [dataDir, setDataDir] = useState('');

  const ffmpegReady = !!ffmpeg?.available;
  const active = srcs[activeIdx] || '';
  // .ncm 浏览器解不了：波形要等后端解密出可播放地址再挂
  const activeWavePath = convInfo[active]?.playPath || (isNcm(active) ? '' : active);

  useEffect(() => {
    const remembered = (() => {
      try { return localStorage.getItem('vigil_audio_outdir') || ''; } catch { return ''; }
    })();
    if (remembered) setTargetDir(remembered);
    api('GET', '/api/settings')
      .then((d) => {
        const saved = d?.audio?.output_dir;
        if (saved && !remembered) setTargetDir(saved);
        return api('GET', '/api/data-dir');
      })
      .then((dd) => {
        const base = dd?.data_dir || '';
        if (base) {
          setDataDir(base);
          setTargetDir((prev) => prev || `${base}/audio`);
        }
      })
      .catch(() => { /* 稍后手动填 */ });
  }, []);

  useEffect(() => {
    const dir = (targetDir || '').trim();
    if (!dir) return undefined;
    try { localStorage.setItem('vigil_audio_outdir', dir); } catch { /* ignore */ }
    const t = setTimeout(() => {
      api('POST', '/api/settings', { audio: { output_dir: dir } }).catch(() => { /* ignore */ });
    }, 400);
    return () => clearTimeout(t);
  }, [targetDir]);

  const pickOutDir = async () => {
    const apiObj = window.pywebview?.api;
    if (apiObj?.pick_folder) {
      // 文件夹对话框从当前输出目录开始，而不是上次访问的位置
      const dir = await apiObj.pick_folder(targetDir || '');
      if (dir) setTargetDir(dir);
      return;
    }
    message.info('浏览器模式请粘贴输出目录绝对路径');
  };

  /* 源信息（转换行：时长/大小/采样率） */
  useEffect(() => {
    let alive = true;
    (async () => {
      for (const p of srcs) {
        if (convInfo[p]) continue;   // eslint-disable-line no-await-in-loop
        try {
          const meta = await api('POST', '/api/audio/probe', { src: p });
          // .ncm 浏览器解不了：波形/试听走后端解密后的文件
          const playPath = meta.play_path || p;
          const dec = await decodeAudio(playPath).catch(() => null);
          if (!alive) return;
          setConvInfo((prev) => ({
            ...prev,
            [p]: {
              duration: meta.duration || dec?.duration || 0,
              size: meta.size, sampleRate: dec?.sampleRate,
              playPath,
            },
          }));
        } catch { /* 单个失败不拖垮整页 */ }
      }
    })();
    return () => { alive = false; };
  }, [srcs]);  // eslint-disable-line react-hooks/exhaustive-deps

  /* 合并轨（波形 peaks + 默认顺序首尾相接） */
  useEffect(() => {
    let alive = true;
    (async () => {
      const rows = [];
      let cursor = 0;
      for (const p of srcs) {
        // eslint-disable-next-line no-await-in-loop
        const dec = await decodeAudio(convInfo[p]?.playPath || p).catch(() => null);
        const start = starts[p] ?? cursor;
        const duration = dec?.duration ?? convInfo[p]?.duration ?? 0;
        cursor = start + duration;
        rows.push({ path: p, start, peaks: dec?.peaks || null, duration });
      }
      if (alive) setTracks(rows);
    })();
    return () => { alive = false; };
  }, [srcs, convInfo]);  // eslint-disable-line react-hooks/exhaustive-deps

  const setStart = (path, v) => {
    setStarts((prev) => ({ ...prev, [path]: v }));
    setTracks((prev) => prev.map((t) => (t.path === path ? { ...t, start: v } : t)));
  };

  const pollMedia = useMediaTaskPoll();
  const [mediaJobId, setMediaJobId] = useState('');
  const pollJob = async (id, accumulate) => {
    const task = await pollMedia('/api/audio/progress', id, (p) => setPercent(p.percent || 0));
    if (task.status !== 'done') throw new Error(mediaTaskError(task));
    const result = task.result || { results: [] };
    setResults((prev) => (accumulate
      ? { path: result.path || task.path, results: [...(prev?.results || []), ...(result.results || [])] }
      : result));
    setRunning(false);
    setPercent(100);
    message.success(`已处理 ${result.count ?? (result.results?.length ?? 0)} 个结果 → ${result.path || task.path || ''}`);
    return true;
  };

  const runJob = async (tool, options, jobSrcs, accumulate = false) => {
    setRunning(true);
    setPercent(5);
    if (!accumulate) setResults(null);
    try {
      const d = await api('POST', '/api/audio/process', { tool, srcs: jobSrcs, options });
      if (!d.job_id) throw new Error('任务启动失败');
      setMediaJobId(d.job_id);
      await pollJob(d.job_id, accumulate);
    } catch (e) {
      if (e.name === 'AbortError') return;
      setRunning(false);
      message.error(e.message);
    }
  };

  const losslessFmt = LOSSLESS.has(fmt);
  const fmtCtl = (
    <Select value={fmt} onChange={setFmt} style={{ width: 92 }}
      options={FORMATS.map((f) => ({ value: f, label: f.toUpperCase() }))} />
  );
  const bitrateCtl = (
    <Select value={bitrate} onChange={setBitrate} style={{ width: 92 }} disabled={losslessFmt}
      options={BITRATES.map((b) => ({ value: b, label: b }))} />
  );

  const runEdit = () => {
    if (!active) { message.warning('请先添加音频'); return; }
    const options = { format: fmt, bitrate: losslessFmt ? '' : bitrate, keep, gain };
    if (sel && sel.end > sel.start) { options.start = sel.start; options.end = sel.end; }
    if (gains.some((g) => Math.abs(g) > 0)) options.gains = gains;
    return runJob('edit', options, [active]);
  };

  const applyPreset = (name, g) => {
    setEqPreset(name);
    setGains([...g]);
  };
  const setBand = (i, v) => {
    setEqPreset('自定义');
    setGains((prev) => prev.map((x, k) => (k === i ? v : x)));
  };
  const resetEdit = () => {
    setSel(null);
    setGain(0);
    applyPreset('普通', [0, 0, 0, 0, 0, 0]);
    message.info('已重置剪切、音量与均衡器');
  };

  const runConvertAll = async () => {
    if (!srcs.length) { message.warning('请先添加音频'); return; }
    setBusyLabel('转换中');
    for (const p of srcs) {
      const t = convTargets[p] || {};
      const format = t.fmt || 'mp3';
      const options = {
        format, bitrate: LOSSLESS.has(format) ? '' : (t.bitrate || '192k'),
        sample_rate: t.sampleRate ?? 0,
      };
      // eslint-disable-next-line no-await-in-loop
      const ok = await runJob('convert', options, [p], true);
      if (!ok) break;
    }
    setBusyLabel('处理中');
  };

  const runMerge = () => {
    if (srcs.length < 2) { message.warning('合并至少需要两个音频'); return; }
    const ordered = tracks.map((t) => t.start || 0);
    return runJob('merge', {
      format: fmt, bitrate: losslessFmt ? '' : bitrate, starts: ordered,
    }, srcs);
  };

  const openOutFolder = async () => {
    const apiObj = window.pywebview?.api;
    const dir = (targetDir || '').trim();
    if (apiObj?.open_path && dir) await apiObj.open_path(dir);
    else if (dir) message.info(`保存位置：${dir}`);
  };

  const singleEmpty = !active && SINGLE_TABS.includes(tab);
  const stageEmpty = SINGLE_TABS.includes(tab) ? singleEmpty : !srcs.length;
  const onDropFiles = (e) => {
    e.preventDefault();
    setDragOver(false);
    const files = Array.from(e.dataTransfer.files || []);
    if (files.length) onFiles(files);
  };

  /* 底部动作坞：每个页签的主操作统一放在右下角 */
  const primaryAction = {
    edit: { label: '导出', icon: <ScissorOutlined />, onClick: runEdit },
    convert: {
      label: '全部转换', icon: <SwapOutlined />, onClick: runConvertAll,
      disabled: !ffmpegReady || !srcs.length,
    },
    merge: {
      label: '合成', icon: <BlockOutlined />, onClick: runMerge,
      disabled: !ffmpegReady || srcs.length < 2,
    },
    separate: {
      label: '开始分离', icon: <CustomerServiceOutlined />,
      // 模型没装/引擎缺失时不许发起（发起也是白跑），相位抵消随时可用
      disabled: sepMethod === 'model' && (!sepModel.installed || !sepModel.engine),
      onClick: () => runJob('separate', {
        mode: sepMode, method: sepMethod,
        format: fmt, bitrate: losslessFmt ? '' : bitrate,
      }, [active]),
    },
    denoise: {
      label: '开始处理', icon: <SlidersOutlined />,
      onClick: () => runJob('denoise', {
        strength: dnStrength, rumble: dnRumble,
        format: fmt, bitrate: losslessFmt ? '' : bitrate,
      }, [active]),
    },
  }[tab];
  const runDisabled = stageEmpty || !ffmpegReady || primaryAction.disabled;

  /* ---------- 从视频提取音频（就地成为本页素材） ---------- */
  const extractAudio = async (src) => {
    setExtracting(true);
    const hide = message.loading('正在从视频提取音频…', 0);
    try {
      const d = await api('POST', '/api/audio/extract', { src });
      if (!d?.path) throw new Error('没有取到音频');
      const idx = srcs.length;          // 追加到源列表末尾，并选中它（随后自动 probe / 画波形）
      addPaths([d.path]);
      if (!srcs.includes(d.path)) setActiveIdx(idx);   // 已在列表里就别改选中项
      message.success(`已提取音频${d.name ? `：${d.name}` : ''} · 可直接处理`);
    } catch (e) {
      message.error(e.message || '提取失败');
    } finally {
      hide();
      setExtracting(false);
    }
  };

  const pickVideoForExtract = async () => {
    const apiObj = window.pywebview?.api;
    if (apiObj?.pick_video_files) {
      const files = await apiObj.pick_video_files();
      const first = Array.isArray(files) ? files[0] : files;
      if (!first) return;               // 用户取消
      await extractAudio(first);
      return;
    }
    videoInputRef.current?.click();     // 浏览器降级：隐藏 input + 流式导入换取本机路径
  };

  const onVideoPicked = async (fileList) => {
    const f = Array.from(fileList || [])[0];
    if (!f) return;
    try {
      const p = String(f.path || '');
      const src = /^[a-zA-Z]:[\\/]/.test(p) || p.startsWith('/') ? p : await importDroppedFile(f);
      if (src) await extractAudio(src);
    } catch (e) {
      message.error(e.message || '导入失败');
    }
  };

  const EMPTY_TEXT = {
    edit: ['请先添加音频', 'MP3 / M4A / WAV / FLAC / OPUS / OGG / AAC / WMA / NCM（网易云加密格式，自动解密），也可直接拖入（视频可点右上角「从视频提取音频」）'],
    convert: ['添加要转换的音频', '为每个文件单独选格式、采样率与码率，然后一键全部转换'],
    merge: ['添加至少两段音频进行合并', '拖动时间线上的波形块：首尾相接即拼接，重叠即混音'],
    separate: ['请先添加音频', 'AI 源分离会真的把人声与伴奏拆开；首次使用需先在上方下载分离模型（约 158MB，音频不出本机）'],
    denoise: ['请先添加音频', '轻度 / 中度 / 强力三档降噪，可先切掉 80Hz 以下隆隆声'],
  }[tab];
  const EmptyIcon = { edit: AudioOutlined, convert: SwapOutlined, merge: BlockOutlined,
    separate: CustomerServiceOutlined, denoise: SlidersOutlined }[tab];

  const renderFilebar = (extra) => (
    <div className="card aud-filebar">
      <AudioOutlined className="file-ico" />
      <span className="fname" title={active}>{baseName(active)}</span>
      {isNcm(active) && <span className="aud-hint">NCM 加密格式，已自动解密</span>}
      <Button size="small" onClick={pickFiles}>重选文件</Button>
      <div className="spacer" />
      {extra}
      {srcs.length > 1 && (
        <Select size="small" value={active}
          onChange={(p) => setActiveIdx(srcs.indexOf(p))} style={{ width: 180 }}
          options={srcs.map((p, i) => ({ value: p, label: `#${i + 1} ${baseName(p)}` }))} />
      )}
      <Button size="small" type="text" danger icon={<ClearOutlined />}
        onClick={() => { setSrcs([]); setResults(null); }} title="清空列表" />
    </div>
  );

  const renderEditDock = () => {
    const hasCut = !!(sel && sel.end > sel.start);
    const activeDur = convInfo[active]?.duration || 0;
    return (
    <div className="card aud-editdock aud-scroll">
      <div className="aud-edit-row">
        <span className="aud-param-label">剪切方式</span>
        <Radio.Group value={keep} onChange={(e) => setKeep(e.target.value)} size="small"
          optionType="button" buttonStyle="solid"
          options={[
            { value: 'middle', label: '留中间' },
            { value: 'sides', label: '留两边' },
          ]} />
        <span className="aud-param-label">选区</span>
        <Space size={4}>
          <InputNumber size="small" min={0} max={86400} step={0.01} value={sel?.start ?? null}
            placeholder="开始"
            onChange={(v) => setSel((s) => ({ start: v || 0, end: s?.end ?? (v || 0) + 1 }))} />
          <span className="aud-param-label">—</span>
          <InputNumber size="small" min={0} max={86400} step={0.01} value={sel?.end ?? null}
            placeholder="结束"
            onChange={(v) => setSel((s) => ({ start: s?.start ?? 0, end: v || 0 }))} />
          <span className="aud-param-label">秒</span>
          {sel && (
            <Button size="small" type="text" icon={<ClearOutlined />} title="清除选区"
              onClick={() => setSel(null)} />
          )}
        </Space>
        <i className="aud-div" />
        <span className="aud-param-label">音量</span>
        <Slider min={-24} max={12} step={1} value={gain} style={{ width: 120 }}
          tooltip={{ open: false }} onChange={setGain}
          marks={{ [-24]: '-24', 0: '0', 12: '+12' }} />
        <span className="aud-param-label aud-gain">{gain > 0 ? `+${gain}` : gain} dB</span>
      </div>
      {/* 剪切方式 / 选区的即时结果说明：按钮一切换这里就变，导出结果与之完全一致 */}
      <div className="aud-cut-hint">
        {!hasCut ? (
          <span className="aud-hint">未框选区间：剪切方式暂不参与，将导出整段（音量 / 均衡器仍生效）</span>
        ) : keep === 'middle' ? (
          <span className="aud-hint"><i className="dot keep" />导出时保留选区
            {' '}{fmtTime(sel.start)}–{fmtTime(sel.end)}（{(sel.end - sel.start).toFixed(1)} 秒），其余剪掉
          </span>
        ) : (
          <span className="aud-hint"><i className="dot cut" />导出时剪掉红色选区（{fmtTime(sel.start)}–{fmtTime(sel.end)}），保留两侧
            {activeDur ? `约 ${(activeDur - (sel.end - sel.start)).toFixed(1)} 秒` : ''}
          </span>
        )}
      </div>
      <div className="aud-eq">
        <div className="aud-eq-presets">
          {EQ_PRESETS.map(([name, g]) => (
            <button key={name} type="button"
              className={`aud-eq-preset${eqPreset === name ? ' on' : ''}`}
              onClick={() => applyPreset(name, g)}>{name}</button>
          ))}
        </div>
        <div className="aud-eq-bands">
          {EQ_BANDS.map((label, i) => (
            <div key={label} className="aud-eq-band">
              <span className="db">{gains[i] > 0 ? `+${gains[i]}` : gains[i]}</span>
              <Slider min={-12} max={12} step={1} vertical value={gains[i]}
                onChange={(v) => setBand(i, v)} tooltip={{ open: false }} />
              <span className="hz">{label}</span>
            </div>
          ))}
        </div>
      </div>
    </div>
    );
  };

  return (
    <div className="page aud-screen">
      {/* 页头：全站统一（components/PageHead.jsx）。模式页签走第二行 tools（SegTabs）；
          FFmpeg 胶囊走 acts（与录屏页的 FFmpeg 状态同一个位置），故副标题不再重复「需 FFmpeg」 */}
      <PageHead
        icon={<AudioOutlined />}
        title="音频处理"
        sub="人声伴奏分离、降噪、分段裁剪、合并、渐变音量、均衡器、转码导出"
        tools={(
          /* 紧凑尺寸：5 档默认宽约 636px，加上右侧 FFmpeg 胶囊会在最小窗口（内容区 ~704px）换行 */
          <SegTabs
            size="sm"
            items={TABS.map((t) => ({ value: t.key, label: t.label, icon: t.icon }))}
            value={tab}
            onChange={(k) => { setTab(k); setResults(null); }}
            ariaLabel="音频处理模式"
          />
        )}
        acts={(
          <>
            {ffmpeg ? (
              <Tag color={ffmpeg.available ? 'blue' : 'red'}>
                {ffmpeg.available ? 'FFmpeg 已就绪' : 'FFmpeg 未安装'}
              </Tag>
            ) : null}
            <Tooltip title="把视频里的音轨抽出来，直接作为本页素材处理（不用先保存）">
              <Button icon={<VideoCameraOutlined />} loading={extracting}
                disabled={!ffmpegReady}
                onClick={pickVideoForExtract}>
                从视频提取音频
              </Button>
            </Tooltip>
          </>
        )}
      />
      {/* 浏览器降级用的视频选择器（桌面端走原生 pick_video_files 对话框） */}
      <input
        ref={videoInputRef}
        type="file"
        accept="video/*"
        style={{ display: 'none' }}
        onChange={(e) => { onVideoPicked(e.target.files); e.target.value = ''; }}
      />

      <input ref={inputRef} type="file" multiple hidden
        accept=".mp3,.m4a,.aac,.wav,.flac,.opus,.ogg,.wma,.ncm,audio/*"
        onChange={(e) => { onFiles(e.target.files); e.target.value = ''; }} />

      {ffmpeg && !ffmpeg.available && !installing && (
        <div className="aud-install">
          <span>{ffmpeg.hint}</span>
          <Space size={6}>
            <Button size="small" type="primary" ghost onClick={() => installFfmpeg('auto')}>
              一键安装
            </Button>
            <Button size="small" icon={<FolderOpenOutlined />} onClick={pickFfmpegLocal}>
              选择本地 ffmpeg.exe
            </Button>
          </Space>
        </div>
      )}

      {/* 分离参数条：放在舞台外——空态（还没加文件）时也得看得见，
          否则用户进「人声伴奏分离」只看到一句提示，不知道还要先下模型 */}
      {tab === 'separate' && (
        <div className="card aud-params aud-sep-params">
          <div className="aud-params-row">
            <span className="aud-param-label">要哪几轨</span>
            <Radio.Group value={sepMode} onChange={(e) => setSepMode(e.target.value)}
              optionType="button" buttonStyle="solid"
              options={[
                { value: 'vocal', label: '只出人声' },
                { value: 'instrumental', label: '只出伴奏' },
                { value: 'both', label: '两者都要' },
              ]} />
            <span className="aud-div" aria-hidden="true" />
            <span className="aud-param-label">方式</span>
            <Radio.Group value={sepMethod} onChange={(e) => setSepMethod(e.target.value)}
              optionType="button" buttonStyle="solid"
              options={[
                { value: 'model', label: 'AI 模型分离' },
                { value: 'phase', label: '快速相位抵消' },
              ]} />
          </div>

          {/* 模型状态单独成条：只有需要动手时才占一块，避免提示挤在控件行里 */}
          {sepMethod === 'model' ? (
            sepModel.installed ? (
              <div className="aud-sep-ready">
                <CheckCircleFilled />
                <span>已就绪：本地 AI 源分离（HT-Demucs），音频不出本机</span>
              </div>
            ) : !sepModel.engine ? (
              <div className="aud-sep-note is-error">
                <ExclamationCircleFilled className="ico" />
                <div className="aud-sep-note-main">
                  <span className="aud-sep-note-title">缺少推理引擎</span>
                  <span className="aud-sep-note-sub">
                    需要 numpy / onnxruntime；请用桌面版，或在命令行安装 onnxruntime 后重开
                  </span>
                </div>
              </div>
            ) : sepModel.download?.status === 'downloading' ? (
              <div className="aud-sep-note is-info">
                <LoadingOutlined className="ico" />
                <div className="aud-sep-note-main">
                  <span className="aud-sep-note-title">正在下载分离模型</span>
                  <span className="aud-sep-note-sub">约 {fmtSize(sepModel.size)} · MIT 协议 · 音频不上传</span>
                </div>
                <Progress
                  className="aud-sep-progress"
                  percent={sepModel.download.percent || 0}
                  size="small" showInfo={false}
                />
                <span className="aud-sep-pct">{sepModel.download.percent || 0}%</span>
              </div>
            ) : sepModel.download?.status === 'error' ? (
              <div className="aud-sep-note is-error">
                <ExclamationCircleFilled className="ico" />
                <div className="aud-sep-note-main">
                  <span className="aud-sep-note-title">模型下载失败</span>
                  <span className="aud-sep-note-sub">{sepModel.download.error || '未知错误'}</span>
                </div>
                <Button size="small" type="primary" loading={sepDlBusy}
                  onClick={downloadSepModel}>重试</Button>
              </div>
            ) : (
              <div className="aud-sep-note is-warn">
                <CloudDownloadOutlined className="ico" />
                <div className="aud-sep-note-main">
                  <span className="aud-sep-note-title">分离模型未下载</span>
                  <span className="aud-sep-note-sub">
                    约 {fmtSize(sepModel.size)} · MIT 协议 · 装好后本地推理，音频不上传
                  </span>
                </div>
                <Button size="small" type="primary" icon={<DownloadOutlined />}
                  loading={sepDlBusy} onClick={downloadSepModel}>下载模型</Button>
              </div>
            )
          ) : (
            <div className="aud-sep-plain">
              快速相位抵消（中置 / 侧向声道提取）：免模型、瞬时完成，但只拆得开声道关系，分不出人声与伴奏
            </div>
          )}
        </div>
      )}

      {/* 舞台：本页签的工作区，永远只内滚，不撑出全局滚动条 */}
      <div
        className={`aud-stage${dragOver ? ' drag' : ''}`}
        onDragOver={(e) => {
          if (!e.dataTransfer.types.includes('Files')) return;
          e.preventDefault();
          setDragOver(true);
        }}
        onDragLeave={() => setDragOver(false)}
        onDrop={onDropFiles}
      >
        {stageEmpty ? (
          <div className="aud-empty" onClick={pickFiles}>
            <EmptyIcon className="icon" />
            <div className="t1">{EMPTY_TEXT[0]}</div>
            <Button type="primary" icon={<FileAddOutlined />}
              onClick={(e) => { e.stopPropagation(); pickFiles(); }}>添加音频</Button>
            <div className="t2">{EMPTY_TEXT[1]}</div>
          </div>
        ) : (
          <>
            {/* 单文件三页签：文件条 + 波形编辑器 + 参数坞 */}
            {SINGLE_TABS.includes(tab) && (
              <>
                {renderFilebar(tab === 'edit' && (
                  <Button size="small" icon={<UndoOutlined />} onClick={resetEdit}>重置</Button>
                ))}
                <WaveEditor
                  url={activeWavePath ? fileUrl(activeWavePath) : ''}
                  selection={tab === 'edit' ? sel : null}
                  onSelection={setSel}
                  cutMode={tab === 'edit' ? (keep === 'middle' ? 'keep' : 'cut') : null}
                />
                {tab === 'edit' && renderEditDock()}
                {tab === 'separate' && (
                  <div className="card aud-params">
                    <div className="aud-params-row">
                      <span className="aud-hint">
                        AI 源分离会真的把人声与伴奏拆开（本地模型推理，音频不出本机）；
                        相位抵消只拆得开声道关系，分不出人声与伴奏
                      </span>
                    </div>
                  </div>
                )}
                {tab === 'denoise' && (
                  <div className="card aud-params">
                    <div className="aud-params-row">
                      <Radio.Group value={dnStrength} onChange={(e) => setDnStrength(e.target.value)}
                        optionType="button" buttonStyle="solid"
                        options={[
                          { value: 12, label: '轻度' }, { value: 24, label: '中度' }, { value: 36, label: '强力' },
                        ]} />
                      <Checkbox checked={dnRumble} onChange={(e) => setDnRumble(e.target.checked)}>
                        先切 80Hz 以下（去隆隆声/电流底噪）
                      </Checkbox>
                    </div>
                  </div>
                )}
              </>
            )}

            {/* 格式转换：文件条 + 逐行参数（列表内滚） */}
            {tab === 'convert' && (
              <>
                <div className="card aud-filebar">
                  <Button size="small" icon={<FileAddOutlined />} onClick={pickFiles}>添加音频</Button>
                  <span className="aud-hint">共 {srcs.length} 个，逐行设置目标格式</span>
                  <div className="spacer" />
                  <Button size="small" type="text" danger icon={<ClearOutlined />}
                    onClick={() => { setSrcs([]); setConvTargets({}); }}>清空列表</Button>
                </div>
                <div className="card aud-conv-list aud-scroll">
                  {srcs.map((p, i) => {
                    const info = convInfo[p];
                    const t = convTargets[p] || {};
                    const target = t.fmt || 'mp3';
                    return (
                      <div key={p} className="aud-conv-row">
                        <div className="left" onClick={() => setActiveIdx(i)}>
                          <AudioOutlined className="row-ico" />
                          <div className="meta">
                            <div className="name" title={p}>{baseName(p)}</div>
                            <div className="sub">
                              格式 {isNcm(p) ? 'NCM（自动解密）' : baseName(p).split('.').pop()}
                              {' · '}采样率 {info?.sampleRate ? `${(info.sampleRate / 1000).toFixed(1)} kHz` : '读取中'}
                              {' · '}时长 {info ? fmtTime(info.duration) : '…'}
                              {' · '}{fmtSize(info?.size)}
                            </div>
                          </div>
                        </div>
                        <SwapOutlined className="arrow" />
                        <div className="right">
                          <div className="pickers">
                            <span className="aud-param-label">格式</span>
                            <Select size="small" style={{ width: 84 }} value={target}
                              onChange={(v) => setConvTargets(
                                (prev) => ({ ...prev, [p]: { ...t, fmt: v } }))}
                              options={FORMATS.map((f) => ({ value: f, label: f.toUpperCase() }))} />
                            <span className="aud-param-label">采样率</span>
                            <Select size="small" style={{ width: 128 }}
                              value={t.sampleRate ?? 0}
                              onChange={(v) => setConvTargets(
                                (prev) => ({ ...prev, [p]: { ...t, sampleRate: v } }))}
                              options={SAMPLE_RATES} />
                            {!LOSSLESS.has(target) && (
                              <>
                                <span className="aud-param-label">码率</span>
                                <Select size="small" style={{ width: 84 }} value={t.bitrate || '192k'}
                                  onChange={(v) => setConvTargets(
                                    (prev) => ({ ...prev, [p]: { ...t, bitrate: v } }))}
                                  options={BITRATES.map((b) => ({ value: b, label: b }))} />
                              </>
                            )}
                          </div>
                          <div className="sub">时长 {info ? fmtTime(info.duration) : '…'}</div>
                        </div>
                      </div>
                    );
                  })}
                </div>
              </>
            )}

            {/* 音频合并：文件条 + 多轨时间线 + 音轨列表（列表内滚） */}
            {tab === 'merge' && (
              <>
                <div className="card aud-filebar">
                  <Button size="small" icon={<FileAddOutlined />} onClick={pickFiles}>添加音频</Button>
                  <div className="spacer" />
                  <Button size="small" type="text" danger icon={<ClearOutlined />}
                    onClick={() => {
                      trackAudioRef.current?.pause();
                      setPlayingTrack('');
                      setSrcs([]); setStarts({}); setTracks([]);
                    }}>清除音频</Button>
                </div>
                <div className="card aud-merge-card aud-scroll">
                  <MergeTimeline tracks={tracks} onMoveTrack={setStart} />
                  <div className="aud-hint">
                    左右拖动波形块调整各轨开始时间（自动吸附到 0 与其它轨首尾）；两轨时间重叠即为混音
                  </div>
                </div>
                <div className="card aud-track-list aud-scroll">
                  {tracks.map((t, i) => {
                    const info = convInfo[t.path];
                    const dur = t.duration || info?.duration || 0;
                    return (
                      <div key={t.path} className="aud-track-row">
                        <span className="label">音轨{i + 1}</span>
                        <span className="name" title={t.path}>{baseName(t.path)}</span>
                        <span className="aud-param-label">开始时间</span>
                        <InputNumber size="small" min={0} max={86400} step={0.001}
                          value={t.start ?? 0} onChange={(v) => setStart(t.path, v || 0)} />
                        <span className="sub">
                          秒 · 音频 {fmtTime(dur)} · 结束 {fmtTime((t.start || 0) + dur)}
                        </span>
                        <div className="spacer" />
                        <Button size="small" type="text"
                          icon={playingTrack === t.path ? <PauseOutlined /> : <PlayCircleOutlined />}
                          disabled={!t.duration}
                          onClick={() => toggleTrackPlay(t.path)} title="试听该轨" />
                        <Button size="small" type="text" danger icon={<ClearOutlined />}
                          onClick={() => {
                            if (playingTrack === t.path) setPlayingTrack('');
                            setSrcs((prev) => prev.filter((x) => x !== t.path));
                          }} title="删除音轨" />
                      </div>
                    );
                  })}
                </div>
              </>
            )}
          </>
        )}
      </div>

      {/* 处理中：细进度条，不占卡片 */}
      {running && (
        <div className="aud-running">
          <span className="aud-hint">{busyLabel} {percent}%</span>
          <Progress percent={percent} size="small" showInfo={false}
            className="aud-running-bar" />
        </div>
      )}

      {/* 结果托盘：内部滚动，出现时压缩舞台而不是撑出全局滚动条 */}
      {results && !running && (
        <div className="aud-tray">
          <div className="aud-tray-head">
            <span className="aud-tray-title">
              处理结果 · {results.results?.length || 0} 个文件
              <span className="aud-hint">（试听满意后点「保存」才会写入保存位置）</span>
            </span>
            <Button size="small" icon={<FolderOpenOutlined />} onClick={openOutFolder}
              title={(targetDir || '').trim() || '默认数据目录/audio'}>
              打开保存位置
            </Button>
          </div>
          <div className="aud-tray-scroll aud-scroll">
            <div className="aud-results-grid">
              {(results.results || []).map((item) => (
                <ResultCard key={item.path} item={item} message={message}
                  savedDir={(targetDir || '').trim()} />
              ))}
            </div>
          </div>
        </div>
      )}

      {/* 底部动作坞：保存位置 + 输出格式 + 主操作，位置固定不随内容滚动 */}
      <div className="aud-dock">
        <span className="aud-param-label">保存位置</span>
        <Input
          size="small"
          className="aud-dock-dir"
          placeholder={dataDir ? `${dataDir}/audio` : '默认数据目录/audio'}
          value={targetDir}
          onChange={(e) => setTargetDir(e.target.value)}
          title={dataDir ? `数据目录：${dataDir}` : '默认保存到软件数据目录'}
        />
        <Button size="small" icon={<FolderOpenOutlined />} onClick={pickOutDir}
          title="选择文件夹（留空则存数据目录）" />
        <div className="spacer" />
        {tab !== 'convert' && (
          <>
            {fmtCtl}
            {bitrateCtl}
          </>
        )}
        {mediaJobId && <Button type="link" href={`#/media-tasks/${mediaJobId}`}>任务详情</Button>}
        <Button type="primary" icon={primaryAction.icon} loading={running}
          disabled={runDisabled} onClick={primaryAction.onClick}>
          {primaryAction.label}
        </Button>
      </div>
    </div>
  );
}
