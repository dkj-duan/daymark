import React, { useCallback, useEffect, useRef, useState } from 'react';
import { App as AntApp, Button, Checkbox, Input, Popconfirm, Select, Space, Tooltip } from 'antd';
import {
  CameraOutlined, CloseCircleOutlined, DislikeOutlined, FileAddOutlined,
  FolderOpenOutlined, PlayCircleOutlined, ReloadOutlined, SoundOutlined,
  StopOutlined, VideoCameraAddOutlined,
} from '@ant-design/icons';
import { api } from '../api.js';
import '../styles/record.css';

const fmtDur = (ms) => {
  const s = Math.max(0, Math.round((ms || 0) / 1000));
  return `${String(Math.floor(s / 60)).padStart(2, '0')}:${String(s % 60).padStart(2, '0')}`;
};
const fmtSize = (b) => {
  if (!b) return '—';
  if (b >= 1024 * 1024 * 1024) return `${(b / 1024 / 1024 / 1024).toFixed(2)} GB`;
  if (b >= 1024 * 1024) return `${(b / 1024 / 1024).toFixed(1)} MB`;
  return `${Math.max(1, Math.round(b / 1024))} KB`;
};

/** 工具箱 · 屏幕录制（uTools 式）：全屏 / 窗口 / 区域三页签，
 * 左侧预览·窗口列表，右侧倒计时/声音/操作录制，F10 结束录制 */
export default function RecordPage() {
  const { message } = AntApp.useApp();
  const [cfg, setCfg] = useState(null);
  const [state, setState] = useState({ state: 'idle' });
  const [files, setFiles] = useState([]);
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

  const engineOK = false;   // 三模式统一原生引擎（页内窗口列表/预览需要原生能力）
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

  const listFiles = useCallback(async () => {
    try {
      const d = await api('GET', '/api/record/list');
      setFiles(d.files || []);
    } catch { /* ignore */ }
  }, []);

  const load = useCallback(async () => {
    try {
      const d = await api('GET', '/api/record/config');
      setCfg(d);
      setState(d.state || { state: 'idle' });
      setOutDir((prev) => prev || d.record?.output_dir || d.default_dir || '');
      const ms = d.monitors || [];
      setSelMonitor((prev) => (prev >= 0 ? prev : Math.max(0, d.record?.monitor ?? 0)));
      if (ms.length === 0) loadMonitors();
      listFiles();
    } catch (e) {
      message.error(e.message || '加载失败');
    }
  }, [listFiles, loadMonitors, message]);

  useEffect(() => { load(); loadMonitors(); }, [load, loadMonitors]);

  // 切到窗口页签时拉取窗口列表
  useEffect(() => {
    if (mode === 'window') loadWindows();
  }, [mode, loadWindows]);

  // python 引擎录制中/混流收尾时轮询
  useEffect(() => {
    if (state.state === 'idle') return undefined;
    const t = setInterval(async () => {
      try {
        const d = await api('GET', '/api/record/status');
        setState(d);
        if (d.state === 'idle') {
          listFiles();
          if (d.check && d.check.ok === false) {
            message.error('录制产物校验未通过：没有有效画面（详情见 ffmpeg.log）');
          } else {
            message.success('录制已保存');
          }
        }
      } catch { /* ignore */ }
    }, 1000);
    return () => clearInterval(t);
  }, [state.state, listFiles, message]);

  const patch = (fields) => setCfg((c) => ({ ...c, record: { ...c.record, ...fields } }));
  const persist = (fields) => {
    patch(fields);
    clearTimeout(outDirTimer.current);
    outDirTimer.current = setTimeout(() => {
      api('POST', '/api/settings', { record: fields }).catch(() => { /* ignore */ });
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
    if (m === 'window' && !selHwnd) { message.warning('请先在左侧列表选择要录制的窗口'); return; }
    setStarting(true);
    try {
      const body = {
        mode: m,
        monitor: m === 'screen' ? selMonitor : null,
        window_hwnd: m === 'window' ? selHwnd : 0,
        fps: cfg.record.fps,
        delay: cfg.record.delay,
        mic: cfg.record.mic,
        mic_device: cfg.record.mic_device || '',
        speaker: !!cfg.record.speaker,
        show_cursor: cfg.record.show_cursor !== false,
        show_click: cfg.record.show_click !== false,
        show_keys: cfg.record.show_keys !== false,
        output_dir: outDir || '',
      };
      const res = await api('POST', '/api/record/start', body);
      message.success(res.state === 'selecting'
        ? '请在屏幕上框选录制区域，点「开始录制」确认'
        : cfg.record.delay > 0 ? `${cfg.record.delay} 秒后开始录制（按 F10 结束）` : '录制已开始（按 F10 结束）');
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
      // 保留录制时 worker 还在混流，等轮询到 idle 再刷新列表
      if (discard) listFiles();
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

  const reveal = async (path) => {
    try {
      if (window.pywebview?.api?.open_path) {
        window.pywebview.api.open_path(path);
        return;
      }
      await api('POST', '/api/record/reveal', { path });
      message.info('已在资源管理器中定位');
    } catch (e) {
      message.error(e.message || '打开失败');
    }
  };

  const delFile = async (id) => {
    try {
      await api('POST', '/api/record/delete', { id, file: true });
      listFiles();
      message.success('已删除');
    } catch (e) {
      message.error(e.message || '删除失败');
    }
  };

  if (!cfg) {
    return <div className="page record-screen"><div className="record-loading">加载中…</div></div>;
  }
  const active = state.state !== 'idle';
  const r = cfg.record;
  const delayChips = [3, 4, 5, 6, 7, 8, 9];

  return (
    <div className="page record-screen">
      {active && (
        <div className="rec-live">
          {state.state === 'recording' || state.state === 'finalizing'
            ? <span className="rec-live-dot rec" />
            : <span className="rec-live-dot pick" />}
          <b>
            {state.state === 'selecting' && '请在屏幕上框选录制区域，点「开始录制」确认'}
            {state.state === 'countdown'
              && `${Math.ceil((state.countdown_left_ms || 0) / 1000)} 秒后开始录制`}
            {state.state === 'recording' && `正在录制 ${fmtDur(state.elapsed_ms)}`}
            {state.state === 'finalizing' && '正在保存（混流音轨）…'}
          </b>
          <span className="rec-live-spacer" />
          {(state.state === 'countdown' || state.state === 'selecting') && (
            <Button size="small" icon={<CloseCircleOutlined />} onClick={() => stop(true)}>取消</Button>
          )}
          {state.state === 'recording' && (
            <Button size="small" danger icon={<StopOutlined />} onClick={() => stop(false)}>停止并保存</Button>
          )}
          <span className="rec-live-hint">屏幕右下角有悬浮控制条</span>
        </div>
      )}

      <div className="rec-tabs">
        {[
          ['fullscreen', '全屏录制', <VideoCameraAddOutlined key="i" />],
          ['window', '窗口录制', <FileAddOutlined key="i" />],
          ['region', '区域录制', <CameraOutlined key="i" />],
        ].map(([key, label, icon]) => (
          <button key={key} type="button" disabled={active}
            className={`rec-tab ${mode === key ? 'on' : ''}`}
            onClick={() => setMode(key)}>
            {icon} {label}
          </button>
        ))}
      </div>

      <div className="rec-grid">
        {/* 左：预览 / 窗口列表 / 区域提示 */}
        <div className="rec-preview card">
          {mode === 'fullscreen' && (
            <>
              <div className="rec-card-title">选择屏幕</div>
              <div className="rec-mon-list">
                {monData.map((m) => (
                  <button key={m.index} type="button"
                    className={`rec-preview-item ${selMonitor === m.index ? 'on' : ''}`}
                    disabled={active}
                    onClick={() => { setSelMonitor(m.index); persist({ monitor: m.index }); }}>
                    {m.preview && (
                      <img src={`data:image/jpeg;base64,${m.preview}`}
                        alt={`屏幕 ${m.index + 1}`} draggable={false} />
                    )}
                    <span className="rec-preview-cap">
                      <b>屏幕 {m.index + 1}{m.primary ? ' · 主屏' : ''}</b>
                      <i>{m.w} × {m.h}</i>
                    </span>
                  </button>
                ))}
                <button type="button" className="rec-monitor-refresh"
                  disabled={active} onClick={loadMonitors} title="重新截取屏幕预览">
                  <ReloadOutlined />
                </button>
              </div>
              <div className="rec-preview-hint">
                <PlayCircleOutlined /> 开始后先倒计时，随后录制所选屏幕的全部内容
              </div>
            </>
          )}
          {mode === 'window' && (
            <>
              <div className="rec-card-title">
                选择窗口
                <Button size="small" type="text" icon={<ReloadOutlined />}
                  disabled={active || winLoading} onClick={loadWindows}>
                  刷新
                </Button>
              </div>
              <div className="rec-win-list">
                {winLoading && <div className="rec-preview-hint">正在枚举窗口…</div>}
                {!winLoading && winData.length === 0 && (
                  <div className="rec-preview-hint">未枚举到可录制窗口</div>
                )}
                {winData.map((w) => (
                  <button key={w.hwnd} type="button"
                    className={`rec-win-item ${selHwnd === w.hwnd ? 'on' : ''}`}
                    disabled={active}
                    onClick={() => setSelHwnd(w.hwnd)}>
                    {w.icon
                      ? <img className="rec-win-icon" src={`data:image/png;base64,${w.icon}`} alt="" draggable={false} />
                      : <span className="rec-win-icon rec-win-icon-empty">{w.title.slice(0, 1)}</span>}
                    <span className="rec-win-title" title={w.title}>{w.title}</span>
                  </button>
                ))}
              </div>
              <div className="rec-preview-hint">
                <PlayCircleOutlined /> 录制中拖动窗口也会自动跟踪；窗口最小化会中断画面
              </div>
            </>
          )}
          {mode === 'region' && (
            <>
              <div className="rec-card-title">框选区域</div>
              <div className="rec-region-hint">
                <CameraOutlined />
                <p>点「开始录制」后在屏幕上拖出录制区域</p>
                <span>松手后点「开始录制」确认即可；拖动时可随时重新框选</span>
              </div>
            </>
          )}
        </div>

        {/* 右：设置 */}
        <div className="rec-config card">
          <div className="rec-field">
            <label>录屏倒计时</label>
            <div className="rec-seg">
              {[0, ...delayChips].map((d) => (
                <button key={d} type="button" className={Number(r.delay) === d ? 'on' : ''}
                  disabled={active} onClick={() => persist({ delay: d })}>
                  {d === 0 ? '不延迟' : `${d}秒`}
                </button>
              ))}
            </div>
          </div>

          <div className="rec-field rec-mic-row">
            <label><SoundOutlined /> 声音录制</label>
            <Space size={20}>
              <Tooltip title={cfg.speaker_available ? '录制电脑里播放的声音' : '首次使用需安装采集组件'}>
                <Checkbox checked={!!r.speaker} disabled={active || spkInstalling}
                  onChange={(e) => onSpeaker(e.target.checked)}>
                  {spkInstalling ? '扬声器（安装中…）' : '扬声器'}
                </Checkbox>
              </Tooltip>
              <Checkbox checked={!!r.mic} disabled={active}
                onChange={(e) => persist({ mic: e.target.checked })}>
                麦克风
              </Checkbox>
            </Space>
            {r.mic && (cfg.mic_devices || []).length > 1 && (
              <Select style={{ width: 260 }} value={r.mic_device || (cfg.mic_devices || [])[0]}
                onChange={(v) => persist({ mic_device: v })}
                options={(cfg.mic_devices || []).map((d) => ({ value: d, label: d }))} />
            )}
            {r.mic && !(cfg.mic_devices || []).length && (
              <span className="rec-hint">未枚举到麦克风设备</span>
            )}
            {r.speaker && !cfg.speaker_available && (
              <span className="rec-hint">扬声器采集组件未安装，开始录制时会提示安装</span>
            )}
          </div>

          <div className="rec-field rec-mic-row">
            <label><VideoCameraAddOutlined /> 操作录制</label>
            <Space size={20}>
              <Checkbox checked={r.show_cursor !== false} disabled={active}
                onChange={(e) => persist({ show_cursor: e.target.checked })}>
                鼠标指针
              </Checkbox>
              <Checkbox checked={r.show_click !== false} disabled={active}
                onChange={(e) => persist({ show_click: e.target.checked })}>
                点击
              </Checkbox>
              <Checkbox checked={r.show_keys !== false} disabled={active}
                onChange={(e) => persist({ show_keys: e.target.checked })}>
                按键
              </Checkbox>
            </Space>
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
            <label>保存目录</label>
            <div className="rec-dir">
              <Input value={outDir} disabled={active} onChange={(e) => applyDir(e.target.value)}
                placeholder="选择或输入保存目录" />
              <Tooltip title="选择文件夹">
                <Button icon={<FolderOpenOutlined />} disabled={active} onClick={pickFolder} />
              </Tooltip>
            </div>
            <div className="rec-hint">录制文件默认存这里；换过目录后每次录制都落到你选的位置</div>
          </div>

          <div className="rec-start-row">
            <span className="rec-f10-hint">按 F10 结束录制</span>
            <Button type="primary" size="large" className="rec-start"
              icon={<PlayCircleOutlined />} loading={starting}
              disabled={active || (!cfg.ffmpeg.ok && !engineOK)} onClick={start}>
              开始录制
            </Button>
          </div>
        </div>
      </div>

      <div className="rec-history card">
        <div className="rec-card-title">
          <FileAddOutlined /> 录制历史
          <span className="rec-history-count">{files.length} 个</span>
        </div>
        {files.length === 0 && (
          <div className="rec-empty">
            <VideoCameraAddOutlined />
            <p>还没有录制</p>
            <span>选择模式与倒计时，点「开始录制」试试</span>
          </div>
        )}
        <div className="rec-files">
          {files.map((f) => (
            <div className="rec-file" key={f.id}>
              <div className="rec-file-main">
                <b title={f.name}>{f.name}</b>
                <span>
                  {f.mode === 'region' ? '区域' : f.mode === 'window' ? '窗口' : '全屏'}
                  {' · '}{fmtDur(f.duration_ms)} · {fmtSize(f.size)}
                  {!f.exists && <i className="rec-file-gone">文件已不在</i>}
                </span>
              </div>
              <div className="rec-file-actions">
                <Tooltip title="打开所在文件夹">
                  <Button size="small" type="text" icon={<FolderOpenOutlined />}
                    disabled={!f.exists} onClick={() => reveal(f.path)} />
                </Tooltip>
                <Popconfirm title="删除录制文件？" okText="删除" cancelText="取消"
                  onConfirm={() => delFile(f.id)}>
                  <Button size="small" type="text" danger icon={<DislikeOutlined />} />
                </Popconfirm>
              </div>
            </div>
          ))}
        </div>
      </div>
    </div>
  );
}
