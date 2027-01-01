import React from 'react';

/* 运行时错误兜底：单页崩溃不再整树白屏。
   Class 组件是因为 getDerivedStateFromError / componentDidCatch 只在 class 上可用。
   key 跟随 page 切换会自动重置边界，离开出错页即恢复。 */
export default class ErrorBoundary extends React.Component {
  constructor(props) {
    super(props);
    this.state = { error: null };
  }

  static getDerivedStateFromError(error) {
    return { error };
  }

  componentDidCatch(error, info) {
    // 保留完整堆栈便于排查；不向用户暴露
    console.error('[ErrorBoundary]', error, info?.componentStack);
    this.props.onError?.(error);
  }

  reset = () => {
    this.setState({ error: null });
  };

  render() {
    const { error } = this.state;
    if (!error) return this.props.children;

    const detail = String(error?.message || error || '未知错误');
    return (
      <div className="page-status page-status-error" style={{ minHeight: 240, padding: 32 }}>
        <div style={{ fontWeight: 600, marginBottom: 8 }}>页面出错了</div>
        <div style={{ opacity: 0.75, fontSize: 12, wordBreak: 'break-all', maxWidth: 520, marginBottom: 16 }}>
          {detail}
        </div>
        <div style={{ display: 'flex', gap: 12, justifyContent: 'center' }}>
          <button type="button" className="link-btn" onClick={this.reset}>重试</button>
          <button type="button" className="link-btn" onClick={() => { window.location.hash = '#/'; this.reset(); }}>
            回到首页
          </button>
        </div>
      </div>
    );
  }
}
