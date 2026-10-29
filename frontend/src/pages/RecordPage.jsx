import React, { useCallback, useEffect, useRef, useState } from 'react';
import { App as AntApp, Button, Checkbox, Input, Select, Tag, Tooltip } from 'antd';
import {
  CameraOutlined, CloseCircleOutlined, DeleteOutlined, FolderOpenOutlined, HistoryOutlined,
  PlayCircleOutlined, ReloadOutlined, SoundOutlined, StopOutlined, VideoCameraAddOutlined,
  WindowsOutlined,
} from '@ant-design/icons';
import dayjs from 'dayjs';
import { api } from '../lib/api.js';
import { useSkeleton } from '../lib/ui.jsx';
import { prettyHotkey } from '../components/HotkeyInput.jsx';
import PageHead from '../components/PageHead.jsx';
import SegTabs from '../components/SegTabs.jsx';
import { fmtBytes } from './upload/constants.jsx';
import '../styles/record.css';

const fmtDur = (ms) => {
  const s = Math.max(0, Math.round((ms || 0) / 1000));
  return `${String(Math.floor(s / 60)).padStart(2, '0')}:${String(s % 60).padStart(2, '0')}`;
};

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
  { value: 'nvenc', label: '编码：NVENC' },
  { value: 'amf', label: '编码：AMF' },
  { value: 'qsv', label: '编码：QSV' },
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
export default function RecordPage() {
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
  const [showLib, setShowLib] = useState(false);
  const [selMonitor, setSelMonitor] = useState(0);
  const [selHwnd, setSelHwnd] = useState(0);
  const [lib, setLib] = useState({ files: [], total: 0, total_bytes: 0 });
  const [libLoading, setLibLoading] = useState(false);
  const outDirTimer = useRef(null);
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
      setOutDir((prev) => prev || d.record?.output_dir || d.default_dir || '');
      setSelMonitor((prev) => (prev >= 0 ? prev : Math.max(0, d.record?.monitor ?? 0)));
      if (!(d.monitors || []).length) loadMonitors();
    } catch (e) {
      message.error(e.message || '加载失败');
    }
  }, [loadMonitors, message]);

  useEffect(() => { load(); loadMonitors(); loadLibrary(); }, [load, loadMonitors, loadLibrary]);
  useEffect(() => { if (mode === 'window') loadWindows(); }, [mode, loadWindows]);

  useEffect(() => {
    if (state.state === 'idle') return undefined;
    let fails = 0;
    const t = setInterval(async () => {
      try {
        const d = await api('GET', '/api/record/status');
        fails = 0;
        setState(d);
        if (d.state !== 'idle') setShowLib(false);   // 热键开录：回到录制视图看状态
        if (d.state === 'idle') {
          if (d.check && d.check.ok === false) {
            message.error('录制产物校验未通过：没有有效画面');
          } else {
            message.success('录制已保存 · 已打开所在目录');
          }
          loadLibrary();
        }
      } catch (e) {
        // 轮询失败不许静默（对照 FilesPage/AutoPage 的口径）：连续 3 次
        // 读不到状态就收尾报错——吞掉的话后端重启后界面永远停在「录制中」
        fails += 1;
        if (fails >= 3) {
          clearInterval(t);
          setState({ state: 'idle' });
          message.error(`录制状态查询失败：${e?.message || '后端可能已重启'}，请到输出目录确认录像文件`);
        }
      }
    }, 1000);
    return () => clearInterval(t);
  }, [state.state, message, loadLibrary]);

  /* 首屏骨架防闪（同 NovelWorkspace）：/api/record/config 首次要探测 ffmpeg +
     枚举显示器截图，几百毫秒很正常；一旦铺出来至少停 460ms，不再眨眼 */
  const cfgSkel = useSkeleton(!cfg, { minShow: 460 });

  const patch = (fields) => setCfg((c) => ({ ...c, record: { ...c.record, ...fields } }));
  const persist = (fields) => {
    patch(fields);
    clearTimeout(outDirTimer.current);
    outDirTimer.current = setTimeout(() => {
      // 保存失败至少要出声：静默吞掉会让参数「改了但没存上」变成玄学
      api('POST', '/api/settings', { record: fields })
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

  const onSpeaker = async (v) => {
    if (!v) { persist({ speaker: false }); return; }
    if (cfg.speaker_available) { persist({ speaker: true }); return; }
    setSpkInstalling(true);
    try {
      const r = await api('POST', '/api/record/install-speaker', {});
      if (r.ok) {
        message.success(r.message || '扬声器采集组件安装成功');
        setCfg((c) => ({ ...c, speaker_available: true }));
        persist({ speaker: true });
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
        fps: cfg.record.fps,
        delay: cfg.record.delay,
        mic: cfg.record.mic,
        mic_device: cfg.record.mic_device || '',
        speaker: !!cfg.record.speaker,
        show_click: cfg.record.show_click !== false,
        show_keys: cfg.record.show_keys !== false,
        // 采集链参数一并带上：页面上的即时改动即使还没落库也按当前选择录
        engine: cfg.record.engine || 'auto',
        encoder: cfg.record.encoder || 'auto',
        quality: cfg.record.quality || 'balanced',
        segment_sec: cfg.record.segment_sec ?? 300,
        output_dir: outDir || '',
      };
      const res = await api('POST', '/api/record/start', body);
      const stopTip = `${STOP_KEY_LABEL} 结束`;
      message.success(res.state === 'selecting'
        ? '请在屏幕上框选区域，点「开始录制」确认'
        : cfg.record.delay > 0
          ? `${cfg.record.delay} 秒后开始录制（${stopTip}）`
          : `录制已开始（${stopTip}）`);
      const d = await api('GET', '/api/record/status');
      setState(d);
    } catch (e) {
      message.error(e.message || '无法开始录制');
    } finally {
      setStarting(false);
    }
  };

  const stop = async (discard) => {
    try {
      await api('POST', '/api/record/stop', { discard });
      const d = await api('GET', '/api/record/status');
      setState(d);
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
  const canStart = !active && ffmpegOk;
  // 编码下拉只列「这台 ffmpeg 编译进的」硬件编码器；能不能真跑由后端实测探测
  const hwList = (cfg.capture?.encoders || []).filter((e) => e !== 'libx264');
  const encoderOpts = [
    { value: 'auto', label: '编码：自动' },
    { value: 'x264', label: '编码：x264' },
    ...HW_ENCODERS.filter((o) => hwList.some((e) => e.endsWith(o.value))),
  ];
  const qualityHint = {
    fast: '码率较低，适合长时间录屏后自己再剪',
    balanced: '默认：清晰且体积可控（恒定质量 CRF/CQ 21）',
    high: '高压缩质量，适合要发出去或放大看的素材（CRF/CQ 18-20）',
    ultra: '接近无损：N 卡显存直达 + 恒定质量 CQ 17（体积大，弱 CPU 慎选）',
  }[r.quality || 'balanced'];
  const captureHint = !ffmpegOk ? '安装 FFmpeg 后才能探测采集能力'
    : cfg.capture?.ddagrab_available
      ? `本机支持桌面复制（${(cfg.capture.ddagrab_monitors || []).length} 块屏），优先用它：不掉帧、GPU 窗口也清楚`
      : '本机桌面复制不可用（多为虚拟显示器驱动），已自动改用兼容采集';
  const startHotkey = r.record_hotkey_enabled !== false
    ? prettyHotkey(r.record_hotkey || 'ctrl+alt+r')
    : '';
  const liveText = {
    selecting: '请在屏幕上框选录制区域',
    countdown: `${Math.ceil((state.countdown_left_ms || 0) / 1000)} 秒后开始`,
    recording: `录制中 ${fmtDur(state.elapsed_ms)}`,
    finalizing: '正在保存…',
  }[state.state] || '';
  const SOURCE_LABEL = { ddagrab: '桌面复制', gdigrab: '兼容采集', pipe: '窗口跟踪', hwnd: '窗口跟踪' };
  const ENC_LABEL = { libx264: 'x264', h264_nvenc: 'NVENC', h264_amf: 'AMF', h264_qsv: 'QSV' };
  const chain = state.pipeline || {};
  // 采集链 + 断线提示：自动续录过必须让人看见，否则「少了 30 秒」会变成无从查起的玄学
  const chainText = [
    chain.source ? `${SOURCE_LABEL[chain.source] || chain.source} · ${ENC_LABEL[chain.encoder] || chain.encoder || ''}` : '',
    state.segments ? `已写 ${state.segments} 段` : '',
    state.note || '',
  ].filter(Boolean).join(' · ');

  return (
    <div className="page rec-screen">
      <PageHead
        icon={<VideoCameraAddOutlined />}
        title="屏幕录制"
        sub="全屏 / 窗口 / 区域 · 倒计时与悬浮条控制 · H.264 MP4"
        acts={ffmpegOk
          ? <Tag color="green" className="rec-engine-tag">FFmpeg 就绪</Tag>
          : <Tag color="orange" className="rec-engine-tag">缺少 FFmpeg</Tag>}
        tools={(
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
        <div className="rec-live">
          <span className={`rec-live-dot ${state.state === 'recording' || state.state === 'finalizing' ? 'rec' : 'pick'}`} />
          <b>{liveText}</b>
          <span className="rec-live-spacer" />
          {(state.state === 'countdown' || state.state === 'selecting') && (
            <Button size="small" icon={<CloseCircleOutlined />} onClick={() => stop(true)}>取消</Button>
          )}
          {state.state === 'recording' && (
            <Button size="small" danger icon={<StopOutlined />} onClick={() => stop(false)}>停止</Button>
          )}
          {/* 这次实际用了哪条采集/编码链、有没有断过——出问题时不用猜，当场看得见 */}
          {!!chainText && <span className="rec-chain">{chainText}</span>}
          <span className="rec-live-hint">
            <kbd>{STOP_KEY_LABEL}</kbd> 结束
            {startHotkey ? <> · <kbd>{startHotkey}</kbd> 开关</> : null}
          </span>
        </div>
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

      {!showLib && (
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
                    <span className="rec-mon-check" aria-hidden />
                  </div>
                  <div className="rec-mon-cap">
                    <b>屏幕 {m.index + 1}{m.primary ? ' · 主屏' : ''}</b>
                    <i>{m.w}×{m.h}</i>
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
          </div>

          <div className="rec-fields">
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
              <label>帧率</label>
              <div className="rec-seg">
                {[24, 30, 60].map((f) => (
                  <button key={f} type="button" className={Number(r.fps) === f ? 'on' : ''}
                    disabled={active} onClick={() => persist({ fps: f })}>
                    {f} fps
                  </button>
                ))}
              </div>
            </div>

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
                <Select size="small" style={{ minWidth: 108 }} disabled={active}
                  value={r.encoder || 'auto'}
                  onChange={(v) => persist({ encoder: v })}
                  options={encoderOpts} />
              </div>
              <div className="rec-note">{captureHint}</div>
            </div>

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
                分段只在断电/程序被杀时少丢一点内容，成品仍是单个文件、合并不重编码
              </div>
            </div>

            <div className="rec-field">
              <label><SoundOutlined /> 声音</label>
              <div className="rec-checks">
                <Tooltip title={cfg.speaker_available ? '录制电脑播放的声音' : '首次使用需安装采集组件'}>
                  <Checkbox checked={!!r.speaker} disabled={active || spkInstalling}
                    onChange={(e) => onSpeaker(e.target.checked)}>
                    {spkInstalling ? '扬声器（安装中…）' : '扬声器'}
                  </Checkbox>
                </Tooltip>
                <Checkbox checked={!!r.mic} disabled={active}
                  onChange={(e) => persist({ mic: e.target.checked })}>
                  麦克风
                </Checkbox>
              </div>
              {r.mic && (cfg.mic_devices || []).length > 1 && (
                <Select size="small" style={{ width: '100%' }}
                  value={r.mic_device || (cfg.mic_devices || [])[0]}
                  onChange={(v) => persist({ mic_device: v })}
                  options={(cfg.mic_devices || []).map((d) => ({ value: d, label: d }))} />
              )}
              {r.mic && !(cfg.mic_devices || []).length && (
                <div className="rec-note">未枚举到麦克风设备</div>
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
              {active ? '录制进行中' : '开始录制'}
            </Button>
            <div className="rec-actions-hint">
              {!ffmpegOk && '请先安装 FFmpeg'}
              {ffmpegOk && !active && (
                <>
                  {startHotkey
                    ? <>按 <kbd>{startHotkey}</kbd> 也可开始 · <kbd>{STOP_KEY_LABEL}</kbd> 结束 / 取消</>
                    : <>按 <kbd>{STOP_KEY_LABEL}</kbd> 可随时结束 / 取消</>}
                </>
              )}
              {ffmpegOk && active && (
                <>按 <kbd>{STOP_KEY_LABEL}</kbd> 可随时结束 / 取消</>
              )}
            </div>
          </div>
        </section>
      </div>
      )}

      {showLib && (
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
                  <Tooltip title="用系统播放器打开">
                    <Button size="small" type="text" icon={<PlayCircleOutlined />}
                      disabled={!f.exists} onClick={() => openCapture(f)} />
                  </Tooltip>
                  <Tooltip title="在资源管理器中定位">
                    <Button size="small" type="text" icon={<FolderOpenOutlined />}
                      disabled={!f.exists} onClick={() => revealCapture(f)} />
                  </Tooltip>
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
    </div>
  );
}
