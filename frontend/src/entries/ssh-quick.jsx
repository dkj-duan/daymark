import React from 'react';
import { createRoot } from 'react-dom/client';
import dayjs from 'dayjs';
import 'dayjs/locale/zh-cn';
import 'antd/dist/reset.css';
import '../styles/scrollbar.css';
import '../styles/motion.css';
import '../styles/ssh-quick.css';
import SshQuick from '../components/SshQuick.jsx';
import ThemeRoot from '../components/ThemeRoot.jsx';

dayjs.locale('zh-cn');
document.title = '日迹 · SSH 终端';
// 主题交给 ThemeRoot（跟随跨窗口切换；顶栏随主题，终端区恒深色）
createRoot(document.getElementById('root')).render(
  <ThemeRoot>
    <SshQuick />
  </ThemeRoot>,
);
