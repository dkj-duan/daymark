import React from 'react';
import { createRoot } from 'react-dom/client';
import { App as AntApp, ConfigProvider, theme as antdTheme } from 'antd';
import zhCN from 'antd/locale/zh_CN';
import dayjs from 'dayjs';
import 'dayjs/locale/zh-cn';
import 'antd/dist/reset.css';
import './styles/ssh-quick.css';
import SshQuick from './SshQuick.jsx';
import { antdTheme as brandTheme, applyTheme } from './util.js';

dayjs.locale('zh-cn');
document.title = '日迹 · SSH 终端';
// 快捷终端固定深色：与终端本体无缝，也更贴合"迷你命令行"的气质
document.documentElement.dataset.theme = 'dark';
applyTheme('dark');

createRoot(document.getElementById('root')).render(
  <ConfigProvider
    locale={zhCN}
    theme={brandTheme('dark', { algorithm: antdTheme.darkAlgorithm })}
  >
    <AntApp>
      <SshQuick />
    </AntApp>
  </ConfigProvider>,
);
