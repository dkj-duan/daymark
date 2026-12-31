import React, { useEffect, useState } from 'react';
import { ConfigProvider, App as AntApp, Button } from 'antd';
import { theme as antdTheme } from 'antd';
import zhCN from 'antd/locale/zh_CN';
import '../styles/palettes.css';
import {
  antdTheme as brandTheme,
  getStoredTheme, applyTheme, reportTheme, watchTheme,
  getStoredPalette, applyPalette, watchPalette,
  getStoredDarkPalette, applyDarkPalette, watchDarkPalette,
} from '../lib/util.js';

class PopupErrorBoundary extends React.Component {
  constructor(props) {
    super(props);
    this.state = { error: null };
  }

  static getDerivedStateFromError(error) {
    return { error };
  }

  componentDidCatch(error, info) {
    console.error('[PopupErrorBoundary]', error, info?.componentStack || '');
  }

  render() {
    if (this.state.error) {
      return (
        <div style={{
          padding: 20, display: 'flex', flexDirection: 'column', gap: 10,
          alignItems: 'center', justifyContent: 'center', minHeight: 160,
          color: 'var(--text)', textAlign: 'center',
        }}>
          <div style={{ fontWeight: 600, fontSize: 14 }}>小窗渲染遇到异常</div>
          <div style={{ fontSize: 12, color: 'var(--text3)', maxWidth: 360, wordBreak: 'break-word' }}>
            {String(this.state.error?.message || this.state.error)}
          </div>
          <div style={{ display: 'flex', gap: 8 }}>
            <Button size="small" type="primary" onClick={() => this.setState({ error: null })}>
              重试渲染
            </Button>
            <Button size="small" onClick={() => window.location.reload()}>
              刷新窗口
            </Button>
          </div>
        </div>
      );
    }
    return this.props.children;
  }
}

/**
 * 多窗主题根：小窗/小面板都用它替代各自那份 ConfigProvider，
 * 同时内置小窗级错误边界，避免隐藏复用小窗发生渲染异常后永久白屏。
 */
export default function ThemeRoot({ children }) {
  const [mode, setMode] = useState(getStoredTheme);
  const [palette, setPalette] = useState(getStoredPalette);
  const [darkPalette, setDarkPalette] = useState(getStoredDarkPalette);

  useEffect(() => {
    applyTheme(mode);
    applyPalette(palette);
    applyDarkPalette(darkPalette);
    reportTheme(mode, palette, darkPalette);
  }, [mode, palette, darkPalette]);
  useEffect(() => watchTheme(setMode), []);
  useEffect(() => watchPalette(setPalette), []);
  useEffect(() => watchDarkPalette(setDarkPalette), []);

  return (
    <ConfigProvider
      locale={zhCN}
      theme={brandTheme(mode, {
        palette,
        darkPalette,
        algorithm: mode === 'dark' ? antdTheme.darkAlgorithm : antdTheme.defaultAlgorithm,
      })}
    >
      <AntApp>
        <PopupErrorBoundary>{children}</PopupErrorBoundary>
      </AntApp>
    </ConfigProvider>
  );
}
