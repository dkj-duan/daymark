import { submitMediaTask, waitForMediaTask } from '../hooks/useMediaTaskPoll.js';
import { MEDIA_TOOL_LABELS } from '../features/media/toolLabels.js';
import React, { useEffect, useMemo, useRef, useState } from 'react';
import { usePagePending } from '../components/PagePreparation.jsx';
import { SPEED_OPTIONS } from '../features/audio/audioUtils.js';
import { App as AntApp, Button, Checkbox, Input, InputNumber, Progress, Radio, Select, Slider, Space, Tag, Tooltip } from 'antd';
import {
  AudioOutlined, BlockOutlined, CheckCircleFilled, ClearOutlined, CloudDownloadOutlined,
  CustomerServiceOutlined, DownloadOutlined, ExclamationCircleFilled, FileAddOutlined,
  FolderOpenOutlined, LoadingOutlined, PauseOutlined, PlayCircleOutlined, SaveOutlined,
  ScissorOutlined, SlidersOutlined, SwapOutlined, UndoOutlined, VideoCameraOutlined,
} from '@ant-design/icons';
import { createMediaDraft } from '../features/media/createMediaDraft.js';
import { api } from '../lib/api.js';
import { revealSavedPath } from '../lib/downloads.js';
import PageHead from '../components/PageHead.jsx';
import SegTabs from '../components/SegTabs.jsx';
import { useFfmpeg } from './videos/useFfmpeg.js';
import { useVideoSources } from './videos/useVideoSources.js';
import { stripInParam } from '../features/files/fmShared.jsx';
import {
  baseName, BITRATES, loadWaveform, EQ_BANDS, EQ_PRESETS, fileUrl, fmtSize, fmtTime,
  FORMATS, isNcm, LOSSLESS, LOUDNORM_OPTIONS, SAMPLE_RATES,
} from '../features/audio/audioUtils.js';
import MediaJobActions from '../features/media/MediaJobActions.jsx';
import WaveEditor from '../features/audio/WaveEditor.jsx';
import ResultCard from '../features/audio/ResultCard.jsx';
import MergeTimeline from '../features/audio/MergeTimeline.jsx';
import '../styles/audio.css';

/* ---------- 页面 ---------- */
const TABS = [
  { key: 'edit', icon: <ScissorOutlined /> },
  { key: 'convert', icon: <SwapOutlined /> },
  { key: 'merge', icon: <BlockOutlined /> },
  { key: 'separate', icon: <CustomerServiceOutlined /> },
  { key: 'denoise', icon: <SlidersOutlined /> },
].map((tab) => ({ ...tab, label: MEDIA_TOOL_LABELS.audio[tab.key] }));
const useDraft = createMediaDraft();
const ignoreResults = () => {};

const SINGLE_TABS = ['edit', 'separate', 'denoise'];

export default function AudioPage({ initialIns }) {
  const { message, modal } = AntApp.useApp();
  const { ffmpeg, installing, installFfmpeg, pickFfmpegLocal } = useFfmpeg({ message, modal });
  const {
    srcs, setSrcs, activeIdx, setActiveIdx, dragOver, setDragOver,
    addPaths, importDroppedFile, onFiles, pickFiles, inputRef,
  } = useVideoSources({ message, setResults: ignoreResults, kind: 'audio' });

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
  const [extracting, setExtracting] = useDraft('extracting', false);

  const [tab, setTab] = useDraft('tab', 'edit');
  const [running, setRunning] = useDraft('running', false);
  const [percent, setPercent] = useDraft('percent', 0);
  const [results, setResults] = useDraft('results', null);
  const [busyLabel, setBusyLabel] = useDraft('busyLabel', '处理中');

  // 编辑
  const [selections, setSelections] = useDraft('selections', {});
  const [keep, setKeep] = useDraft('keep', 'middle');
  const [gain, setGain] = useDraft('gain', 0);
  const [gains, setGains] = useDraft('gains', [0, 0, 0, 0, 0, 0]);
  const [eqPreset, setEqPreset] = useDraft('eqPreset', '普通');
  const [fadeIn, setFadeIn] = useDraft('fadeIn', 0);
  const [fadeOut, setFadeOut] = useDraft('fadeOut', 0);
  const [editSpeed, setEditSpeed] = useDraft('editSpeed', 1);
  const [loudnorm, setLoudnorm] = useDraft('loudnorm', '');
  const [trimSilence, setTrimSilence] = useDraft('trimSilence', false);
  const [fmt, setFmt] = useDraft('fmt', 'mp3');
  const [bitrate, setBitrate] = useDraft('bitrate', '192k');

  // 转换 / 合并
  const [convTargets, setConvTargets] = useDraft('convTargets', {});
  const [convInfo, setConvInfo] = useState({});
  const [starts, setStarts] = useDraft('starts', {});
  const [tracks, setTracks] = useState([]);

  // 降噪 / 分离
  const [dnStrength, setDnStrength] = useDraft('dnStrength', 24);
  const [dnRumble, setDnRumble] = useDraft('dnRumble', true);
  const [sepMode, setSepMode] = useDraft('sepMode', 'both');
  // 分离方式：model = 本地 AI 源分离（真的拆人声/伴奏）；phase = 快速相位抵消兜底
  const [sepMethod, setSepMethod] = useDraft('sepMethod', 'model');
  const [sepModel, setSepModel] = useState({ installed: false, engine: true, size: 0, download: {} });
  const [modelChecked, setModelChecked] = useState(false);
  const [sepDlBusy, setSepDlBusy] = useState(false);

  // 分离模型状态：装没装、引擎在不在、下载到哪
  useEffect(() => {
    let alive = true;
    api('GET', '/api/audio/separate/status')
      .then((d) => { if (alive) setSepModel(d || {}); })
      .catch(() => { /* 状态拿不到不挡页面 */ })
      .finally(() => { if (alive) setModelChecked(true); });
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
  const [preferencesReady, setPreferencesReady] = useState(false);
  const [dataDir, setDataDir] = useState('');
  usePagePending(!preferencesReady || (tab === 'separate' && !modelChecked));

  const ffmpegReady = !!ffmpeg?.available;
  const active = srcs[activeIdx] || '';
  const sel = selections[active] || null;
  const setSel = (value) => setSelections((prev) => {
    const next = { ...prev };
    const selection = typeof value === 'function' ? value(prev[active] || null) : value;
    if (selection) next[active] = selection;
    else delete next[active];
    return next;
  });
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
      .catch(() => { /* 稍后手动填 */ })
      .finally(() => setPreferencesReady(true));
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
          if (!alive) return;
          setConvInfo((prev) => ({
            ...prev,
            [p]: {
              duration: meta.duration || 0,
              size: meta.size, sampleRate: meta.sample_rate,
              playPath,
            },
          }));
        } catch { /* 单个失败不拖垮整页 */ }
      }
    })();
    return () => { alive = false; };
  }, [srcs, ffmpegReady]);  // eslint-disable-line react-hooks/exhaustive-deps

  /* Only request waveforms for the merge timeline when that tab is open. */
  useEffect(() => {
    if (tab !== 'merge' || !ffmpegReady) return undefined;
    let alive = true;
    (async () => {
      const rows = [];
      let cursor = 0;
      for (const path of srcs) {
        const info = convInfo[path];
        const playPath = info?.playPath || (isNcm(path) ? '' : path);
        const waveform = playPath ? await loadWaveform(playPath).catch(() => null) : null;
        if (!alive) return;
        const start = starts[path] ?? cursor;
        const duration = waveform?.duration ?? info?.duration ?? 0;
        cursor = start + duration;
        rows.push({ path, start, peaks: waveform?.peaks || null, duration });
      }
      if (alive) setTracks(rows);
    })();
    return () => { alive = false; };
  }, [srcs, convInfo, tab, ffmpegReady]); // eslint-disable-line react-hooks/exhaustive-deps

  const setStart = (path, v) => {
    setStarts((prev) => ({ ...prev, [path]: v }));
    setTracks((prev) => prev.map((t) => (t.path === path ? { ...t, start: v } : t)));
  };

  const [mediaJobId, setMediaJobId] = useDraft('mediaJobId', '');
  const [canCancel, setCanCancel] = useDraft('canCancel', false);
  const runJob = async (tool, options, jobSrcs, fileOptions) => {
    if (running) return;
    setRunning(true);
    setPercent(5);
    setResults(null);
    setMediaJobId('');
    try {
      const start = await submitMediaTask('/api/audio/process', {
        tool, srcs: jobSrcs, options, file_options: fileOptions,
      });
      setMediaJobId(start.job_id);
      const task = await waitForMediaTask('/api/audio/progress', start.job_id, (state) => {
        setPercent(state.percent || 0);
        setCanCancel(state.cancellable);
      });
      const result = task.result || { results: [] };
      if (result.results?.length) setResults(result);
      if (task.status === 'cancelled') message.info('已取消任务');
      else if (task.error) message.error(task.error);
      else if (result.failed?.length) message.warning(`成功 ${result.count} 个，失败 ${result.failed.length} 个`);
      else message.success(`已处理 ${result.count} 个结果`);
    } catch (error) {
      if (error.name === 'AbortError') message.info(error.message);
      else message.error(error.message);
    } finally {
      setRunning(false);
      setCanCancel(false);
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
    const options = {
      format: fmt,
      bitrate: losslessFmt ? '' : bitrate,
      keep,
      gain,
    };
    if (sel && sel.end > sel.start) { options.start = sel.start; options.end = sel.end; }
    if (gains.some((g) => Math.abs(g) > 0)) options.gains = gains;
    if (fadeIn > 0) options.fade_in = fadeIn;
    if (fadeOut > 0) options.fade_out = fadeOut;
    if (Math.abs(editSpeed - 1) > 0.005) options.speed = editSpeed;
    if (loudnorm) options.loudnorm = loudnorm;
    if (trimSilence) options.trim_silence = true;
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
    setFadeIn(0);
    setFadeOut(0);
    setEditSpeed(1);
    setLoudnorm('');
    setTrimSilence(false);
    applyPreset('普通', [0, 0, 0, 0, 0, 0]);
    message.info('已重置所有编辑参数');
  };

  const applyBatchConvertPreset = (targetFmt, targetBitrate) => {
    const next = {};
    srcs.forEach((p) => {
      next[p] = { ...(convTargets[p] || {}), fmt: targetFmt, bitrate: targetBitrate };
    });
    setConvTargets(next);
    message.success(`已全部设为 ${targetFmt.toUpperCase()}${targetBitrate ? ` ${targetBitrate}` : ' 无损'}`);
  };

  const runConvertAll = async () => {
    if (!srcs.length) { message.warning('请先添加音频'); return; }
    setBusyLabel('转换中');
    const fileOptions = Object.fromEntries(srcs.map((path) => {
      const target = convTargets[path] || {};
      const format = target.fmt || 'mp3';
      return [path, { format, bitrate: LOSSLESS.has(format) ? '' : (target.bitrate || '192k'),
        sample_rate: target.sampleRate ?? 0 }];
    }));
    await runJob('convert', loudnorm ? { loudnorm } : {}, srcs, fileOptions);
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
        ...(loudnorm ? { loudnorm } : {}),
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

  const activeDur = convInfo[active]?.duration || 0;
  const hasCut = !!(sel && sel.end > sel.start);
  const estEditDur = (() => {
    const raw = !hasCut ? activeDur : keep === 'middle' ? (sel.end - sel.start) : Math.max(0, activeDur - (sel.end - sel.start));
    return raw > 0 ? raw / Math.max(0.5, editSpeed) : 0;
  })();

  const renderInspectorBody = () => {
    if (tab === 'edit') {
      return (
        <>
          <div className="aud-ins-sec">
            <div className="aud-ins-title">
              <span>区间剪切</span>
              {sel && (
                <Button size="small" type="text" icon={<ClearOutlined />}
                  onClick={() => setSel(null)} title="清除选区">清除</Button>
              )}
            </div>
            <Radio.Group value={keep} onChange={(e) => setKeep(e.target.value)} size="small"
              optionType="button" buttonStyle="solid" style={{ width: '100%', display: 'flex' }}
              options={[
                { value: 'middle', label: '留中间', style: { flex: 1, textAlign: 'center' } },
                { value: 'sides', label: '留两边', style: { flex: 1, textAlign: 'center' } },
              ]} />
            <div className="aud-range-inputs">
              <InputNumber size="small" min={0} max={86400} step={0.01} value={sel?.start ?? null}
                placeholder="起点(秒)" style={{ flex: 1 }}
                onChange={(v) => setSel((s) => ({ start: v || 0, end: s?.end ?? (v || 0) + 1 }))} />
              <span className="aud-param-label">—</span>
              <InputNumber size="small" min={0} max={86400} step={0.01} value={sel?.end ?? null}
                placeholder="终点(秒)" style={{ flex: 1 }}
                onChange={(v) => setSel((s) => ({ start: s?.start ?? 0, end: v || 0 }))} />
            </div>
            <div className="aud-cut-hint">
              {!hasCut ? (
                <span className="aud-hint">未框选区间：将导出整段（增强参数仍生效）</span>
              ) : keep === 'middle' ? (
                <span className="aud-hint"><i className="dot keep" />保留 {fmtTime(sel.start)}–{fmtTime(sel.end)}</span>
              ) : (
                <span className="aud-hint"><i className="dot cut" />剪掉 {fmtTime(sel.start)}–{fmtTime(sel.end)}，留两侧</span>
              )}
            </div>
            <Checkbox checked={trimSilence} onChange={(e) => setTrimSilence(e.target.checked)}>
              智能跳过长静音（&gt;0.4s）
            </Checkbox>
          </div>

          <div className="aud-ins-sec">
            <div className="aud-ins-title"><span>渐变与倍速</span></div>
            <div className="aud-field">
              <div className="aud-field-label"><span>淡入</span><b>{fadeIn.toFixed(1)}s</b></div>
              <Slider min={0} max={15} step={0.5} value={fadeIn} onChange={setFadeIn} />
            </div>
            <div className="aud-field">
              <div className="aud-field-label"><span>淡出</span><b>{fadeOut.toFixed(1)}s</b></div>
              <Slider min={0} max={15} step={0.5} value={fadeOut} onChange={setFadeOut} />
            </div>
            <div className="aud-field">
              <div className="aud-field-label"><span>倍速（不变调）</span><b>{editSpeed}×</b></div>
              <div className="aud-chip-row">
                {SPEED_OPTIONS.map((s) => (
                  <button key={s} type="button"
                    className={`aud-eq-preset${Math.abs(editSpeed - s) < 0.01 ? ' on' : ''}`}
                    onClick={() => setEditSpeed(s)}>{s}×</button>
                ))}
              </div>
            </div>
          </div>

          <div className="aud-ins-sec">
            <div className="aud-ins-title"><span>音量与响度</span></div>
            <div className="aud-field">
              <div className="aud-field-label">
                <span>音量增益</span>
                <b>{gain > 0 ? `+${gain}` : gain} dB</b>
              </div>
              <Slider min={-24} max={12} step={1} value={gain} onChange={setGain} />
            </div>
            <div className="aud-field">
              <div className="aud-field-label"><span>响度标准化 (LUFS)</span></div>
              <div className="aud-chip-row">
                {LOUDNORM_OPTIONS.map((o) => (
                  <button key={o.value || 'off'} type="button"
                    className={`aud-eq-preset${loudnorm === o.value ? ' on' : ''}`}
                    onClick={() => setLoudnorm(o.value)}>{o.label}</button>
                ))}
              </div>
            </div>
          </div>

          <div className="aud-ins-sec">
            <div className="aud-ins-title">
              <span>均衡器</span>
              <span className="aud-hint">{eqPreset}</span>
            </div>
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
        </>
      );
    }

    if (tab === 'separate') {
      return (
        <>
          <div className="aud-ins-sec">
            <div className="aud-ins-title"><span>输出音轨</span></div>
            <Radio.Group value={sepMode} onChange={(e) => setSepMode(e.target.value)}
              optionType="button" buttonStyle="solid" size="small"
              options={[
                { value: 'vocal', label: '只出人声' },
                { value: 'instrumental', label: '只出伴奏' },
                { value: 'both', label: '两者都要' },
              ]} />
          </div>
          <div className="aud-ins-sec">
            <div className="aud-ins-title"><span>分离方式</span></div>
            <Radio.Group value={sepMethod} onChange={(e) => setSepMethod(e.target.value)}
              optionType="button" buttonStyle="solid" size="small"
              options={[
                { value: 'model', label: 'AI 模型分离' },
                { value: 'phase', label: '快速相位抵消' },
              ]} />
            {sepMethod === 'model' ? (
              sepModel.installed ? (
                <div className="aud-sep-ready">
                  <CheckCircleFilled />
                  <span>已就绪：本地 AI 源分离（HT-Demucs）</span>
                </div>
              ) : !sepModel.engine ? (
                <div className="aud-sep-note is-error">
                  <ExclamationCircleFilled className="ico" />
                  <div className="aud-sep-note-main">
                    <span className="aud-sep-note-title">缺少推理引擎</span>
                    <span className="aud-sep-note-sub">
                      需要 numpy / onnxruntime；请用桌面版，或安装 onnxruntime 后重开
                    </span>
                  </div>
                </div>
              ) : sepModel.download?.status === 'downloading' ? (
                <div className="aud-sep-note is-info">
                  <LoadingOutlined className="ico" />
                  <div className="aud-sep-note-main">
                    <span className="aud-sep-note-title">正在下载模型 · {sepModel.download.percent || 0}%</span>
                    <span className="aud-sep-note-sub">约 {fmtSize(sepModel.size)} · 音频不上传</span>
                  </div>
                  <Progress className="aud-sep-progress" percent={sepModel.download.percent || 0}
                    size="small" showInfo={false} />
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
                      约 {fmtSize(sepModel.size)} · MIT 协议 · 本地推理不上传
                    </span>
                  </div>
                  <Button size="small" type="primary" icon={<DownloadOutlined />}
                    loading={sepDlBusy} onClick={downloadSepModel}>下载模型</Button>
                </div>
              )
            ) : (
              <div className="aud-sep-plain">
                免模型、瞬时完成；仅按中置/侧向声道抵消，适合快速参考，无法替代 AI 源分离。
              </div>
            )}
          </div>
        </>
      );
    }

    if (tab === 'denoise') {
      return (
        <>
          <div className="aud-ins-sec">
            <div className="aud-ins-title"><span>降噪强度</span><b>{dnStrength} dB</b></div>
            <Radio.Group value={dnStrength} onChange={(e) => setDnStrength(e.target.value)}
              optionType="button" buttonStyle="solid" size="small"
              options={[
                { value: 12, label: '轻度' }, { value: 24, label: '中度' }, { value: 36, label: '强力' },
              ]} />
            <Slider min={3} max={48} step={1} value={dnStrength} onChange={setDnStrength} />
            <Checkbox checked={dnRumble} onChange={(e) => setDnRumble(e.target.checked)}>
              先切 80Hz 以下（去隆隆声/电流底噪）
            </Checkbox>
          </div>
          <div className="aud-ins-sec">
            <div className="aud-ins-title"><span>响度标准化 (LUFS)</span></div>
            <div className="aud-chip-row">
              {LOUDNORM_OPTIONS.map((o) => (
                <button key={o.value || 'off'} type="button"
                  className={`aud-eq-preset${loudnorm === o.value ? ' on' : ''}`}
                  onClick={() => setLoudnorm(o.value)}>{o.label}</button>
              ))}
            </div>
            <div className="aud-hint">适合人声录音、会议纪要和播客一键统一响度。</div>
          </div>
        </>
      );
    }

    if (tab === 'convert') {
      return (
        <>
          <div className="aud-ins-sec">
            <div className="aud-ins-title"><span>批量快速预设</span></div>
            <div className="aud-chip-row">
              <button type="button" className="aud-eq-preset" disabled={!srcs.length}
                onClick={() => applyBatchConvertPreset('mp3', '192k')}>MP3 192k</button>
              <button type="button" className="aud-eq-preset" disabled={!srcs.length}
                onClick={() => applyBatchConvertPreset('mp3', '320k')}>MP3 320k</button>
              <button type="button" className="aud-eq-preset" disabled={!srcs.length}
                onClick={() => applyBatchConvertPreset('m4a', '192k')}>M4A 192k</button>
              <button type="button" className="aud-eq-preset" disabled={!srcs.length}
                onClick={() => applyBatchConvertPreset('flac', '')}>FLAC 无损</button>
              <button type="button" className="aud-eq-preset" disabled={!srcs.length}
                onClick={() => applyBatchConvertPreset('wav', '')}>WAV 无损</button>
            </div>
          </div>
          <div className="aud-ins-sec">
            <div className="aud-ins-title"><span>响度标准化 (LUFS)</span></div>
            <div className="aud-chip-row">
              {LOUDNORM_OPTIONS.map((o) => (
                <button key={o.value || 'off'} type="button"
                  className={`aud-eq-preset${loudnorm === o.value ? ' on' : ''}`}
                  onClick={() => setLoudnorm(o.value)}>{o.label}</button>
              ))}
            </div>
            <div className="aud-hint">转码同时可选统一响度，避免多首歌音量忽大忽小。</div>
          </div>
        </>
      );
    }

    const totalDur = tracks.reduce((mx, t) => Math.max(mx, (t.start || 0) + (t.duration || 0)), 0);
    return (
      <div className="aud-ins-sec">
        <div className="aud-ins-title"><span>合并摘要</span></div>
        <div className="aud-est-card">
          <div className="aud-est-row"><span>音轨数量</span><b>{tracks.length} 轨</b></div>
          <div className="aud-est-row"><span>预计总时长</span><b className="accent">{fmtTime(totalDur)}</b></div>
        </div>
        <div className="aud-hint">
          拖动左侧时间线波形块调整各轨起点；首尾相接即顺序拼接，重叠即混音输出。
        </div>
      </div>
    );
  };

  return (
    <div className="page aud-screen">
      <PageHead
        icon={<AudioOutlined />}
        title="音频处理"
        sub="波形编辑、人声伴奏分离、降噪、响度标准化、多轨混音与批量转码"
        tools={(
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

      <div className="aud-workbench">
        {/* 左侧主舞台 */}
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
              {SINGLE_TABS.includes(tab) && (
                <>
                  {renderFilebar(tab === 'edit' && (
                    <Button size="small" icon={<UndoOutlined />} onClick={resetEdit}>重置参数</Button>
                  ))}
                  <WaveEditor
                    path={activeWavePath}
                    selection={tab === 'edit' ? sel : null}
                    onSelection={setSel}
                    cutMode={tab === 'edit' ? (keep === 'middle' ? 'keep' : 'cut') : null}
                    speed={tab === 'edit' ? editSpeed : 1}
                    onSpeedChange={tab === 'edit' ? setEditSpeed : undefined}
                  />
                </>
              )}

              {tab === 'convert' && (
                <>
                  <div className="card aud-filebar">
                    <Button size="small" icon={<FileAddOutlined />} onClick={pickFiles}>添加音频</Button>
                    <span className="aud-hint">共 {srcs.length} 个文件</span>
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
                                {isNcm(p) ? 'NCM（自动解密）' : baseName(p).split('.').pop()?.toUpperCase()}
                                {' · '}{info?.sampleRate ? `${(info.sampleRate / 1000).toFixed(1)} kHz` : '读取中'}
                                {' · '}{info ? fmtTime(info.duration) : '…'}
                                {' · '}{fmtSize(info?.size)}
                              </div>
                            </div>
                          </div>
                          <SwapOutlined className="arrow" />
                          <div className="right">
                            <div className="pickers">
                              <Select size="small" style={{ width: 78 }} value={target}
                                onChange={(v) => setConvTargets(
                                  (prev) => ({ ...prev, [p]: { ...t, fmt: v } }))}
                                options={FORMATS.map((f) => ({ value: f, label: f.toUpperCase() }))} />
                              <Select size="small" style={{ width: 112 }}
                                value={t.sampleRate ?? 0}
                                onChange={(v) => setConvTargets(
                                  (prev) => ({ ...prev, [p]: { ...t, sampleRate: v } }))}
                                options={SAMPLE_RATES} />
                              {!LOSSLESS.has(target) && (
                                <Select size="small" style={{ width: 76 }} value={t.bitrate || '192k'}
                                  onChange={(v) => setConvTargets(
                                    (prev) => ({ ...prev, [p]: { ...t, bitrate: v } }))}
                                  options={BITRATES.map((b) => ({ value: b, label: b }))} />
                              )}
                            </div>
                          </div>
                        </div>
                      );
                    })}
                  </div>
                </>
              )}

              {tab === 'merge' && (
                <>
                  <div className="card aud-filebar">
                    <Button size="small" icon={<FileAddOutlined />} onClick={pickFiles}>添加音频</Button>
                    <span className="aud-hint">共 {tracks.length} 轨 · 重叠即混音</span>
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
                      左右拖动波形块调整各轨开始时间（自动吸附到 0 与其它轨首尾）；两轨重叠即混音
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
                          <InputNumber size="small" min={0} max={86400} step={0.001}
                            value={t.start ?? 0} onChange={(v) => setStart(t.path, v || 0)} />
                          <span className="sub">
                            s · {fmtTime(dur)}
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

          {running && (
            <div className="aud-running">
              <span className="aud-hint">{busyLabel} {percent}%</span>
              <Progress percent={percent} size="small" showInfo={false}
                className="aud-running-bar" />
            </div>
          )}

          {results && !running && (
            <div className="aud-tray">
              <div className="aud-tray-head">
                <span className="aud-tray-title">
                  处理结果 · {results.results?.length || 0} 个文件
                  <span className="aud-hint">（试听满意后点「保存」）</span>
                </span>
                <Button size="small" icon={<FolderOpenOutlined />} onClick={openOutFolder}
                  title={(targetDir || '').trim() || '默认数据目录/audio'}>
                  打开目录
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
        </div>

        {/* 右侧控制坞（对齐图片 / 视频 / PDF 工作台语言） */}
        <aside className="aud-inspector">
          <div className="aud-ins-head">
            <span className="title">{MEDIA_TOOL_LABELS.audio[tab]}</span>
            <span className="spacer" />
            {tab === 'edit' && estEditDur > 0 && (
              <span className="est">预计 {fmtTime(estEditDur)}</span>
            )}
            {tab !== 'edit' && srcs.length > 0 && (
              <span className="est">{srcs.length} 个文件</span>
            )}
          </div>
          <div className="aud-ins-body aud-scroll">
            {renderInspectorBody()}
          </div>
          <div className="aud-ins-foot">
            {tab !== 'convert' && (
              <div className="aud-ins-fmt-row">
                {fmtCtl}
                {bitrateCtl}
              </div>
            )}
            <div className="aud-ins-dir-row">
              <Input
                size="small"
                placeholder={dataDir ? `${dataDir}/audio` : '默认数据目录/audio'}
                value={targetDir}
                onChange={(e) => setTargetDir(e.target.value)}
                title={dataDir ? `数据目录：${dataDir}` : '默认保存到软件数据目录'}
              />
              <Button size="small" icon={<FolderOpenOutlined />} onClick={pickOutDir}
                title="选择文件夹（留空则存数据目录）" />
            </div>
            <Button
              type="primary"
              block
              size="middle"
              icon={primaryAction.icon}
              loading={running}
              disabled={runDisabled}
              onClick={primaryAction.onClick}
            >
              {running ? `${busyLabel} ${percent}%` : primaryAction.label}
            </Button>
            <MediaJobActions id={mediaJobId} cancellable={running && canCancel} message={message} />
          </div>
        </aside>
      </div>
    </div>
  );
}
