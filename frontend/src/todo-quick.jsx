import React from 'react';
import { createRoot } from 'react-dom/client';
import { App as AntApp, ConfigProvider, theme as antdTheme } from 'antd';
import zhCN from 'antd/locale/zh_CN';
import dayjs from 'dayjs';
import 'dayjs/locale/zh-cn';
import 'antd/dist/reset.css';
import './styles/todo-quick.css';
import TodoQuick from './TodoQuick.jsx';
import { getStoredTheme, applyTheme } from './util.js';

// 独立入口不继承 main.jsx 的设置；不设语言包，日期面板的月份和星期会是英文
dayjs.locale('zh-cn');

document.title = '日迹 · 待办';
applyTheme(getStoredTheme());

const mode = getStoredTheme();
const isDark = mode === 'dark';

createRoot(document.getElementById('root')).render(
  <ConfigProvider
    locale={zhCN}
    theme={{
      algorithm: isDark ? antdTheme.darkAlgorithm : antdTheme.defaultAlgorithm,
      token: {
        colorPrimary: '#2563eb',
        borderRadius: 10,
        colorBgLayout: isDark ? '#0f1115' : '#ffffff',
        colorBgContainer: isDark ? '#171a21' : '#ffffff',
        fontFamily: 'system-ui, "Segoe UI", "Microsoft YaHei", sans-serif',
      },
    }}
  >
    <AntApp>
      <TodoQuick />
    </AntApp>
  </ConfigProvider>,
);
