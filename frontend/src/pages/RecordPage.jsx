import React, { useCallback, useEffect, useRef, useState } from 'react';
import { App as AntApp, Button, Checkbox, Dropdown, Input, InputNumber, Select, Tag, Tooltip } from 'antd';
import {
  CameraOutlined, CloseCircleOutlined, DeleteOutlined, FolderOpenOutlined, HistoryOutlined,
  PauseCircleOutlined, PlayCircleOutlined, ReloadOutlined, SendOutlined, SoundOutlined,
  VideoCameraAddOutlined, WindowsOutlined, ZoomInOutlined, ScissorOutlined,
} from '@ant-design/icons';
import dayjs from 'dayjs';
import { api } from '../lib/api.js';
import { allowUserPath } from '../lib/util.js';
import { useSkeleton } from '../lib/ui.jsx';
import { prettyHotkey } from '../components/HotkeyInput.jsx';
import PageHead from '../components/PageHead.jsx';
import SegTabs from '../components/SegTabs.jsx';
import { fmtBytes } from './upload/constants.jsx';
import { DeviceCheck, LivePreview, MuteButton, ScenePresets } from './record/SessionTools.jsx';
import RecordingReview from './record/RecordingReview.jsx';
import StorageBudget from './record/StorageBudget.jsx';
import '../styles/record.css';

const fmtDur = (ms) => {
  const s = Math.max(0, Math.floor((ms || 0) / 1000));
  const parts = [Math.floor(s / 60) % 60, s % 60];
  if (s >= 3600) parts.unshift(Math.floor(s / 3600));
  return parts.map((n) => String(n).padStart(2, '0')).join(':');
};

function ZoomControl({ value = 0, available, onChange }) {
  return (
    <div className="rec-zoom">
      <div className="rec-seg" role="group" aria-label="鼠标跟随放大">
        {[0, 150, 200, 250].map((n) => (
          <button key={n} type="button" className={value === n ? 'on' : ''}
            disabled={n > 0 && available === false} aria-pressed={value === n}
            onClick={() => onChange(n)}>{n ? `${n / 100}×` : '关闭'}</button>
        ))}
      </div>
      <div className="rec-note">
        {available === false ? '缺少 OpenCV 或 NumPy，暂时无法放大。'
          : '点击后放大，静止 2 秒后回到全景。仅影响成片，保存时需渲染。'}
      </div>
    </div>
  );
}

function FrameRateControl({ value, rates, disabled, refresh, mode, onChange }) {
  const options = rates || [24, 30, 60];
  const high = value > 60;
  const overRefresh = refresh && value > refresh + 1;
  const hint = overRefresh ? `当前屏幕为 ${refresh} Hz，超过刷新率的部分可能出现重复帧。`
    : high && mode === 'window' ? '跟踪窗口时抓帧开销较高，追求高帧率建议改用全屏或区域录制。'
    : high ? '高帧率录制会随负载调整实际帧率。建议先在「设备检查与试音」中测试编码速度。'
    : '日常录制选 30 fps，快速操作或游戏可选 60 fps 及以上。';
  return (
    <div className="rec-field">
      <label htmlFor="rec-fps">目标帧率</label>
      <Select id="rec-fps" value={value} disabled={disabled} onChange={onChange}
        listHeight={320} options={options.map(fps => ({
          value: fps,
          label: `${fps} fps${refresh && Math.abs(fps - refresh) <= 1 ? ' · 匹配屏幕刷新率' : fps > 60 ? ' · 高帧率' : ''}`,
        }))} />
      <div className="rec-note">{hint}</div>
    </div>
  );
}

function AudioMeter({ track, refresh }) {
  const name = track.kind === 'mic' ? '麦克风' : '扬声器';
  const warning = track.state === 'failed' || track.state === 'stalled';
  const peak = track.state === 'active' && track.db >= -2;
  const label = { muted: '已静音', paused: '已暂停', starting: '连接中', failed: '采集失败', stalled: '无数据' }[track.state]
    || (track.db <= -60 ? '无声' : `${track.db} dB`);
  return (
    <span className={`rec-meter${warning ? ' warn' : ''}`} title={`${name} · ${label}${peak ? ' · 接近满幅' : ''}`}>
      {name}
      <span className="rec-meter-track" aria-hidden="true">
        <span style={{ width: `${(track.db + 60) * 100 / 60}%` }} />
      </span>
      <span>{peak && '↑ '}{label}</span>
      <MuteButton track={track} refresh={refresh} />
    </span>
  );
}

const MODE_LABEL = { screen: '全屏', window: '窗口', region: '区域' };
const fmtWhen = (ms) => (ms ? dayjs(ms).format('MM-DD HH:mm') : '');

/** 结束录制：录制浮层内写死 F10（VK_F10） */
const STOP_KEY_LABEL = 'F10';

const MODES = [
  { key: 'fullscreen', label: '全屏', icon: <VideoCameraAddOutlined /> },
  { key: 'window', label: '窗口', icon: <WindowsOutlined /> },
  { key: 'region', label: '区域', icon: <CameraOutlined /> },
];

/* 录制文件库是页签而不是页面下方的一块：列表不该把录制工作区挤矮/挤滚 */
const LIB_TAB = { key: 'library', label: '录制文件', icon: <HistoryOutlined /> };

const QUALITY_OPTS = [
  { value: 'fast', label: '省空间' },
  { value: 'balanced', label: '标准' },
  { value: 'high', label: '高画质' },
  { value: 'ultra', label: '极致' },
];
const ENGINE_OPTS = [
  { value: 'auto', label: '采集：自动' },
  { value: 'ddagrab', label: '采集：桌面复制' },
  { value: 'gdigrab', label: '采集：兼容' },
];
const SEGMENT_OPTS = [
  { value: 0, label: '不分段' },
  { value: 120, label: '2 分' },
  { value: 300, label: '5 分' },
  { value: 600, label: '10 分' },
];
const HW_ENCODERS = [
  { value: 'av1_nvenc', label: 'AV1 · NVENC' },
  { value: 'hevc_nvenc', label: 'H.265 · NVENC' },
  { value: 'nvenc', label: 'H.264 · NVENC' },
  { value: 'amf', label: 'H.264 · AMF' },
  { value: 'qsv', label: 'H.264 · QSV' },
];

/* 首屏骨架：按真实工作区结构铺（页头 + 左预览卡 + 右参数卡），配置一到按位接上，
   不再是一行孤零零的「加载中…」。复用 .rec-preview/.rec-config/.rec-mon 真实布局类
   保证同构；微光动画与进出控制见 record.css 的 .rec-skel-*（useSkeleton 防眨眼）。 */
function RecSkeleton() {
  return (
    <div className="rec-skel" aria-hidden="true">
      <header className="rec-skel-head">
        <span className="skl rec-skel-ico" />
        <span className="rec-skel-headmain">
          <span className="skl rec-skel-title" />
          <span className="skl rec-skel-sub" />
        </span>
        <span className="skl rec-skel-tabs" />
      </header>
      <div className="rec-split">
        <section className="rec-preview card">
          <div className="rec-card-head"><span className="skl rec-skel-cardtitle" /></div>
          <div className="rec-mon-list">
            <div className="rec-mon">
              <div className="rec-mon-shot"><span className="skl rec-skel-shot" /></div>
              <div className="rec-mon-cap">
                <span className="skl rec-skel-cap1" />
                <span className="skl rec-skel-cap2" />
              </div>
            </div>
          </div>
        </section>
        <section className="rec-config card">
          <div className="rec-card-head"><span className="skl rec-skel-cardtitle" /></div>
          <div className="rec-fields">
            {[52, 40, 58, 44].map((w, i) => (
              <div className="rec-field" key={i}>
                <span className="skl rec-skel-label" />
                <span className="skl rec-skel-row" style={{ width: `${w}%` }} />
              </div>
            ))}
          </div>
          <div className="rec-actions">
            <span className="skl rec-skel-btn" />
            <span className="skl rec-skel-hint" />
          </div>
        </section>
      </div>
    </div>
  );
}

/** 工具箱 · 屏幕录制工作台：模式 + 预览/参数 双栏（与截图 OCR 同构） */
export default function RecordPage({ go }) {
  const { message, modal } = AntApp.useApp();
  const [cfg, setCfg] = useState(null);
  const [state, setState] = useState({ state: 'idle' });
  const [starting, setStarting] = useState(false);
  const [installing, setInstalling] = useState(false);
  const [spkInstalling, setSpkInstalling] = useState(false);
  const [outDir, setOutDir] = useState('');
  const [monData, setMonData] = useState([]);
  const [winData, setWinData] = useState([]);
  const [winLoading, setWinLoading] = useState(false);
  const [mode, setMode] = useState('fullscreen');
  const [review, setReview] = useState(null);
  const [livePreview, setLivePreview] = useState(true);
  const [showLib, setShowLib] = useState(false);
  const [selMonitor, setSelMonitor] = useState(0);
  const [selHwnd, setSelHwnd] = useState(0);
  const [lib, setLib] = useState({ files: [], total: 0, total_bytes: 0 });
  const [libLoading, setLibLoading] = useState(false);
  const outDirTimer = useRef(null);
  const pendingSettings = useRef({});
  const requestId = useRef(0);
  const wasActive = useRef(false);
  const modeRef = useRef('fullscreen');

  modeRef.current = mode;

  const loadLibrary = useCallback(async () => {
    setLibLoading(true);
    try {
      const d = await api('GET', '/api/record/list');
      setLib({ files: d.files || [], total: d.total || 0, total_bytes: d.total_bytes || 0 });
    } catch (e) {
      // 列表加载失败不许静默：录完却看不到成品，用户会以为录丢了
      message.error(`录制文件列表加载失败：${e?.message || '请稍后重试'}`);
    } finally {
      setLibLoading(false);
    }
  }, [message]);

  /* 页签：全屏/窗口/区域 = 录制工作区；「录制文件」= 历史列表（换视图而不是往下堆） */
  const switchView = (v) => {
    if (v === 'library') {
      setShowLib(true);
      loadLibrary();
      return;
    }
    setShowLib(false);
    setMode(v);
  };

  const loadMonitors = useCallback(async () => {
    try {
      const d = await api('GET', '/api/record/monitors');
      setMonData(d.monitors || []);
      setSelMonitor((prev) => (prev >= 0 ? prev : 0));
    } catch { /* ignore */ }
  }, []);

  const loadWindows = useCallback(async () => {
    setWinLoading(true);
    try {
      const d = await api('GET', '/api/record/windows');
      setWinData(d.windows || []);
    } catch { /* ignore */ } finally {
      setWinLoading(false);
    }
  }, []);

  const load = useCallback(async () => {
    try {
      const d = await api('GET', '/api/record/config');
      setCfg(d);
      setState(d.state || { state: 'idle' });
      wasActive.current = !!d.state && d.state.state !== 'idle';
      setOutDir((prev) => prev || d.record?.output_dir || d.default_dir || '');
      setSelMonitor((prev) => (prev >= 0 ? prev : Math.max(0, d.record?.monitor ?? 0)));
      if (!(d.monitors || []).length) loadMonitors();
    } catch (e) {
      message.error(e.message || '加载失败');
    }
  }, [loadMonitors, message]);

  useEffect(() => { load(); loadMonitors(); loadLibrary(); }, [load, loadMonitors, loadLibrary]);
  useEffect(() => { if (mode === 'window') loadWindows(); }, [mode, loadWindows]);

  const refreshStatus = useCallback(async () => {
    const id = ++requestId.current;
    const d = await api('GET', '/api/record/status');
    if (id !== requestId.current) return;
    setState(d);
    if (d.state !== 'idle') {
      setReview(null);
      setShowLib(false);
    } else if (wasActive.current) {
      if (d.result === 'failed') {
        message.error(d.note || '录制失败，请检查保存目录');
      } else if (d.result === 'saved') {
        if (d.note) message.info(d.note);
        else message.success('录制已保存');
        if (d.saved_file?.id) setReview(d.saved_file);
        loadLibrary();
      }
    }
    wasActive.current = d.state !== 'idle';
  }, [message, loadLibrary]);

  const configReady = !!cfg;
  const tracking = state.state === 'recording' && !!state.zoom_percent;
  useEffect(() => {
    if (!configReady) return undefined;
    let fails = 0;
    let busy = false;
    const t = setInterval(async () => {
      if (busy || (document.hidden && state.state === 'idle')) return;
      busy = true;
      try {
        await refreshStatus();
        fails = 0;
      } catch (e) {
        if (++fails === 3 && state.state !== 'idle') {
          message.error(`录制状态查询失败，正在重试。${e?.message || ''}`);
        }
      } finally {
        busy = false;
      }
    }, state.state === 'idle' ? 2000 : tracking ? 200 : 500);
    return () => clearInterval(t);
  }, [configReady, tracking, state.state, message, refreshStatus]);

  /* 首屏骨架防闪：/api/record/config 首次要探测 ffmpeg +
     枚举显示器截图，几百毫秒很正常；一旦铺出来至少停 460ms，不再眨眼 */
  const cfgSkel = useSkeleton(!cfg, { minShow: 460 });

  const patch = (fields) => setCfg((c) => ({ ...c, record: { ...c.record, ...fields } }));
  const persist = (fields) => {
    patch(fields);
    Object.assign(pendingSettings.current, fields);
    clearTimeout(outDirTimer.current);
    outDirTimer.current = setTimeout(() => {
      // 保存失败至少要出声：静默吞掉会让参数「改了但没存上」变成玄学
      const record = pendingSettings.current;
      pendingSettings.current = {};
      api('POST', '/api/settings', { record })
        .catch((e) => message.error(`录制参数保存失败：${e?.message || '请稍后重试'}`));
    }, 400);
  };

  const pickFolder = async () => {
    try {
      if (window.pywebview?.api?.pick_folder) {
        const r = await window.pywebview.api.pick_folder(outDir || '');
        const dir = Array.isArray(r) ? r[0] : r;
        if (dir) applyDir(dir);
      }
    } catch { /* ignore */ }
  };
  const applyDir = (dir) => {
    const v = String(dir || '').trim();
    if (!v) return;
    setOutDir(v);
    try { localStorage.setItem('vigil_record_outdir', v); } catch { /* ignore */ }
    persist({ output_dir: v });
  };

  const onAudio = async (kind, v) => {
    if (!v) { persist({ [kind]: false }); return; }
    if (cfg.speaker_available) { persist({ [kind]: true }); return; }
    setSpkInstalling(true);
    try {
      const r = await api('POST', '/api/record/install-speaker', {});
      if (r.ok) {
        message.success(r.message || '扬声器采集组件安装成功');
        await load();
        persist({ [kind]: true });
      } else {
        message.error(r.message || '安装失败');
      }
    } catch (e) {
      message.error(e.message || '安装失败');
    } finally {
      setSpkInstalling(false);
    }
  };

  const start = async () => {
    if (starting || state.state !== 'idle') return;
    const m = modeRef.current;
    if (m === 'window' && !selHwnd) {
      message.warning('请先在左侧选择要录制的窗口');
      return;
    }
    setStarting(true);
    try {
      const body = {
        mode: m === 'fullscreen' ? 'screen' : m,
        monitor: m === 'fullscreen' ? selMonitor : null,
        window_hwnd: m === 'window' ? selHwnd : 0,
        dark: document.documentElement.dataset.theme === 'dark',
        live_preview: livePreview,
        review: true,
        fps: cfg.record.fps,
        delay: cfg.record.delay,
        limit_sec: cfg.record.limit_sec || 0,
        zoom_percent: cfg.record.zoom_percent || 0,
        mic: cfg.record.mic,
        mic_device: cfg.record.mic_device || '',
        speaker: !!cfg.record.speaker,
        show_click: cfg.record.show_click !== false,
        show_keys: cfg.record.show_keys !== false,
        // 采集链参数一并带上：页面上的即时改动即使还没落库也按当前选择录
        engine: cfg.record.engine || 'auto',
        encoder: cfg.record.encoder || 'auto',
        quality: cfg.record.quality || 'balanced',
        max_mbps: cfg.record.max_mbps ?? 0,
        segment_sec: cfg.record.segment_sec ?? 300,
        output_dir: outDir || '',
      };
      const res = await api('POST', '/api/record/start', body);
      if (res.state === 'selecting') message.info('请在屏幕上框选区域，点「开始录制」确认');
      wasActive.current = true;
      await refreshStatus();
    } catch (e) {
      message.error(e.message || '无法开始录制');
    } finally {
      setStarting(false);
    }
  };

  const changeZoom = async (zoom_percent) => {
    try {
      await api('POST', '/api/record/zoom', { zoom_percent });
      await refreshStatus();
    } catch (e) {
      message.error(e.message || '切换跟随放大失败');
    }
  };

  const togglePause = async () => {
    try {
      await api('POST', '/api/record/pause', { paused: state.state === 'recording' });
      await refreshStatus();
    } catch (e) {
      message.error(e.message || '操作失败');
    }
  };

  const stop = async (discard) => {
    try {
      await api('POST', '/api/record/stop', { discard });
      await refreshStatus();
    } catch (e) {
      message.error(e.message || '操作失败');
    }
  };

  const openCapture = async (row) => {
    try {
      await api('POST', '/api/record/open', { id: row.id });
    } catch (e) {
      message.error(e.message || '无法打开录像');
    }
  };

  const sendRecordTo = (path, route) => {
    if (!go || !path) return;
    allowUserPath(path);
    go(`${route}?in=${encodeURIComponent(path)}`);
  };

  const recordNextMenu = (f) => ({
    items: [
      { key: '#/videos', label: '视频工具（压缩 / 剪辑 / 转 GIF）' },
      { key: '#/audio', label: '音频工具（提取音轨 / 降噪）' },
      { type: 'divider' },
      { key: '#/upload', label: '上传对象存储（生成分享链接）' },
      { key: '#/mshare', label: '手机快传（扫码下载）' },
      { key: '#/lan', label: '局域网互传' },
    ],
    onClick: ({ key }) => sendRecordTo(f.path, key),
  });

  const revealCapture = async (row) => {
    try {
      await api('POST', '/api/record/reveal', { path: row.path });
    } catch (e) {
      message.error(e.message || '无法定位文件');
    }
  };

  const removeCapture = (row) => {
    const run = async (permanent) => {
      try {
        const r = await api('POST', '/api/record/delete',
          { id: row.id, file: true, permanent: !!permanent });
        if ((r.blocked || []).length) {
          modal.confirm({
            title: '这个位置不支持回收站',
            content: `${r.blocked[0]?.reason || '无法移入回收站'}。永久删除后无法恢复，确定继续？`,
            okText: '永久删除',
            okButtonProps: { danger: true },
            onOk: () => run(true),
          });
          return;
        }
        message.success(r.file_removed ? '记录已删除，录像已移入回收站' : '记录已删除');
        loadLibrary();
      } catch (e) {
        message.error(e.message || '删除失败');
      }
    };
    modal.confirm({
      title: '删除这条录制记录？',
      content: `${row.name || row.id}${row.exists ? '：录像文件会移到回收站' : '（文件已不在磁盘上，只删记录）'}`,
      okText: '删除',
      okButtonProps: { danger: true },
      onOk: () => run(false),
    });
  };

  const installFfmpeg = async () => {
    if (installing) return;
    setInstalling(true);
    try {
      await api('POST', '/api/videos/ffmpeg/install', { method: 'auto' });
      for (let i = 0; i < 90; i += 1) {
        await new Promise((res) => setTimeout(res, 2000));
        const d = await api('GET', '/api/record/config').catch(() => null);
        if (d?.ffmpeg?.ok) { message.success('FFmpeg 安装成功'); await load(); return; }
      }
      message.warning('安装超时，请到「视频处理」页查看进度');
    } catch (e) {
      message.error(e.message || '安装失败');
    } finally {
      setInstalling(false);
    }
  };

  if (!cfg || cfgSkel) {
    return (
      <div className="page rec-screen">
        <RecSkeleton />
      </div>
    );
  }

  const active = state.state !== 'idle';
  const r = cfg.record;
  const ffmpegOk = !!cfg.ffmpeg?.ok;
  const canStart = !active && ffmpegOk && !spkInstalling;
  // 编码下拉只列「这台 ffmpeg 编译进的」硬件编码器；能不能真跑由后端实测探测
  const hwList = (cfg.capture?.encoders || []).filter((e) => e !== 'libx264');
  const encoderOpts = [
    { value: 'auto', label: 'H.264 · 自动' },
    ...HW_ENCODERS.filter(({ value }) => hwList.includes(value) || hwList.includes('h264_' + value)
      || value === r.encoder),
    { value: 'x264', label: 'H.264 · x264' },
  ];
  const qualityHint = {
    fast: '码率较低，适合长时间录屏后自己再剪',
    balanced: '兼顾文字清晰度和体积，适合日常录制',
    high: '适合放大查看细节或后期剪辑',
    ultra: '优先保留细节，编码负载和体积较高',
  }[r.quality || 'balanced'];
  const captureHint = !ffmpegOk ? '安装 FFmpeg 后才能探测采集能力'
    : cfg.capture?.ddagrab_available
      ? `本机有 ${(cfg.capture.ddagrab_monitors || []).length} 块屏幕支持桌面复制，高帧率录制建议优先使用。`
      : '本机桌面复制不可用（多为虚拟显示器驱动），已自动改用兼容采集';
  const startHotkey = r.record_hotkey_enabled !== false
    ? prettyHotkey(r.record_hotkey || 'ctrl+alt+r')
    : '';
  const live = ['recording', 'pausing', 'paused', 'resuming'].includes(state.state);
  const paused = state.state === 'paused';
  const source = mode === 'fullscreen' ? monData.find((m) => m.index === selMonitor)
    : mode === 'window' ? winData.find((w) => w.hwnd === selHwnd) : null;
  const [frameWidth, frameHeight] = state.frame_size || [];
  const saving = state.state === 'finalizing';
  const percent = saving ? state.zoom_progress : state.limit_sec && live
    ? Math.min(100, state.elapsed_ms / (10 * state.limit_sec)) : null;
  const liveText = {
    selecting: '请在屏幕上框选录制区域',
    countdown: state.countdown_left_ms > 0 ? `${Math.ceil(state.countdown_left_ms / 1000)} 秒后开始` : '准备录制…',
    recording: '录制中',
    pausing: '正在暂停…',
    paused: '已暂停',
    resuming: '正在继续…',
    finalizing: state.zoom_progress != null ? `正在渲染跟随放大 ${state.zoom_progress}%` : '正在保存…',
  }[state.state] || '';
  const SOURCE_LABEL = { ddagrab: '桌面复制', gdigrab: '兼容采集', pipe: '窗口跟踪', hwnd: '窗口跟踪' };
  const ENC_LABEL = { libx264: 'H.264 x264', h264_nvenc: 'H.264 NVENC', h264_amf: 'H.264 AMF',
    h264_qsv: 'H.264 QSV', av1_nvenc: 'AV1 NVENC', hevc_nvenc: 'H.265 NVENC' };
  const chain = state.pipeline || {};
  // 采集链 + 断线提示：自动续录过必须让人看见，否则「少了 30 秒」会变成无从查起的玄学
  const chainText = [
    chain.source ? `${SOURCE_LABEL[chain.source] || chain.source} · ${ENC_LABEL[chain.encoder] || chain.encoder || ''}` : '',
    state.segments ? `已写 ${state.segments} 段` : '',
    frameWidth ? `${frameWidth} × ${frameHeight}` : '',
    chain.fps ? `目标 ${chain.fps} fps` : '',
    chain.max_bps ? `上限 ${chain.max_bps / 1e6} Mbps` : '',
  ].filter(Boolean).join(' · ');

  return (
    <div className="page rec-screen">
      <PageHead
        icon={<VideoCameraAddOutlined />}
        title="屏幕录制"
        sub={active ? `${MODE_LABEL[state.mode] || '屏幕'}录制 · MP4` : '全屏 / 窗口 / 区域 · 倒计时与悬浮条控制 · MP4'}
        acts={!active && <Tag className="rec-engine-tag">{ffmpegOk ? 'FFmpeg 就绪' : '缺少 FFmpeg'}</Tag>}
        tools={!active && (
          <SegTabs
            items={[...MODES, LIB_TAB].map((m) => ({
              value: m.key, label: m.label, icon: m.icon, disabled: active,
            }))}
            value={showLib ? 'library' : mode}
            onChange={switchView}
            ariaLabel="录制模式与录制文件"
          />
        )}
      />

      {active && (
        <section className="rec-session card">
          <div className={`rec-live${paused ? ' paused' : ''}`}>
            <div className="rec-clock">
              <div className="rec-phase" role="status">
                <span className={`rec-live-dot ${state.state === 'recording' ? 'rec' : 'pick'}`} />
                {liveText}
              </div>
              {live && <div className="rec-elapsed">
                {fmtDur(state.elapsed_ms)}
                {!!state.limit_sec && <small> / {fmtDur(state.limit_sec * 1000)}</small>}
              </div>}
            </div>
            {live && (
              <div className="rec-commands">
                <Button size="large" onClick={togglePause} type={paused ? 'primary' : 'default'}
                  loading={!paused && state.state !== 'recording'}
                  icon={paused ? <PlayCircleOutlined /> : <PauseCircleOutlined />}>
                  {paused ? '继续' : '暂停'} <kbd>F9</kbd>
                </Button>
                <Button size="large" type={paused ? 'default' : 'primary'} icon={<span className="rec-stop-square" aria-hidden="true" />} onClick={() => stop(false)}>
                  停止并保存 <kbd>{STOP_KEY_LABEL}</kbd>
                </Button>
              </div>
            )}
            {!live && !saving && <Button icon={<CloseCircleOutlined />} onClick={() => stop(false)}>取消</Button>}
            {percent != null && <div className="rec-session-progress"><span style={{ width: `${percent}%` }} /></div>}
          </div>
          {live && (
            <div className="rec-monitoring">
              <div className="rec-focus">
                <h3><ZoomInOutlined /> 鼠标跟随放大</h3>
                <LivePreview enabled={state.preview_enabled && state.state === 'recording'}
                  frameSize={state.frame_size} viewport={state.viewport} />
                <ZoomControl value={state.zoom_percent} available={state.zoom_available} onChange={changeZoom} />
              </div>
              <div className="rec-details">
                <h3><SoundOutlined /> 音频电平</h3>
                {state.audio?.length ? state.audio.map((track) => <AudioMeter key={track.kind} track={track} refresh={refreshStatus} />)
                  : <span className="rec-note">本次仅录制画面</span>}
                <h3><VideoCameraAddOutlined /> 录制信息</h3>
                <span>{chainText || '正在连接采集设备…'}</span>
                {chain.fallback && <span className="rec-note">所选编码器不可用，已切换到 {ENC_LABEL[chain.encoder]}</span>}
                {state.segment_bytes > 0 && <span>视频分段已写入 {fmtBytes(state.segment_bytes)}</span>}
                <span>{state.limit_sec ? `再录 ${fmtDur(state.limit_sec * 1000 - state.elapsed_ms)} 自动保存` : '手动停止'}</span>
                <span className="rec-note">在悬浮条点「画笔」标注，右键或 Esc 退出画笔。右键点击悬浮条清空笔迹。</span>
              </div>
            </div>
          )}
          {state.note && <div className="rec-event">{state.note}</div>}
          {state.output && <div className="rec-destination"><FolderOpenOutlined />
            <span title={state.output}>{state.output}</span>
          </div>}
        </section>
      )}
      {!active && state.result === 'failed' && (
        <div className="rec-failure" role="alert">{state.note}</div>
      )}

      {!ffmpegOk && (
        <div className="rec-install">
          <span>录屏依赖 FFmpeg，可一键安装（约 1–3 分钟）。</span>
          <span className="rec-install-actions">
            <Button size="small" type="primary" loading={installing} onClick={installFfmpeg}>
              {installing ? '安装中…' : '一键安装'}
            </Button>
            <Button size="small" onClick={load}>重新检测</Button>
          </span>
        </div>
      )}

      {!showLib && !active && (
      <div className="rec-split">
        <section className="rec-preview card">
          <div className="rec-card-head">
            <span className="rec-card-title">
              {mode === 'fullscreen' && '选择屏幕'}
              {mode === 'window' && '选择窗口'}
              {mode === 'region' && '框选区域'}
            </span>
            {mode === 'fullscreen' && (
              <Button size="small" type="text" icon={<ReloadOutlined />}
                disabled={active} onClick={loadMonitors}>刷新</Button>
            )}
            {mode === 'window' && (
              <Button size="small" type="text" icon={<ReloadOutlined />}
                disabled={active || winLoading} onClick={loadWindows}>刷新</Button>
            )}
          </div>

          {mode === 'fullscreen' && (
            <div className="rec-mon-list">
              {monData.map((m) => (
                <button key={m.index} type="button"
                  className={`rec-mon ${selMonitor === m.index ? 'on' : ''}`}
                  disabled={active}
                  onClick={() => { setSelMonitor(m.index); persist({ monitor: m.index }); }}>
                  {/* 真实宽高比：预览框必须按屏幕自身比例走。
                      写死 16/9 会让 16:10 / 带鱼屏 / 竖屏又被拉伸一次。 */}
                  <div className="rec-mon-shot"
                    style={m.w && m.h ? { aspectRatio: `${m.w} / ${m.h}` } : undefined}>
                    {m.preview
                      ? <img src={`data:image/jpeg;base64,${m.preview}`}
                          alt={`屏幕 ${m.index + 1}`} draggable={false} />
                      : <span className="rec-mon-fallback">{m.w}×{m.h}</span>}
                    <span className="rec-mon-check" aria-hidden>
                      {selMonitor === m.index && <svg width="14" height="14" viewBox="0 0 16 16">
                        <path d="M3.5 8 6.5 11 12.5 5" fill="none" stroke="currentColor"
                          strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" />
                      </svg>}
                    </span>
                  </div>
                  <div className="rec-mon-cap">
                    <b>屏幕 {m.index + 1}{m.primary ? ' · 主屏' : ''}</b>
                    <i>{m.w}×{m.h}{m.refresh_hz ? ` · ${m.refresh_hz} Hz` : ''}</i>
                  </div>
                </button>
              ))}
            </div>
          )}

          {mode === 'window' && (
            <div className="rec-win-list">
              {winLoading && <div className="rec-empty">正在枚举窗口…</div>}
              {!winLoading && winData.length === 0 && (
                <div className="rec-empty">未枚举到可录制窗口</div>
              )}
              {winData.map((w) => (
                <button key={w.hwnd} type="button"
                  className={`rec-win ${selHwnd === w.hwnd ? 'on' : ''}`}
                  disabled={active}
                  onClick={() => setSelHwnd(w.hwnd)}>
                  {w.icon
                    ? <img className="rec-win-icon" src={`data:image/png;base64,${w.icon}`} alt="" draggable={false} />
                    : <span className="rec-win-icon rec-win-icon-empty">{w.title.slice(0, 1)}</span>}
                  <span className="rec-win-title" title={w.title}>{w.title}</span>
                </button>
              ))}
            </div>
          )}

          {mode === 'region' && (
            <div className="rec-region">
              <span className="rec-region-icon"><CameraOutlined /></span>
              <p>点「开始录制」后拖出区域</p>
              <span>松手后在悬浮条确认，可随时重新框选</span>
            </div>
          )}

          <footer className="rec-preview-foot">
            {mode === 'fullscreen' && '开始后先倒计时，再录制所选屏幕'}
            {mode === 'window' && '录制中窗口移动会自动跟踪'}
            {mode === 'region' && '最小 32×32，可跨屏框选'}
          </footer>
        </section>

        <section className="rec-config card">
          <div className="rec-card-head">
            <span className="rec-card-title">录制参数</span>
            <DeviceCheck options={{ ...r, output_dir: outDir, width: source?.w, height: source?.h }} />
          </div>

          <div className="rec-fields">
            <div className="rec-field">
              <label>场景预设</label>
              <ScenePresets record={r} onChange={persist} zoomAvailable={state.zoom_available} />
              <div className="rec-note">调整帧率、画质、点击提示和跟随放大，保留当前音源</div>
            </div>
            <div className="rec-field">
              <Checkbox checked={livePreview} onChange={(e) => setLivePreview(e.target.checked)}>
                录制时显示实时预览
              </Checkbox>
            </div>
            <div className="rec-field">
              <label>倒计时</label>
              <div className="rec-seg">
                {[0, 3, 5, 8].map((d) => (
                  <button key={d} type="button" className={Number(r.delay) === d ? 'on' : ''}
                    disabled={active} onClick={() => persist({ delay: d })}>
                    {d === 0 ? '关' : `${d}s`}
                  </button>
                ))}
              </div>
            </div>

            <div className="rec-field">
              <label><ZoomInOutlined /> 鼠标跟随放大</label>
              <ZoomControl value={r.zoom_percent} available={state.zoom_available}
                onChange={(zoom_percent) => persist({ zoom_percent })} />
            </div>

            <div className="rec-field">
              <label>自动停止</label>
              <div className="rec-inline">
                <Checkbox checked={!!r.limit_sec} disabled={active}
                  onChange={(e) => persist({ limit_sec: e.target.checked ? 1800 : 0 })}>
                  {r.limit_sec ? '录满' : '按时长停止并保存'}
                </Checkbox>
                {!!r.limit_sec && <>
                  <InputNumber aria-label="录制分钟数" size="small" min={1} max={1440}
                    precision={0} disabled={active} value={r.limit_sec / 60}
                    onChange={(v) => { if (v) persist({ limit_sec: v * 60 }); }} />
                  <span>分钟后保存</span>
                </>}
              </div>
              {!!r.limit_sec && <div className="rec-note">倒计时和暂停时间不计入录制时长</div>}
            </div>

            <FrameRateControl value={r.fps} rates={cfg.frame_rates} mode={mode}
              refresh={source?.refresh_hz} disabled={active} onChange={fps => persist({ fps })} />

            <div className="rec-field">
              <label>画质</label>
              <div className="rec-seg">
                {QUALITY_OPTS.map((q) => (
                  <button key={q.value} type="button"
                    className={(r.quality || 'balanced') === q.value ? 'on' : ''}
                    disabled={active} onClick={() => persist({ quality: q.value })}>
                    {q.label}
                  </button>
                ))}
              </div>
              <div className="rec-note">{qualityHint}</div>
            </div>

            <div className="rec-field">
              <label>采集 / 编码</label>
              <div className="rec-inline">
                <Select size="small" style={{ minWidth: 108 }} disabled={active}
                  value={r.engine || 'auto'}
                  onChange={(v) => persist({ engine: v })}
                  options={ENGINE_OPTS} />
                <Select size="small" aria-label="视频编码" style={{ minWidth: 134 }} disabled={active}
                  value={r.encoder || 'auto'}
                  onChange={(v) => persist({ encoder: v })}
                  options={encoderOpts} />
              </div>
              <div className="rec-note">{captureHint}</div>
              {['av1_nvenc', 'hevc_nvenc'].includes(r.encoder) &&
                <div className="rec-note">接收方需要支持相应解码格式。跨设备分享建议使用 H.264。</div>}
            </div>

            <StorageBudget record={r} source={source} onChange={persist} />

            <div className="rec-field">
              <label>分段</label>
              <div className="rec-seg">
                {SEGMENT_OPTS.map((s) => (
                  <button key={s.value} type="button"
                    className={Number(r.segment_sec ?? 300) === s.value ? 'on' : ''}
                    disabled={active} onClick={() => persist({ segment_sec: s.value })}>
                    {s.label}
                  </button>
                ))}
              </div>
              <div className="rec-note">
                定时分段可减少意外中断时的损失。暂停时也会另存一段，最终合成一个 MP4。
              </div>
            </div>

            <div className="rec-field">
              <label><SoundOutlined /> 声音</label>
              <div className="rec-checks">
                <Tooltip title={cfg.speaker_available ? '录制电脑播放的声音' : '首次使用需安装采集组件'}>
                  <Checkbox checked={!!r.speaker} disabled={active || spkInstalling}
                    onChange={(e) => onAudio('speaker', e.target.checked)}>
                    {spkInstalling ? '扬声器（安装中…）' : '扬声器'}
                  </Checkbox>
                </Tooltip>
                <Checkbox checked={!!r.mic} disabled={active || spkInstalling}
                  onChange={(e) => onAudio('mic', e.target.checked)}>
                  麦克风
                </Checkbox>
              </div>
              {r.mic && (cfg.mic_devices || []).length > 0 && (
                <Select size="small" style={{ width: '100%' }}
                  disabled={active} aria-label="麦克风设备"
                  value={r.mic_device || (cfg.mic_devices || [])[0]}
                  onChange={(v) => persist({ mic_device: v })}
                  options={(cfg.mic_devices || []).map((d) => ({ value: d, label: d }))} />
              )}
              {r.mic && (!cfg.mic_devices?.length || (r.mic_device && !cfg.mic_devices.includes(r.mic_device))) && (
                <div className="rec-note">麦克风不可用，请连接设备后刷新或重新选择
                  <Button type="link" size="small" onClick={load} disabled={active}>刷新</Button>
                </div>
              )}
            </div>

            <div className="rec-field">
              <label>操作提示</label>
              <div className="rec-checks">
                <Checkbox checked={r.show_click !== false} disabled={active}
                  onChange={(e) => persist({ show_click: e.target.checked })}>
                  点击高亮
                </Checkbox>
                <Checkbox checked={r.show_keys !== false} disabled={active}
                  onChange={(e) => persist({ show_keys: e.target.checked })}>
                  按键显示
                </Checkbox>
              </div>
              <div className="rec-note">仅在点击 / 按键时出现，不常驻遮挡</div>
            </div>

            <div className="rec-field">
              <label>保存位置</label>
              <div className="rec-dir">
                <Input size="middle" value={outDir} disabled={active}
                  onChange={(e) => applyDir(e.target.value)}
                  placeholder="录制文件保存目录" />
                <Tooltip title="选择文件夹">
                  <Button icon={<FolderOpenOutlined />} disabled={active} onClick={pickFolder} />
                </Tooltip>
              </div>
            </div>
          </div>

          <div className="rec-actions">
            <Button type="primary" block size="large" className="rec-start"
              icon={<PlayCircleOutlined />} loading={starting}
              disabled={!canStart} onClick={start}>
              开始录制
            </Button>
            <div className="rec-actions-hint">
              {!ffmpegOk && '请先安装 FFmpeg'}
              {ffmpegOk && !active && (
                <>
                  {startHotkey
                    ? <>按 <kbd>{startHotkey}</kbd> 也可开始 · <kbd>{STOP_KEY_LABEL}</kbd> 结束 / 取消</>
                    : <><kbd>F9</kbd> 暂停 / 继续 · <kbd>{STOP_KEY_LABEL}</kbd> 结束 / 取消</>}
                </>
              )}
            </div>
          </div>
        </section>
      </div>
      )}

      {showLib && !active && (
        <section className="rec-lib-screen">
        <div className="rec-lib card">
        <div className="rec-card-head">
          <span className="rec-card-title">录制文件</span>
          <span className="rec-lib-stats">
            {lib.total > 0
              ? <>共 <b>{lib.total}</b> 个 · {fmtBytes(lib.total_bytes)}</>
              : '还没有录制文件'}
            {lib.total > lib.files.length && lib.files.length > 0
              ? ` · 仅列出最近 ${lib.files.length} 个` : ''}
          </span>
          <Button size="small" type="text" icon={<ReloadOutlined />}
            loading={libLoading} onClick={loadLibrary}>刷新</Button>
        </div>
        {lib.files.length === 0 && !libLoading && (
          <div className="rec-empty">录完一段后成品会自动出现在这里，可播放、定位或删除（删除进回收站）</div>
        )}
        {lib.files.length > 0 && (
          <div className="rec-lib-list">
            {lib.files.map((f) => (
              <div key={f.id} className={`rec-lib-row${f.exists ? '' : ' missing'}`}>
                <span className="rec-lib-ico"><VideoCameraAddOutlined /></span>
                <span className="rec-lib-main">
                  <span className="rec-lib-name" title={f.path}>{f.name || f.id}</span>
                  <span className="rec-lib-meta">
                    {fmtDur(f.duration_ms)} · {fmtBytes(f.size)}
                    {' · '}{MODE_LABEL[f.mode] || '录制'}
                    {f.created_at ? ` · ${fmtWhen(f.created_at)}` : ''}
                  </span>
                </span>
                {!f.exists && <Tag className="rec-lib-tag">文件已不在</Tag>}
                <span className="rec-lib-acts">
                  <Tooltip title="预览与裁剪">
                    <Button size="small" type="text" icon={<ScissorOutlined />} aria-label="预览与裁剪"
                      disabled={!f.exists} onClick={() => setReview(f)} />
                  </Tooltip>
                  <Tooltip title="用系统播放器打开">
                    <Button size="small" type="text" icon={<PlayCircleOutlined />}
                      disabled={!f.exists} onClick={() => openCapture(f)} />
                  </Tooltip>
                  <Tooltip title="在资源管理器中定位">
                    <Button size="small" type="text" icon={<FolderOpenOutlined />}
                      disabled={!f.exists} onClick={() => revealCapture(f)} />
                  </Tooltip>
                  {go && (
                    <Dropdown menu={recordNextMenu(f)} trigger={['click']} disabled={!f.exists || !f.path}>
                      <Tooltip title="发往其他工具继续处理">
                        <Button size="small" type="text" icon={<SendOutlined />} aria-label="发往其他工具"
                          disabled={!f.exists || !f.path} />
                      </Tooltip>
                    </Dropdown>
                  )}
                  <Tooltip title="删除记录（录像移入回收站）">
                    <Button size="small" type="text" danger icon={<DeleteOutlined />}
                      onClick={() => removeCapture(f)} />
                  </Tooltip>
                </span>
              </div>
            ))}
          </div>
        )}
        </div>
        </section>
      )}
      {review && <RecordingReview key={review.id} file={review} onClose={() => setReview(null)}
        onOpen={() => openCapture(review)} onReveal={() => revealCapture(review)}
        onSend={go ? (route) => { setReview(null); sendRecordTo(review.path, route); } : null}
        onSaved={(file) => { setReview(file); loadLibrary(); }} />}
    </div>
  );
}
