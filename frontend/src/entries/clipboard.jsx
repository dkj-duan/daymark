import React from 'react';
import { createRoot } from 'react-dom/client';
import 'antd/dist/reset.css';
import '../styles/scrollbar.css';
import '../styles/clipboard-popup.css';
import '../styles/motion.css';
import ClipboardPopup from '../components/ClipboardPopup.jsx';
import ThemeRoot from '../components/ThemeRoot.jsx';

document.title = '日迹 · 剪贴板历史';

// 主题交给 ThemeRoot（跟随跨窗口切换）——它写 html[data-theme] 并重渲染 antd 算法，
// 不再在启动时读一次 localStorage 就定死。
createRoot(document.getElementById('root')).render(
  <ThemeRoot>
    <ClipboardPopup />
  </ThemeRoot>,
);
