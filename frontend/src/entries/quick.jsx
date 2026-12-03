import React from 'react';
import { createRoot } from 'react-dom/client';
import 'antd/dist/reset.css';
import '../styles/scrollbar.css';
import '../styles/motion.css';
import '../styles/quick.css';
import Launcher from '../components/Launcher.jsx';
import ThemeRoot from '../components/ThemeRoot.jsx';

document.title = '日迹 · 启动器';

// 主题交给 ThemeRoot（跟随跨窗口切换）：它负责写 html[data-theme]（quick.css 那套变量靠它）
// 并在主窗切主题后重渲染 antd 算法。旧写法只在启动时读一次 localStorage，
// 深色切回浅色后这个隐藏复用的窗口不会跟着变。
createRoot(document.getElementById('root')).render(
  <ThemeRoot>
    <Launcher />
  </ThemeRoot>,
);
