import { CROP_RATIOS } from '../constants.jsx';

export function getRatioValue(cropRatio) {
  return CROP_RATIOS.find((r) => r.key === cropRatio)?.value;
}

export function applyPresetToCrop(ratio, nat, current) {
  if (!ratio || !nat.w || !nat.h) return { x: 0, y: 0, w: nat.w, h: nat.h };
  // 最大内接比例矩形，居中
  let w = nat.w;
  let h = Math.round(w / ratio);
  if (h > nat.h) {
    h = nat.h;
    w = Math.round(h * ratio);
  }
  return {
    x: Math.round((nat.w - w) / 2),
    y: Math.round((nat.h - h) / 2),
    w,
    h,
  };
}

export function constrainByRatio(x0, y0, x1, y1, imgNat, ratio) {
  let x = Math.min(x0, x1);
  let y = Math.min(y0, y1);
  let w = Math.abs(x1 - x0);
  let h = Math.abs(y1 - y0);
  if (ratio) {
    // adjust h from w (or vice versa) keeping anchor at start
    if (w / Math.max(h, 1) > ratio) {
      h = Math.max(1, w / ratio);
    } else {
      w = Math.max(1, h * ratio);
    }
    // clamp to image from anchor
    const ax = x0 <= x1 ? x0 : x0 - w;
    const ay = y0 <= y1 ? y0 : y0 - h;
    // recompute with direction
    const dirX = x1 >= x0 ? 1 : -1;
    const dirY = y1 >= y0 ? 1 : -1;
    w = Math.min(w, dirX > 0 ? imgNat.w - x0 : x0);
    h = w / ratio;
    if (dirY > 0) h = Math.min(h, imgNat.h - y0);
    else h = Math.min(h, y0);
    w = h * ratio;
    if (dirX > 0) w = Math.min(w, imgNat.w - x0);
    else w = Math.min(w, x0);
    x = dirX > 0 ? x0 : x0 - w;
    y = dirY > 0 ? y0 : y0 - h;
    return { x: Math.max(0, x), y: Math.max(0, y), w, h };
  }
  x = Math.max(0, Math.min(imgNat.w, x));
  y = Math.max(0, Math.min(imgNat.h, y));
  w = Math.min(w, imgNat.w - x);
  h = Math.min(h, imgNat.h - y);
  return { x, y, w: Math.max(1, w), h: Math.max(1, h) };
}

export function applyMove(origin, q, startX, startY, imgNat) {
  const nx = Math.max(0, Math.min(imgNat.w - origin.w, origin.x + (q.x - startX)));
  const ny = Math.max(0, Math.min(imgNat.h - origin.h, origin.y + (q.y - startY)));
  return { ...origin, x: nx, y: ny };
}

export function applyCorner(mode, origin, q, startX, startY, imgNat, ratio) {
  if (mode === 'se') {
    let w = Math.max(1, Math.min(imgNat.w - origin.x, origin.w + (q.x - startX)));
    let h = Math.max(1, Math.min(imgNat.h - origin.y, origin.h + (q.y - startY)));
    if (ratio) {
      h = w / ratio;
      if (origin.y + h > imgNat.h) {
        h = imgNat.h - origin.y;
        w = h * ratio;
      }
      w = Math.min(w, imgNat.w - origin.x);
      h = w / ratio;
    }
    return { ...origin, w, h };
  }
  if (mode === 'nw') {
    const right = origin.x + origin.w;
    const bottom = origin.y + origin.h;
    let x = Math.max(0, Math.min(right - 1, q.x));
    let y = Math.max(0, Math.min(bottom - 1, q.y));
    let w = right - x;
    let h = bottom - y;
    if (ratio) {
      h = w / ratio;
      if (bottom - h < 0) {
        h = bottom;
        w = h * ratio;
      }
      x = right - w;
      y = bottom - h;
    }
    return { x, y, w, h };
  }
  if (mode === 'ne') {
    const left = origin.x;
    const bottom = origin.y + origin.h;
    const right = Math.min(imgNat.w, origin.w + (q.x - startX) + left);
    let y = Math.max(0, Math.min(bottom - 1, q.y));
    let w = Math.max(1, right - left);
    let h = bottom - y;
    if (ratio) {
      h = w / ratio;
      y = bottom - h;
      if (y < 0) {
        y = 0;
        h = bottom;
        w = h * ratio;
      }
    }
    return { x: left, y, w, h };
  }
  if (mode === 'sw') {
    const right = origin.x + origin.w;
    const top = origin.y;
    let x = Math.max(0, Math.min(right - 1, q.x));
    const bottom = Math.min(imgNat.h, origin.h + (q.y - startY) + top);
    let w = right - x;
    let h = Math.max(1, bottom - top);
    if (ratio) {
      h = w / ratio;
      if (top + h > imgNat.h) {
        h = imgNat.h - top;
        w = h * ratio;
      }
      x = right - w;
    }
    return { x, y: top, w, h };
  }
  return origin;
}
