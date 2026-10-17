import React, { useCallback, useEffect, useRef, useState } from 'react';
import { App as AntApp, Button, Checkbox, Input, Select, Tag, Tooltip } from 'antd';
import {
  CameraOutlined, CloseCircleOutlined, FolderOpenOutlined, PlayCircleOutlined,
  ReloadOutlined, SoundOutlined, StopOutlined, VideoCameraAddOutlined, WindowsOutlined,
} from '@ant-design/icons';
import { api } from '../lib/api.js';
import { prettyHotkey } from '../components/HotkeyInput.jsx';
import PageHead from '../components/PageHead.jsx';
import SegTabs from '../components/SegTabs.jsx';
import '../styles/record.css';

const fmtDur = (ms) => {
  const s = Math.max(0, Math.round((ms || 0) / 1000));
  return `${String(Math.floor(s / 60)).padStart(2, '0')}:${String(s % 60).padStart(2, '0')}`;
};

/** 结束录制：录制浮层内写死 F10（VK_F10） */
const STOP_KEY_LABEL = 'F10';

const MODES = [
  { key: 'fullscreen', label: '全屏', icon: <VideoCameraAddOutlined /> },
  { key: 'window', label: '窗口', icon: <WindowsOutlined /> },
  { key: 'region', label: '区域', icon: <CameraOutlined /> },
];

/** 工具箱 · 屏幕录制工作台：模式 + 预览/参数 双栏（与截图 OCR 同构） */
export default function RecordPage() {
  const { message } = AntApp.useApp();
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
  const [selMonitor, setSelMonitor] = useState(0);
  const [selHwnd, setSelHwnd] = useState(0);
  const outDirTimer = useRef(null);
  const modeRef = useRef('fullscreen');

  modeRef.current = mode;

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

  useEffect(() => { load(); loadMonitors(); }, [load, loadMonitors]);
  useEffect(() => { if (mode === 'window') loadWindows(); }, [mode, loadWindows]);

  useEffect(() => {
    if (state.state === 'idle') return undefined;
    let fails = 0;
    const t = setInterval(async () => {
      try {
        const d = await api('GET', '/api/record/status');
        fails = 0;
        setState(d);
        if (d.state === 'idle') {
          if (d.check && d.check.ok === false) {
            message.error('录制产物校验未通过：没有有效画面');
          } else {
            message.success('录制已保存 · 已打开所在目录');
          }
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
  }, [state.state, message]);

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

  if (!cfg) {
    return (
      <div className="page rec-screen">
        <div className="rec-loading">加载中…</div>
      </div>
    );
  }

  const active = state.state !== 'idle';
  const r = cfg.record;
  const ffmpegOk = !!cfg.ffmpeg?.ok;
  const canStart = !active && ffmpegOk;
  const startHotkey = r.record_hotkey_enabled !== false
    ? prettyHotkey(r.record_hotkey || 'ctrl+alt+r')
    : '';
  const liveText = {
    selecting: '请在屏幕上框选录制区域',
    countdown: `${Math.ceil((state.countdown_left_ms || 0) / 1000)} 秒后开始`,
    recording: `录制中 ${fmtDur(state.elapsed_ms)}`,
    finalizing: '正在保存…',
  }[state.state] || '';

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
            items={MODES.map((m) => ({
              value: m.key, label: m.label, icon: m.icon, disabled: active,
            }))}
            value={mode}
            onChange={setMode}
            ariaLabel="录制模式"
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
                  点击高亮（存片时合成）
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
    </div>
  );
}
