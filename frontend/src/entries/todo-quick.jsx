import React from 'react';
import { createRoot } from 'react-dom/client';
import dayjs from 'dayjs';
import 'dayjs/locale/zh-cn';
import 'antd/dist/reset.css';
import '../styles/scrollbar.css';
import '../styles/motion.css';
import '../styles/todo-quick.css';
import TodoQuick from '../components/TodoQuick.jsx';
import ThemeRoot from '../components/ThemeRoot.jsx';

// 独立入口不继承 main.jsx 的设置；不设语言包，日期面板的月份和星期会是英文
dayjs.locale('zh-cn');

document.title = '日迹 · 待办';

// 主题与 antd 语言包统一交给 ThemeRoot（跟随跨窗口切换）：它写 html[data-theme]
// 并重渲染 antd 算法，不再在启动时读一次 localStorage 就定死。
createRoot(document.getElementById('root')).render(
  <ThemeRoot>
    <TodoQuick />
  </ThemeRoot>,
);
