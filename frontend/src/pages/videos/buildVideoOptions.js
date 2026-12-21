/**
 * 按当前工具组装 /api/videos/process 的 options（纯函数）。
 * 参数全部显式传入，保证 buildOptions 能看到完整输入。
 */
export function buildVideoOptions({
  tool, crf, maxH, trimStart, trimEnd, crop, fmt, resizeW, resizeH,
  rotate, flip, coverImage, srcs, audioFmt, audioBitrate, probe,
  frameMode, frameVal, frameFmt, gifFps, gifWidth,
  speed = 1, mute = false, volume = 0,
}) {
  const options = {};
  if (['compress', 'format', 'trim', 'resize', 'transform', 'crop'].includes(tool)) {
    const sp = Number(speed) || 1;
    if (Math.abs(sp - 1) > 0.005) options.speed = sp;
    if (mute) options.mute = true;
    const vol = Number(volume) || 0;
    if (!mute && Math.abs(vol) > 0.05) options.volume = vol;
  }
  if (tool === 'compress') {
    options.crf = crf;
    if (maxH > 0) options.max_height = maxH;
  } else if (tool === 'trim') {
    options.start = Number(trimStart) || 0;
    options.end = Number(trimEnd);
    if (!(options.end > options.start)) {
      throw new Error('结束时间需大于开始时间');
    }
  } else if (tool === 'crop') {
    const w = Math.round(crop.w);
    const h = Math.round(crop.h);
    if (w < 2 || h < 2) throw new Error('请在预览上框选裁剪区域');
    options.w = w;
    options.h = h;
    options.width = w;
    options.height = h;
    options.x = Math.round(crop.x) || 0;
    options.y = Math.round(crop.y) || 0;
  } else if (tool === 'format') {
    options.format = fmt;
    // VP9 过低 CRF 极慢（卡在 15% 的根因之一）
    let formatCrf = crf;
    if (fmt === 'webm') formatCrf = Math.max(15, Math.min(crf, 50));
    options.crf = formatCrf;
  } else if (tool === 'resize') {
    const w = Math.round(resizeW);
    const h = Math.round(resizeH);
    if (w < 2 || h < 2) throw new Error('请设置有效的视频宽高');
    options.width = w;
    options.height = h;
    options.w = w;
    options.h = h;
    options.mode = 'wh';
    options.value = w;
  } else if (tool === 'transform') {
    options.rotate = Number(rotate);
    if (flip) options.flip = flip;
    if (!options.rotate && !options.flip) {
      throw new Error('请选择旋转或翻转');
    }
  } else if (tool === 'cover') {
    const img = String(coverImage || '').trim();
    if (!img) throw new Error('请选择封面图片');
    options.image = img;
  } else if (tool === 'merge') {
    if (srcs.length < 2) throw new Error('合并至少需要两个视频');
  } else if (tool === 'audio') {
    options.format = audioFmt;
    if (audioFmt !== 'wav' && audioFmt !== 'flac') {
      options.bitrate = audioBitrate;
    }
    if (probe && probe.audio === null && probe.video) {
      // 后端仍会校验；这里提前提示
    }
  } else if (tool === 'frames') {
    options.mode = frameMode;
    options.value = Number(frameVal);
    options.format = frameFmt;
    if (!(Number(frameVal) > 0)) throw new Error('请设置有效的抽帧参数');
  } else if (tool === 'gif') {
    options.fps = Number(gifFps) || 10;
    options.width = Number(gifWidth) || 0;
    if (options.fps < 1 || options.fps > 30) throw new Error('GIF 帧率需在 1–30');
    if (options.width < 0 || options.width > 4096) throw new Error('GIF 宽度需在 0–4096');
  }
  return options;
}
