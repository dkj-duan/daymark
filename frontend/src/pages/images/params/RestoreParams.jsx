import { useState } from 'react';
import { App as AntApp, Button, Input, Progress, Segmented, Slider, Switch } from 'antd';
import { DownloadOutlined, DownOutlined, RightOutlined } from '@ant-design/icons';
import { api } from '../../../lib/api.js';
import EngineChips from '../components/EngineChips.jsx';
import ModelDownloadBox from '../components/ModelDownloadBox.jsx';

export default function RestoreParams({
  cvLama, cvShiftmap, nowmAlgo, setNowmAlgo,
  restoreSens, setRestoreSens,
  restoreMode, setRestoreMode,
  restoreFace, setRestoreFace,
  colorizeOn, enhanceOn, faceOn,
}) {
  const { message } = AntApp.useApp();
  const [dl, setDl] = useState({ status: 'idle', percent: 0, message: '' });
  const [customUrl, setCustomUrl] = useState('');
  const [showUrl, setShowUrl] = useState(false);
  const [moreOpen, setMoreOpen] = useState(false);
  const [pollRef, setPollRef] = useState(null);

  const startDownload = async () => {
    try {
      const body = customUrl.trim() ? { url: customUrl.trim() } : {};
      const d = await api('POST', '/api/images/colorize/download', body);
      if (d.download) setDl(d.download);
      if (d.started === false && d.message) message.info(d.message);
      if (pollRef) clearInterval(pollRef);
      const id = setInterval(async () => {
        let snap = {};
        try {
          const p = await api('GET', '/api/images/colorize/progress');
          snap = p.download || {};
          setDl(snap);
        } catch { /* ignore */ }
        if (snap.status === 'done' || snap.status === 'error') {
          clearInterval(id);
          if (snap.status === 'done') message.success('上色模型已就绪，可使用「修复+上色」');
          else message.error(snap.error || '下载失败，可粘贴模型直链后重试');
          window.dispatchEvent(new CustomEvent('vigil-cv-refresh'));
        }
      }, 500);
      setPollRef(id);
    } catch (e) {
      message.error(e.message);
    }
  };

  const downloading = dl.status === 'downloading';
  const installed = colorizeOn === true;

  return (
    <>
      <h4>旧照修复</h4>
      <div className="img-tools-hint">
        <b>无需涂抹</b>：自动划痕修复，可选上色与人脸增强，批量各图独立处理。
      </div>
      <div className="img-tools-field">
        <div className="img-tools-field-label"><span>修复模式</span></div>
        <Segmented
          block
          value={restoreMode || 'standard'}
          onChange={(v) => setRestoreMode && setRestoreMode(v)}
          options={[
            { label: '清晰修复', value: 'light' },
            { label: '修复+上色', value: 'standard' },
            { label: '仅上色', value: 'color' },
          ]}
        />
      </div>
      <div className="img-tools-field">
        <div className="img-tools-field-label">
          <span>人脸修复</span>
          <Switch
            checked={restoreFace !== false}
            disabled={faceOn === false}
            onChange={(v) => setRestoreFace && setRestoreFace(!!v)}
          />
        </div>
        <div className="img-tools-hint">
          {faceOn === false
            ? '未找到人脸修复模型（完整安装包自带）。'
            : '自动检测人脸并增强五官；关闭则保持原脸。'}
        </div>
      </div>

      <button
        type="button"
        className="img-params-more"
        onClick={() => setMoreOpen((v) => !v)}
      >
        {moreOpen ? <DownOutlined /> : <RightOutlined />}
        更多选项
      </button>
      {moreOpen && (
        <div className="img-params-more-body">
          <EngineChips
            cvLama={cvLama} cvShiftmap={cvShiftmap}
            nowmAlgo={nowmAlgo} setNowmAlgo={setNowmAlgo}
          />
          {restoreMode !== 'color' && (
            <div className="img-tools-field">
              <div className="img-tools-field-label">
                <span>损伤灵敏度</span><b>{restoreSens}</b>
              </div>
              <Slider min={12} max={50} value={restoreSens}
                onChange={(v) => setRestoreSens(Number(v))} />
              <div className="img-tools-hint">
                越高抓得越多（可能误伤纹理），越低只修明显划痕。
              </div>
            </div>
          )}
          {!installed && (
            <div className="img-tools-field">
              <div className="img-tools-field-label"><span>AI 上色模型</span></div>
              <div className="img-tools-hint">
                当前为内置启发式上色。下载语义上色模型后效果更好。
              </div>
              {downloading && (
                <Progress percent={dl.percent || 0} status="active" size="small" />
              )}
              <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap', marginTop: 8 }}>
                <Button
                  size="small"
                  type="primary"
                  icon={<DownloadOutlined />}
                  loading={downloading}
                  onClick={startDownload}
                >
                  {downloading ? '下载中…' : '下载 AI 上色模型'}
                </Button>
                <Button size="small" type={showUrl ? 'default' : 'link'}
                  onClick={() => setShowUrl((v) => !v)}>
                  自定义直链
                </Button>
              </div>
              {showUrl && (
                <div style={{ marginTop: 8, display: 'flex', flexDirection: 'column', gap: 8 }}>
                  <Input
                    size="small"
                    placeholder="https://…/colorize.onnx"
                    value={customUrl}
                    onChange={(e) => setCustomUrl(e.target.value)}
                  />
                  <Button size="small" onClick={startDownload} loading={downloading}>
                    从该链接下载
                  </Button>
                </div>
              )}
              {dl.status === 'error' && dl.error && (
                <div className="img-tools-hint" style={{ color: 'var(--red)' }}>{dl.error}</div>
              )}
            </div>
          )}
        </div>
      )}
      {enhanceOn === false && (
        <ModelDownloadBox
          modelKey="enhance"
          title="Real-ESRGAN 清晰化模型"
          sizeMb={64}
          note="用于旧照修复的细节重建；未下载时退回普通锐化。"
        />
      )}
    </>
  );
}
