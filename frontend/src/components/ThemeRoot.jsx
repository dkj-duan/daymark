import React, { useEffect, useState } from 'react';
import { ConfigProvider, App as AntApp } from 'antd';
import { theme as antdTheme } from 'antd';
import zhCN from 'antd/locale/zh_CN';
import { antdTheme as brandTheme, getStoredTheme, applyTheme, reportTheme, watchTheme } from '../lib/util.js';

/**
 * 多窗主题根：小窗/小面板都用它替代各自那份 `ConfigProvider`。
 *
 * 解决两个真问题：
 * ① 小窗是**隐藏复用**的，只在启动时读一次 localStorage——用户在主窗切主题后
 *    小窗会一直停在旧主题（真实反馈：深色切回浅色后小窗不变）；
 * ② antd 的算法（default/dark）在启动时就定死了，光改 `html[data-theme]`
 *    只会让 CSS 变量变、antd 组件还是旧配色 → 必须重渲染 ConfigProvider。
 *
 * 另外它会把当前主题 `reportTheme` 给后端：桌面模式下原生标题栏跟着切深浅，
 * 且每个窗口启动时报一次，等于「新开的窗口也把主题同步给所有窗口」。
 */
export default function ThemeRoot({ children }) {
  const [mode, setMode] = useState(getStoredTheme);

  useEffect(() => { applyTheme(mode); reportTheme(mode); }, [mode]);
  useEffect(() => watchTheme(setMode), []);

  return (
    <ConfigProvider
      locale={zhCN}
      theme={brandTheme(mode, {
        algorithm: mode === 'dark' ? antdTheme.darkAlgorithm : antdTheme.defaultAlgorithm,
      })}
    >
      <AntApp>{children}</AntApp>
    </ConfigProvider>
  );
}
