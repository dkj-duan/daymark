/**
 * 图片处理纯计算与参数组装工具（不含 JSX）。
 */

const RESULT_ACTIONS = {
  apply: ['应用', '已应用'],
  save: ['保存', '已保存'],
  zip: ['打包', '已生成 ZIP'],
  merge: ['合并', '已合并并保存'],
};

export function describeImageResult(result) {
  const [action, completed] = RESULT_ACTIONS[result.operation];
  if (result.cancelled) return { tone: 'muted', text: '已取消' };
  const failed = result.failed?.length || 0;
  const detail = result.error || result.failed?.[0]?.error;
  if (result.error || (failed && !result.count)) {
    return { tone: 'failure', text: `${action}失败`, detail };
  }
  if (failed) {
    return { tone: 'partial', text: `部分${action}成功 · ${failed} 张失败`,
      detail: `成功 ${result.count} 张，失败 ${failed} 张${detail ? `。首个错误：${detail}` : ''}` };
  }
  const text = {
    merge: completed,
    zip: `${completed} · ${result.count} 张`,
  }[result.operation] || `${completed} ${result.count} 张`;
  return { tone: 'success', text };
}

export function mapResultsToItems(results, prevItems, effect) {
  const byRef = new Map();
  for (const result of results || []) {
    const versions = byRef.get(result.inputRef) || [];
    versions.push(result);
    byRef.set(result.inputRef, versions);
  }
  return prevItems.flatMap((item) => {
    const versions = byRef.get(item.ref);
    if (!versions?.length) return [item];
    return versions.map((result, index) => ({
      ...item,
      ...result,
      key: index === 0 ? item.key : result.ref,
      size: result.size || 0,
      effect,
      status: 'ok',
      error: '',
    }));
  });
}

export function buildCompareMap(results, prevItems) {
  return results.map((r, i) => ({
    key: r.key,
    originalUrl: r.origUrl || prevItems[i]?.url || '',
  }));
}

export function computeMergeLayout({
  isMerge, tool, items, mergeNats, mergeDir, mergeGap, mergeBg, stageBox,
}) {
  if (!isMerge || !items.length) return null;
  const sizes = items.map((it) => mergeNats[it.key] || null);
  if (sizes.some((s) => !s || !s.w || !s.h)) return null;
  const isImageMerge = tool === 'merge_image';
  const dir = isImageMerge ? mergeDir : 'vertical';
  const gap = isImageMerge ? Math.max(0, Number(mergeGap) || 0) : 0;
  let canvasW;
  let canvasH;
  let cellPos;
  if (dir === 'horizontal') {
    const targetH = Math.max(...sizes.map((s) => s.h));
    const scaled = sizes.map((s) => ({
      w: Math.max(1, Math.round((s.w * targetH) / s.h)),
      h: targetH,
    }));
    canvasW = scaled.reduce((s, x) => s + x.w, 0) + gap * (scaled.length - 1);
    canvasH = targetH;
    let x = 0;
    cellPos = scaled.map((s) => {
      const pos = { x, y: 0, w: s.w, h: s.h };
      x += s.w + gap;
      return pos;
    });
  } else if (tool === 'merge_gif') {
    const tw = Math.max(...sizes.map((s) => s.w));
    const th = Math.max(...sizes.map((s) => s.h));
    canvasW = tw;
    canvasH = th * sizes.length;
    cellPos = sizes.map((s, i) => ({
      x: Math.floor((tw - s.w) / 2),
      y: i * th + Math.floor((th - s.h) / 2),
      w: s.w,
      h: s.h,
      frameY: i * th,
      frameW: tw,
      frameH: th,
    }));
  } else {
    const targetW = Math.max(...sizes.map((s) => s.w));
    const scaled = sizes.map((s) => ({
      w: targetW,
      h: Math.max(1, Math.round((s.h * targetW) / s.w)),
    }));
    canvasH = scaled.reduce((s, x) => s + x.h, 0) + gap * (scaled.length - 1);
    canvasW = targetW;
    let y = 0;
    cellPos = scaled.map((s) => {
      const pos = { x: 0, y, w: s.w, h: s.h };
      y += s.h + gap;
      return pos;
    });
  }
  const maxW = Math.max(120, (stageBox.w || 720) - 2);
  const maxH = Math.max(120, (stageBox.h || 520) - 2);
  const scale = Math.min(maxW / canvasW, maxH / canvasH, 1);
  return {
    dir,
    gap,
    isImageMerge,
    canvasW,
    canvasH,
    scale,
    bg: isImageMerge ? mergeBg : '#ffffff',
    cells: cellPos,
  };
}

export function computeSingleFit(stageBox, imgNat, rotate, tool) {
  if (!stageBox.w || !stageBox.h || !imgNat.w || !imgNat.h) {
    return { w: null, h: null };
  }
  const rot = ((Number(rotate) % 360) + 360) % 360;
  const swap = tool === 'transform' && (rot === 90 || rot === 270);
  const availW = swap ? stageBox.h : stageBox.w;
  const availH = swap ? stageBox.w : stageBox.h;
  const scale = Math.min(availW / imgNat.w, availH / imgNat.h);
  return {
    w: Math.max(1, Math.floor(imgNat.w * scale)),
    h: Math.max(1, Math.floor(imgNat.h * scale)),
  };
}

export function buildAdjustCssFilter(tool, adjust) {
  if (tool !== 'adjust') return '';
  const parts = [];
  if (Math.abs(adjust.brightness - 1) > 0.005) parts.push(`brightness(${adjust.brightness})`);
  if (Math.abs(adjust.contrast - 1) > 0.005) parts.push(`contrast(${adjust.contrast})`);
  if (Math.abs(adjust.saturation - 1) > 0.005) parts.push(`saturate(${adjust.saturation})`);
  if (adjust.blur > 0.05) parts.push(`blur(${adjust.blur}px)`);
  if (adjust.grayscale) parts.push('grayscale(1)');
  if (adjust.sepia) parts.push('sepia(0.85)');
  if (adjust.invert) parts.push('invert(1)');
  return parts.join(' ');
}

export function buildPreviewTransform(tool, rotate, flip) {
  if (tool !== 'transform') return '';
  let t = '';
  if (flip === 'horizontal') t += 'scaleX(-1) ';
  else if (flip === 'vertical') t += 'scaleY(-1) ';
  else if (flip === 'both') t += 'scale(-1, -1) ';
  if (rotate) t += `rotate(${rotate}deg)`;
  return t.trim();
}

export function buildProcessOptions({
  tool, isMerge, stripExif, format, quality,
  resizeMode, resizeValue, noUpscale,
  wmText, wmImage, wmPos, wmX, wmY, wmOpacity, wmFontSize, wmScale, imgNat,
  isPartialCrop, crop, rotate, flip, adjust, radius,
  padT, padB, padL, padR, padBg,
  mergeDir, mergeGap, mergeBg, mergeDelay,
}) {
  const options = { tool, strip_exif: stripExif };
  if (tool === 'format') {
    options.format = format;
    options.quality = quality;
  }
  if (tool === 'compress') {
    options.format = format === 'keep' ? 'jpeg' : format;
    options.quality = quality;
  }
  if (tool === 'resize') {
    options.resize = {
      mode: resizeMode,
      value: Number(resizeValue),
      no_upscale: noUpscale,
    };
  }
  if (tool === 'watermark' && (wmText.trim() || wmImage)) {
    options.watermark = {
      enabled: true,
      text: wmText.trim()
        ? {
          content: wmText.trim(),
          position: wmPos,
          x: Math.round((wmX / 100) * (imgNat.w || 1)),
          y: Math.round((wmY / 100) * (imgNat.h || 1)),
          opacity: Math.max(0.05, wmOpacity / 100),
          font_size: Number(wmFontSize) || 32,
        }
        : {},
      image: wmImage
        ? {
          ref: wmImage.ref,
          scale_self: wmScale / 100,
          position: wmPos,
          x: Math.round((wmX / 100) * (imgNat.w || 1)),
          y: Math.round((wmY / 100) * (imgNat.h || 1)),
          opacity: 0.85,
        }
        : {},
    };
    options.format = 'png';
  }
  if (tool === 'transform') {
    if (isPartialCrop) {
      options.crop = {
        x: Math.round(crop.x),
        y: Math.round(crop.y),
        w: Math.round(crop.w),
        h: Math.round(crop.h),
      };
    }
    if (rotate) options.rotate = Number(rotate);
    if (flip) options.flip = flip;
  }
  if (tool === 'adjust') {
    options.adjust = { ...adjust };
    options.format = format;
    options.quality = quality;
  }
  if (tool === 'rounded') {
    options.rounded = { radius: Number(radius) || 0 };
    options.format = format === 'webp' ? 'webp' : 'png';
  }
  if (tool === 'pad') {
    options.pad = {
      margins: {
        top: Number(padT) || 0,
        bottom: Number(padB) || 0,
        left: Number(padL) || 0,
        right: Number(padR) || 0,
      },
      background: padBg,
    };
    options.format = 'png';
  }
  if (isMerge) {
    options.merge = {
      direction: mergeDir,
      gap: Number(mergeGap) || 0,
      background: mergeBg,
      delay_ms: Number(mergeDelay) || 120,
    };
    options.format = 'keep';
  }
  return options;
}

export const DEFAULT_ADJUST = {
  brightness: 1,
  contrast: 1,
  saturation: 1,
  sharpness: 1,
  blur: 0,
  grayscale: false,
  sepia: false,
  invert: false,
};
