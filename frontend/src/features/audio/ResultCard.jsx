import React, { useEffect, useRef, useState } from 'react';
import { Button, Space, Tooltip } from 'antd';
import { FolderOpenOutlined, PauseOutlined, PlayCircleOutlined, SaveOutlined } from '@ant-design/icons';
import WaveSurfer from 'wavesurfer.js';
import { api } from '../../lib/api.js';
import { revealSavedPath } from '../../lib/downloads.js';
import { fileUrl } from './audioUtils.js';

/** 结果卡：mini 波形试听 + 保存 */
export default function ResultCard({ item, message, savedDir }) {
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
