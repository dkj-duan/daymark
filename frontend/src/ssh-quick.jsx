import React from 'react';
import { createRoot } from 'react-dom/client';
import { App as AntApp, ConfigProvider, theme as antdTheme } from 'antd';
import zhCN from 'antd/locale/zh_CN';
import dayjs from 'dayjs';
import 'dayjs/locale/zh-cn';
import 'antd/dist/reset.css';
import './styles/ssh-quick.css';
import SshQuick from './SshQuick.jsx';
import { antdTheme as brandTheme, getStoredTheme, applyTheme } from './util.js';

dayjs.locale('zh-cn');
document.title = '日迹 · SSH 终端';
applyTheme(getStoredTheme());

const mode = getStoredTheme();
const isDark = mode === 'dark';

createRoot(document.getElementById('root')).render(
  <ConfigProvider
    locale={zhCN}
    theme={brandTheme(mode, {
      algorithm: isDark ? antdTheme.darkAlgorithm : antdTheme.defaultAlgorithm,
    })}
  >
    <AntApp>
      <SshQuick />
    </AntApp>
  </ConfigProvider>,
);
