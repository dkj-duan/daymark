import React from 'react';
import { CloseOutlined } from '@ant-design/icons';
import { startPopupWindowDrag } from '../lib/popupWindow.js';
import '../styles/popup-header.css';

/** 无边框窗口共用标题栏。动作区保留按钮自己的焦点和键盘行为。 */
export default function PopupHeader({ feature, icon, title, detail, children, onClose }) {
  return (
    <header className="popup-head" onMouseDown={event => startPopupWindowDrag(feature, event)}>
      <span className="popup-mark" aria-hidden="true">{icon}</span>
      <h1>{title}</h1>
      <span className="popup-detail">{detail}</span>
      {children}
      <button type="button" className="popup-tool popup-close" title="关闭窗口"
        aria-label={`关闭${title}窗口`} onClick={onClose}>
        <CloseOutlined />
      </button>
    </header>
  );
}
