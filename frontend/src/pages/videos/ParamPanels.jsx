import React, { useRef, useState } from 'react';
import { Button, Checkbox, Input, Slider, Space } from 'antd';
import { FolderOpenOutlined } from '@ant-design/icons';
import { CROP_RATIOS } from './constants.jsx';
import { fmtTime, formatBytes } from './utils.js';
import { allowUserPath } from '../../lib/util.js';

const SPEED_CHIPS = [0.5, 0.75, 1, 1.25, 1.5, 2, 3];

function OutputFxSection({ speed, setSpeed, mute, setMute, volume, setVolume }) {
  return (
    <div className="vid-fx-box">
      <div className="vid-tools-field">
        <div className="vid-tools-field-label">
          <span>播放倍速</span>
          <b>{speed}×</b>
        </div>
        <div className="vid-tools-chip-row">
          {SPEED_CHIPS.map((s) => (
            <button
              key={s}
              type="button"
              className={`vid-tools-chip${Math.abs(speed - s) < 0.01 ? ' on' : ''}`}
              onClick={() => setSpeed(s)}
            >
              {s}×
            </button>
          ))}
        </div>
      </div>
      <div className="vid-tools-field">
        <Checkbox checked={mute} onChange={(e) => setMute(e.target.checked)}>
          静音导出（移除音轨）
        </Checkbox>
      </div>
      {!mute && (
        <div className="vid-tools-field">
          <div className="vid-tools-field-label">
            <span>音量调整</span>
            <b>{volume > 0 ? `+${volume}` : volume} dB</b>
          </div>
          <Slider min={-18} max={18} step={1} value={volume} onChange={setVolume} />
        </div>
      )}
    </div>
  );
}

function estimateVideoBytes(probe, vidH, crf, maxH, speed, mute) {
  const orig = Number(probe?.size || 0);
  if (!orig) return null;
  const crfFactor = Math.pow(2, (23 - Number(crf)) / 6);
  const resFactor = (maxH > 0 && vidH > maxH) ? Math.pow(maxH / vidH, 1.65) : 1;
  const spdFactor = 1 / Math.max(0.25, Number(speed) || 1);
  const audioFactor = mute ? 0.88 : 1;
  return Math.max(64 * 1024, Math.round(orig * 0.72 * crfFactor * resFactor * spdFactor * audioFactor));
}

/**
 * 各工具的参数面板（原 VideosPage.renderParams 的 11 个 case）。
 * 状态由页面持有，这里只负责展示与回调——保持交互行为不变。
 */

/** 封面预览：白名单登记（POST）与首帧请求赛跑时可能吃一次 403，
    登记后换 key 重载一次；每条路径只兜一次底，彻底失败就藏掉。 */
function CoverPreview({ path }) {
  const [attempt, setAttempt] = useState(0);
  const retried = useRef('');
  const img = (
    <img
      key={attempt}
      src={`/api/videos/file?path=${encodeURIComponent(path)}`}
      alt="封面预览"
      style={{
        width: '100%',
        maxHeight: 160,
        objectFit: 'contain',
        borderRadius: 8,
        background: '#000',
        border: '1px solid var(--border)',
      }}
      onError={(e) => {
        if (retried.current === path) { e.currentTarget.style.display = 'none'; return; }
        retried.current = path;
        allowUserPath(path).then(() => setAttempt((k) => k + 1));
      }}
    />
  );
  return img;
}

export default function ParamPanels({
  tool,
  // compress
  crf, setCrf, maxH, setMaxH,
  // trim
  trimStart, setTrimStart, trimEnd, setTrimEnd, duration, setTrimPreset,
  // crop
  crop, setCrop, cropRatio, applyCropRatio, vidW, vidH,
  // format
  fmt, setFmt,
  // resize
  resizeW, resizeH, setResizeW, setResizeH,
  applyResizeW, applyResizeH, lockResizeToSource, resizeOut, resizeFit,
  // transform
  rotate, setRotate, flip, setFlip,
  // cover
  coverImage, setCoverImage, pickCoverImage, coverInputRef, importDroppedFile, message,
  // merge
  srcs,
  // audio
  audioFmt, setAudioFmt, audioBitrate, setAudioBitrate, probe,
  // frames
  frameMode, setFrameMode, frameVal, setFrameVal, frameFmt, setFrameFmt,
  // gif
  gifFps, setGifFps, gifWidth, setGifWidth,
  // common fx
  speed = 1, setSpeed, mute = false, setMute, volume = 0, setVolume,
  // trim playhead actions
  currentTime = 0, setInAtCurrent, setOutAtCurrent,
}) {
  const fxSection = setSpeed ? (
    <OutputFxSection
      speed={speed} setSpeed={setSpeed}
      mute={mute} setMute={setMute}
      volume={volume} setVolume={setVolume}
    />
  ) : null;
  const estBytes = estimateVideoBytes(probe, vidH, crf, tool === 'compress' ? maxH : 0, speed, mute);
  const origBytes = Number(probe?.size || 0);
  const deltaPct = origBytes && estBytes ? Math.round(((estBytes - origBytes) / origBytes) * 100) : null;

  switch (tool) {
    case 'compress':
      return (
        <>
          <h4>视频压缩</h4>
          <div className="vid-tools-field">
            <div className="vid-tools-field-label"><span>质量 CRF</span><b>{crf}</b></div>
            <Slider min={0} max={51} value={crf} onChange={setCrf} />
            <div className="vid-tools-hint">越小越清晰、文件越大；推荐 18–28</div>
          </div>
          <div className="vid-tools-field">
            <div className="vid-tools-field-label">
              <span>最大高度</span>
              <b>{maxH || '不限'}</b>
            </div>
            <div className="vid-tools-chip-row">
              {[0, 720, 1080, 1440, 2160].map((n) => (
                <button key={n} type="button"
                  className={`vid-tools-chip${maxH === n ? ' on' : ''}`}
                  onClick={() => setMaxH(n)}>
                  {n === 0 ? '不限' : `${n}p`}
                </button>
              ))}
            </div>
          </div>
          {estBytes && (
            <div className="vid-est-card">
              <div className="vid-est-row">
                <span>原视频体积</span>
                <b>{formatBytes(origBytes)}</b>
              </div>
              <div className="vid-est-row">
                <span>预估输出</span>
                <b className="accent">
                  ≈ {formatBytes(estBytes)}
                  {deltaPct != null && (
                    <em className={deltaPct <= 0 ? 'down' : 'up'}>
                      {deltaPct <= 0 ? ` ${deltaPct}%` : ` +${deltaPct}%`}
                    </em>
                  )}
                </b>
              </div>
            </div>
          )}
          {fxSection}
        </>
      );
    case 'trim':
      return (
        <>
          <h4>时长截取</h4>
          <div className="vid-tools-hint">
            拖动时间轴选区，或用 <b>I / O</b> 标记起止、<b>Space</b> 播放暂停。当前
            {' '}
            <b>{fmtTime(trimStart)}</b> – <b>{fmtTime(trimEnd)}</b>
            {' '}（{(Math.max(0, trimEnd - trimStart) / Math.max(0.25, speed)).toFixed(1)}s）
          </div>
          <div className="vid-tools-chip-row">
            {setInAtCurrent && (
              <button type="button" className="vid-tools-chip" onClick={setInAtCurrent}>
                设起点 ({fmtTime(currentTime)})
              </button>
            )}
            {setOutAtCurrent && (
              <button type="button" className="vid-tools-chip" onClick={setOutAtCurrent}>
                设终点 ({fmtTime(currentTime)})
              </button>
            )}
          </div>
          <div className="vid-tools-chip-row">
            <button type="button" className="vid-tools-chip" onClick={() => setTrimPreset(0, 0.25)}>前 25%</button>
            <button type="button" className="vid-tools-chip" onClick={() => setTrimPreset(0.25, 0.5)}>中段</button>
            <button type="button" className="vid-tools-chip" onClick={() => setTrimPreset(0.75, 1)}>后 25%</button>
            <button type="button" className="vid-tools-chip" onClick={() => { setTrimStart(0); setTrimEnd(duration); }}>全片</button>
          </div>
          <div className="vid-tools-field" style={{ marginTop: 8 }}>
            <div className="vid-tools-field-label"><span>起点</span><b>{fmtTime(trimStart)}</b></div>
            <Slider min={0} max={Math.max(1, duration)} step={0.1} value={trimStart}
              onChange={(v) => setTrimStart(Math.min(v, trimEnd - 0.1))} />
            <div className="vid-tools-field-label"><span>终点</span><b>{fmtTime(trimEnd)}</b></div>
            <Slider min={0} max={Math.max(1, duration)} step={0.1} value={trimEnd}
              onChange={(v) => setTrimEnd(Math.max(v, trimStart + 0.1))} />
          </div>
          {fxSection}
        </>
      );
    case 'crop':
      return (
        <>
          <h4>画面裁剪</h4>
          <div className="vid-tools-hint">在预览上拖拽框选；拖动选框移动，角点缩放。</div>
          <div className="vid-tools-field">
            <div className="img-tools-field-label" style={{ fontSize: 12, color: 'var(--text3)' }}>比例</div>
            <div className="vid-tools-chip-row">
              {CROP_RATIOS.map((r) => (
                <button key={r.key} type="button"
                  className={`vid-tools-chip${cropRatio === r.key ? ' on' : ''}`}
                  onClick={() => applyCropRatio(r.key)}>{r.label}</button>
              ))}
            </div>
          </div>
          <div className="vid-tools-field">
            <div className="vid-tools-field-label">
              <span>区域（原图像素）</span>
              <b>{Math.round(crop.w)}×{Math.round(crop.h)}</b>
            </div>
            <div className="vid-tools-hint">
              x={Math.round(crop.x)} y={Math.round(crop.y)}
              {vidW ? ` · 源 ${vidW}×${vidH}` : ''}
            </div>
          </div>
          <Space.Compact style={{ width: '100%' }}>
            <Button size="small" style={{ width: '50%' }}
              onClick={() => vidW && setCrop({ x: 0, y: 0, w: vidW, h: vidH })}>
              全画幅
            </Button>
            <Button size="small" style={{ width: '50%' }}
              onClick={() => applyCropRatio(cropRatio)}>
              居中
            </Button>
          </Space.Compact>
        </>
      );
    case 'format':
      return (
        <>
          <h4>格式转换</h4>
          <div className="vid-tools-chip-row">
            {['mp4', 'mov', 'webm', 'mkv', 'avi'].map((f) => (
              <button key={f} type="button"
                className={`vid-tools-chip${fmt === f ? ' on' : ''}`}
                onClick={() => {
                  setFmt(f);
                  if (f === 'webm' && crf < 15) setCrf(32);
                }}>{f}</button>
            ))}
          </div>
          <div className="vid-tools-field">
            <div className="vid-tools-field-label">
              <span>CRF{fmt === 'webm' ? '（WebM 建议 15–50）' : ''}</span>
              <b>{fmt === 'webm' ? Math.max(15, Math.min(crf, 50)) : crf}</b>
            </div>
            <Slider
              min={fmt === 'webm' ? 15 : 0}
              max={fmt === 'webm' ? 50 : 51}
              value={fmt === 'webm' ? Math.max(15, Math.min(crf, 50)) : crf}
              onChange={setCrf}
            />
            {fmt === 'webm' && (
              <div className="vid-tools-hint">VP9 编码较慢；CRF 越低越清晰也越慢</div>
            )}
          </div>
          {estBytes && (
            <div className="vid-est-card">
              <div className="vid-est-row">
                <span>原视频</span>
                <b>{formatBytes(origBytes)}</b>
              </div>
              <div className="vid-est-row">
                <span>预估输出</span>
                <b className="accent">≈ {formatBytes(estBytes)}</b>
              </div>
            </div>
          )}
          {fxSection}
        </>
      );
    case 'resize':
      return (
        <>
          <h4>修改尺寸</h4>
          <div className="vid-tools-hint">
            输出画布为宽×高（可大于源尺寸放大）；画面等比缩入，不足处自动黑边
          </div>
          <div className="vid-tools-field">
            <div className="vid-tools-field-label">
              <span>视频宽度</span>
              <b>{resizeW || '—'} px</b>
            </div>
            <Slider
              min={2}
              max={7680}
              step={2}
              value={Math.min(resizeW || vidW || 16, 7680)}
              onChange={applyResizeW}
              disabled={!vidW && !resizeW}
            />
          </div>
          <div className="vid-tools-field">
            <div className="vid-tools-field-label">
              <span>视频高度</span>
              <b>{resizeH || '—'} px</b>
            </div>
            <Slider
              min={2}
              max={4320}
              step={2}
              value={Math.min(resizeH || vidH || 16, 4320)}
              onChange={applyResizeH}
              disabled={!vidH && !resizeH}
            />
          </div>
          <div className="vid-tools-chip-row">
            <button type="button" className="vid-tools-chip" onClick={lockResizeToSource}
              disabled={!vidW}>
              原尺寸
            </button>
            {[
              { l: '50%', s: 0.5 },
              { l: '75%', s: 0.75 },
              { l: '100%', s: 1 },
              { l: '1.5×', s: 1.5 },
              { l: '2×', s: 2 },
            ].map((o) => (
              <button
                key={o.l}
                type="button"
                className="vid-tools-chip"
                disabled={!vidW}
                onClick={() => {
                  if (!vidW || !vidH) return;
                  setResizeW(Math.max(2, Math.round(vidW * o.s)));
                  setResizeH(Math.max(2, Math.round(vidH * o.s)));
                }}
              >
                {o.l}
              </button>
            ))}
          </div>
          {resizeOut && vidW > 0 && (
            <div className="vid-resize-preview">
              <div
                className="vid-resize-canvas"
                style={{
                  aspectRatio: `${resizeOut.w} / ${resizeOut.h}`,
                  width: `${Math.min(100, Math.max(40, (resizeOut.w / Math.max(vidW, resizeOut.w)) * 80))}%`,
                }}
              >
                {resizeFit && (
                  <div
                    className="vid-resize-content"
                    style={{
                      width: `${(resizeFit.w / resizeOut.w) * 100}%`,
                      height: `${(resizeFit.h / resizeOut.h) * 100}%`,
                    }}
                  />
                )}
              </div>
              <div className="vid-resize-text">
                <span className="from">源 {vidW}×{vidH}</span>
                <span className="arrow">→</span>
                <b>画布 {resizeOut.w}×{resizeOut.h}</b>
              </div>
              <div className="vid-tools-hint">
                深色为黑边；画面保持原比例居中
                {resizeFit && resizeFit.padY > 0 ? '（上下黑边）' : ''}
                {resizeFit && resizeFit.padX > 0 ? '（左右黑边）' : ''}
              </div>
            </div>
          )}
          {!vidW && (
            <div className="vid-tools-hint">打开视频后可拖动宽高滑块预览</div>
          )}
        </>
      );
    case 'transform':
      return (
        <>
          <h4>旋转 / 翻转</h4>
          <div className="vid-tools-chip-row">
            {[0, 90, 180, 270].map((r) => (
              <button key={r} type="button"
                className={`vid-tools-chip${rotate === r ? ' on' : ''}`}
                onClick={() => setRotate(r)}>{r}°</button>
            ))}
          </div>
          <div className="vid-tools-chip-row">
            {[
              { v: '', l: '不翻转' },
              { v: 'horizontal', l: '水平' },
              { v: 'vertical', l: '垂直' },
              { v: 'both', l: '双向' },
            ].map((o) => (
              <button key={o.v || 'none'} type="button"
                className={`vid-tools-chip${flip === o.v ? ' on' : ''}`}
                onClick={() => setFlip(o.v)}>{o.l}</button>
            ))}
          </div>
        </>
      );
    case 'cover':
      return (
        <>
          <h4>视频封面</h4>
          <div className="vid-tools-hint">
            选择一张图片嵌入视频作为封面（不是从视频截帧）。输出仍是视频文件。
          </div>
          <div className="vid-tools-field">
            <div className="vid-tools-field-label"><span>封面图片路径</span></div>
            <div className="vid-tools-folder" style={{ display: 'flex', gap: 6 }}>
              <Input
                size="small"
                placeholder="JPG / PNG 绝对路径…"
                value={coverImage}
                onChange={(e) => setCoverImage(e.target.value)}
                style={{ flex: 1 }}
              />
              <Button size="small" icon={<FolderOpenOutlined />} onClick={pickCoverImage}>
                选择
              </Button>
            </div>
          </div>
          {coverImage.trim() && (
            <div className="vid-tools-field">
              <div className="vid-tools-field-label"><span>预览</span></div>
              <CoverPreview path={coverImage.trim()} />
            </div>
          )}
          <input
            ref={coverInputRef}
            type="file"
            accept=".jpg,.jpeg,.png,.webp,image/jpeg,image/png,image/webp"
            style={{ display: 'none' }}
            onChange={async (e) => {
              const f = e.target.files?.[0];
              e.target.value = '';
              if (!f) return;
              if (f.path) {
                setCoverImage(f.path);
                return;
              }
              try {
                const p = await importDroppedFile(f);
                if (p) setCoverImage(p);
              } catch (err) {
                message.error(err.message || '导入封面图失败');
              }
            }}
          />
        </>
      );
    case 'merge':
      return (
        <>
          <h4>视频合并</h4>
          <div className="vid-tools-hint">
            按列表顺序拼接，至少 2 个文件（当前 {srcs.length} 个）。输出 mp4。
          </div>
        </>
      );
    case 'audio':
      return (
        <>
          <h4>音频提取</h4>
          <div className="vid-tools-hint">
            从视频中抽出音轨（去掉画面）。无音轨的视频会报错。
          </div>
          <div className="vid-tools-field">
            <div className="vid-tools-field-label"><span>输出格式</span></div>
            <div className="vid-tools-chip-row">
              {['mp3', 'm4a', 'wav', 'opus', 'aac', 'flac'].map((f) => (
                <button key={f} type="button"
                  className={`vid-tools-chip${audioFmt === f ? ' on' : ''}`}
                  onClick={() => setAudioFmt(f)}>{f}</button>
              ))}
            </div>
          </div>
          {(audioFmt === 'mp3' || audioFmt === 'm4a' || audioFmt === 'aac' || audioFmt === 'opus') && (
            <div className="vid-tools-field">
              <div className="vid-tools-field-label"><span>码率</span></div>
              <div className="vid-tools-chip-row">
                {['128k', '192k', '256k', '320k'].map((b) => (
                  <button key={b} type="button"
                    className={`vid-tools-chip${audioBitrate === b ? ' on' : ''}`}
                    onClick={() => setAudioBitrate(b)}>{b}</button>
                ))}
              </div>
            </div>
          )}
          {probe && (
            <div className="vid-tools-hint">
              源音轨：{probe.audio ? probe.audio.toUpperCase() : '无'}
            </div>
          )}
        </>
      );
    case 'frames':
      return (
        <>
          <h4>帧提取</h4>
          <div className="vid-tools-hint">
            按规则导出连续帧图片，输出到独立文件夹。
          </div>
          <div className="vid-tools-field">
            <div className="vid-tools-field-label"><span>方式</span></div>
            <div className="vid-tools-chip-row">
              {[
                { v: 'fps', l: '每秒 N 帧' },
                { v: 'interval', l: '每 N 秒 1 帧' },
                { v: 'count', l: '均匀 N 帧' },
              ].map((o) => (
                <button key={o.v} type="button"
                  className={`vid-tools-chip${frameMode === o.v ? ' on' : ''}`}
                  onClick={() => {
                    setFrameMode(o.v);
                    if (o.v === 'fps') setFrameVal(1);
                    else if (o.v === 'interval') setFrameVal(2);
                    else setFrameVal(10);
                  }}>{o.l}</button>
              ))}
            </div>
          </div>
          <div className="vid-tools-field">
            <div className="vid-tools-field-label">
              <span>{frameMode === 'fps' ? '每秒帧数' : frameMode === 'interval' ? '间隔秒数' : '总帧数'}</span>
              <b>{frameVal}</b>
            </div>
            <Slider
              min={frameMode === 'interval' ? 0.1 : 1}
              max={frameMode === 'count' ? 200 : frameMode === 'interval' ? 30 : 30}
              step={frameMode === 'interval' ? 0.1 : 1}
              value={frameVal}
              onChange={setFrameVal}
            />
          </div>
          <div className="vid-tools-field">
            <div className="vid-tools-field-label"><span>图片格式</span></div>
            <div className="vid-tools-chip-row">
              {['jpg', 'png'].map((f) => (
                <button key={f} type="button"
                  className={`vid-tools-chip${frameFmt === f ? ' on' : ''}`}
                  onClick={() => setFrameFmt(f)}>{f}</button>
              ))}
            </div>
          </div>
        </>
      );
    case 'gif':
      return (
        <>
          <h4>转为动图</h4>
          <div className="vid-tools-hint">
            输出 GIF（无声音）。帧率越高越流畅、文件越大；宽度控制输出尺寸。
          </div>
          <div className="vid-tools-field">
            <div className="vid-tools-field-label">
              <span>帧率 FPS</span>
              <b>{gifFps}</b>
            </div>
            <Slider min={1} max={30} step={1} value={gifFps} onChange={setGifFps} />
            <div className="vid-tools-chip-row">
              {[8, 10, 12, 15, 20, 24].map((n) => (
                <button key={n} type="button"
                  className={`vid-tools-chip${gifFps === n ? ' on' : ''}`}
                  onClick={() => setGifFps(n)}>{n}</button>
              ))}
            </div>
          </div>
          <div className="vid-tools-field">
            <div className="vid-tools-field-label">
              <span>输出宽度（px，高度等比）</span>
              <b>{gifWidth || '自适应'}</b>
            </div>
            <Slider
              min={0}
              max={Math.max(vidW || 1280, 640)}
              step={2}
              value={gifWidth}
              onChange={setGifWidth}
            />
            <div className="vid-tools-chip-row">
              {[0, 240, 320, 480, 640, 720].map((n) => (
                <button key={n} type="button"
                  className={`vid-tools-chip${gifWidth === n ? ' on' : ''}`}
                  onClick={() => setGifWidth(n)}>
                  {n === 0 ? '自适应' : n}
                </button>
              ))}
            </div>
            <div className="vid-tools-hint">
              0 = 最长边不超过 480px；源 {vidW || '?'}×{vidH || '?'}
              {gifWidth > 0 && vidW ? ` → ${gifWidth}×约${Math.round(gifWidth * (vidH / vidW))}` : ''}
            </div>
          </div>
        </>
      );
    default:
      return null;
  }
}
