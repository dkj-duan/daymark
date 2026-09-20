import React from 'react';

/* 日迹 Daymark 品牌标：使用 AI 应用图标 */
const ICON_SRC = '/static/daymark-icon.png';

export default function BrandMark({ size = 40 }) {
  return (
    <span className="brand-mark" style={{ width: size, height: size }}>
      <img
        className="brand-mark-img"
        src={ICON_SRC}
        alt=""
        width={size}
        height={size}
        draggable={false}
      />
    </span>
  );
}
