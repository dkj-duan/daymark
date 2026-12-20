import React, { useEffect, useState } from 'react';
import { InputNumber } from 'antd';
import { api } from '../../lib/api.js';

function size(bytes) {
  return bytes < 1e9 ? `${(bytes / 1e6).toFixed(1)} MB` : `${(bytes / 1e9).toFixed(2)} GB`;
}

export default function StorageBudget({ record, source, onChange }) {
  const { fps, encoder, quality, speaker, mic, max_mbps: limit = 0 } = record;
  const width = source?.w;
  const height = source?.h;
  const [budget, setBudget] = useState(null);
  const [failed, setFailed] = useState(false);
  const [manual, setManual] = useState(limit > 0 ? limit : 12);
  useEffect(() => {
    setFailed(false);
    setBudget(null);
    const controller = new AbortController();
    const timer = setTimeout(async () => {
      try {
        const data = await api('POST', '/api/record/estimate', {
          width, height, fps, encoder, quality, speaker, mic, max_mbps: limit,
        }, { signal: controller.signal });
        if (!controller.signal.aborted) setBudget(data);
      } catch {
        if (!controller.signal.aborted) setFailed(true);
      }
    }, 180);
    return () => { clearTimeout(timer); controller.abort(); };
  }, [width, height, fps, encoder, quality, speaker, mic, limit]);

  return (
    <div className="rec-field">
      <label>文件大小</label>
      <div className="rec-seg rec-size-modes" role="group" aria-label="码率模式">
        {[[0, '智能控量'], [manual, '自定义'], [-1, '画质优先']].map(([value, label]) => (
          <button key={label} type="button" aria-pressed={value === limit}
            className={value === limit ? 'on' : ''} onClick={() => onChange({ max_mbps: value })}>
            {label}
          </button>
        ))}
      </div>
      {limit > 0 && <div className="rec-inline">
        <label htmlFor="rec-bitrate">视频码率上限</label>
        <InputNumber id="rec-bitrate" size="small" min={1} max={200} precision={0} value={limit}
          onChange={value => {
            if (value >= 1 && value <= 200) {
              setManual(value);
              onChange({ max_mbps: value });
            }
          }} /> Mbps
      </div>}
      <div className="rec-size-estimate" aria-live="polite">
        {budget ? <>
          <span>{budget.max_bps ? `按 ${budget.max_bps / 1e6} Mbps 上限估算` : '按当前画质粗估'}
            {!width || !height ? ' · 暂按 1080p' : ''}</span>
          <strong>{size(budget.bytes_per_minute)} / 分钟　{size(budget.bytes_per_minute * 60)} / 小时</strong>
        </> : failed ? '暂时无法估算容量' : '正在估算…'}
      </div>
      <div className="rec-note">{limit === 0 ? '根据分辨率、帧率和画质自动限码率。静态画面通常更小。'
        : limit > 0 ? '码率越低，快速运动时越容易模糊。实际体积会随画面和音轨变化。'
          : '使用编码器原有画质设置，不额外限码率。复杂画面可能显著增大文件。'}</div>
    </div>
  );
}
