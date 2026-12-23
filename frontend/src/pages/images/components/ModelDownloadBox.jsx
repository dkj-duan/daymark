import { useEffect, useRef, useState } from 'react';
import { App as AntApp, Button, Input, Progress } from 'antd';
import { DownloadOutlined } from '@ant-design/icons';
import { api } from '../../../lib/api.js';

export default function ModelDownloadBox({
  modelKey, title, sizeMb = 0, note = '', showDefaultNote = true,
}) {
  const { message } = AntApp.useApp();
  const [dl, setDl] = useState({ status: 'idle', percent: 0, error: '', message: '' });
  const [customUrl, setCustomUrl] = useState('');
  const [showUrl, setShowUrl] = useState(false);
  const pollRef = useRef(null);

  const stopPoll = () => {
    if (pollRef.current) {
      clearInterval(pollRef.current);
      pollRef.current = null;
    }
  };

  const applyInfo = (info) => {
    if (!info) return;
    const next = info.download || { status: 'idle', percent: 0 };
    setDl((prev) => ({ ...prev, ...next }));
  };

  const startPoll = () => {
    stopPoll();
    pollRef.current = setInterval(async () => {
      let snap = null;
      try {
        const r = await api('GET', '/api/images/models/status');
        snap = r?.models?.[modelKey];
      } catch {
        return;
      }
      if (snap?.download) setDl((prev) => ({ ...prev, ...snap.download }));
      if (snap?.download?.status === 'done' || snap?.download?.status === 'error') {
        stopPoll();
        if (snap.download.status === 'done') {
          message.success(`${title}已就绪`);
          window.dispatchEvent(new CustomEvent('vigil-cv-refresh'));
        } else {
          message.error(snap.download.error || `${title}下载失败，可重试或粘贴自定义直链`);
        }
      }
    }, 600);
  };

  useEffect(() => {
    let alive = true;
    api('GET', '/api/images/models/status').then((r) => {
      if (!alive) return;
      const info = r?.models?.[modelKey];
      if (info?.download) setDl((prev) => ({ ...prev, ...info.download }));
      if (info?.download?.status === 'downloading') startPoll();
    }).catch(() => {});
    return () => {
      alive = false;
      stopPoll();
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [modelKey]);

  const startDownload = async () => {
    try {
      const body = { model: modelKey };
      if (customUrl.trim()) body.url = customUrl.trim();
      const r = await api('POST', '/api/images/models/download', body);
      if (r?.models?.[modelKey]?.download) {
        setDl((prev) => ({ ...prev, ...r.models[modelKey].download }));
      }
      const dlStatus = r?.models?.[modelKey]?.download?.status;
      if (r?.started === false && dlStatus !== 'downloading') {
        if (r?.message) message.info(r.message);
        window.dispatchEvent(new CustomEvent('vigil-cv-refresh'));
        return;
      }
      startPoll();
    } catch (e) {
      message.error(e.message);
    }
  };

  const downloading = dl.status === 'downloading';
  const label = title || 'AI 模型';
  return (
    <div className="img-tools-field" style={{
      padding: '8px 10px', borderRadius: 8,
      background: 'rgba(37,99,235,.06)', border: '1px solid rgba(37,99,235,.22)',
    }}>
      <div style={{ fontSize: 12, fontWeight: 600, marginBottom: 4 }}>
        {label}{sizeMb ? `（约 ${sizeMb} MB）` : ''}
      </div>
      {note && <div className="img-tools-hint" style={{ marginBottom: 6 }}>{note}</div>}
      {downloading && (
        <>
          <Progress percent={dl.percent || 0} status="active" size="small" />
          <div className="img-tools-hint" style={{ marginBottom: 6 }}>{dl.message || '正在下载…'}</div>
        </>
      )}
      <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
        <Button size="small" type="primary" icon={<DownloadOutlined />}
          loading={downloading} onClick={startDownload}>
          {downloading ? '下载中…' : '下载模型'}
        </Button>
        <Button size="small" type={showUrl ? 'default' : 'link'}
          onClick={() => setShowUrl((v) => !v)}>
          自定义直链
        </Button>
      </div>
      {showUrl && (
        <div style={{ marginTop: 8, display: 'flex', flexDirection: 'column', gap: 6 }}>
          <Input size="small" placeholder={`https://…/${modelKey}.onnx`}
            value={customUrl} onChange={(e) => setCustomUrl(e.target.value)} />
          <Button size="small" onClick={startDownload} loading={downloading}>从该链接下载</Button>
        </div>
      )}
      {dl.status === 'error' && dl.error && (
        <div className="img-tools-hint" style={{ color: 'var(--red)', marginTop: 6 }}>{dl.error}</div>
      )}
      {showDefaultNote && !note && (
        <div className="img-tools-hint" style={{ marginTop: 6 }}>只需下载一次，保存在本机数据目录。</div>
      )}
    </div>
  );
}
