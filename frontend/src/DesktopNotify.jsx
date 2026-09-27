import React, { useEffect } from 'react';

/* 桌面提醒卡片（pywebview 无边框窗口加载，入口 notify.html）。
   内容经 URL 参数传入（title/body/link/event/theme），Python 侧控制窗口
   位置、按 .notify-card 实际尺寸贴合窗口并定时销毁。
   事件类型 → 配色：故障红 / 恢复绿 / 待办紫 / 提醒蓝 / 测试青，
   色值走 base.css 的设计变量，暗色模式自动跟随。
   点击卡片 → pywebview.api.activate()（唤回主面板并跳转）；
   关闭按钮 / Esc → pywebview.api.dismiss()。 */

const EVENTS = {
  down: { icon: 'alert', label: '故障' },
  up: { icon: 'check', label: '恢复' },
  todo: { icon: 'bell', label: '待办' },
  remind: { icon: 'bell', label: '提醒' },
  test: { icon: 'info', label: '测试' },
};

// Feather 风格线性图标（stroke=currentColor，颜色交给 .evt-* 的 CSS 变量）
const ICON_PATHS = {
  alert: (
    <>
      <path d="M10.29 3.86 1.82 18a2 2 0 0 0 1.71 3h16.94a2 2 0 0 0 1.71-3L13.71 3.86a2 2 0 0 0-3.42 0z" />
      <line x1="12" y1="9" x2="12" y2="13" />
      <line x1="12" y1="17" x2="12.01" y2="17" />
    </>
  ),
  check: (
    <>
      <path d="M22 11.08V12a10 10 0 1 1-5.93-9.14" />
      <polyline points="22 4 12 14.01 9 11.01" />
    </>
  ),
  bell: (
    <>
      <path d="M18 8A6 6 0 0 0 6 8c0 7-3 9-3 9h18s-3-2-3-9" />
      <path d="M13.73 21a2 2 0 0 1-3.46 0" />
    </>
  ),
  info: (
    <>
      <circle cx="12" cy="12" r="10" />
      <line x1="12" y1="16" x2="12" y2="12" />
      <line x1="12" y1="8" x2="12.01" y2="8" />
    </>
  ),
};

function q(name) {
  return new URLSearchParams(window.location.search).get(name) || '';
}

function callApi(name) {
  const api = window.pywebview?.api;
  if (api && typeof api[name] === 'function') {
    try {
      api[name]();
      return true;
    } catch {
      return false;
    }
  }
  return false;
}

export default function DesktopNotify() {
  const event = q('event') || 'remind';
  const style = EVENTS[event] || EVENTS.remind;

  const activate = () => { if (!callApi('activate')) window.close(); };
  const dismiss = () => { if (!callApi('dismiss')) window.close(); };

  useEffect(() => {
    const onKey = (e) => { if (e.key === 'Escape') dismiss(); };
    document.addEventListener('keydown', onKey);
    return () => document.removeEventListener('keydown', onKey);
  }, []);

  return (
    <div
      className={`notify-card evt-${EVENTS[event] ? event : 'remind'}`}
      onClick={activate}
      role="alert"
      title={style.label}
    >
      <span className="nc-icon" aria-hidden>
        <svg viewBox="0 0 24 24" width="18" height="18" fill="none"
          stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
          {ICON_PATHS[style.icon]}
        </svg>
      </span>
      <div className="nc-main">
        <div className="nc-title">{q('title') || '提醒'}</div>
        {q('body') && <div className="nc-body">{q('body')}</div>}
      </div>
      <button
        type="button"
        className="nc-close"
        aria-label="关闭"
        onClick={(e) => { e.stopPropagation(); dismiss(); }}
      >
        ×
      </button>
      {/* 自动消失倒计时：时长与 Python 端 AUTO_CLOSE_SECS 保持一致（notify.css 里 10s） */}
      <span className="nc-progress" aria-hidden />
    </div>
  );
}
