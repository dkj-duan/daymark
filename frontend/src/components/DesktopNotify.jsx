import React, { useEffect } from 'react';

/* 桌面无感提醒卡片（pywebview 无边框 + WS_EX_NOACTIVATE + 无任务栏图标窗口）。
   设计原则（Operate 模式 · 克制高效）：
   - 紧凑单卡布局：左侧 32px 柔和图标槽 + 右侧清晰主副文案 + 悬停显隐关闭键；
   - 鼠标悬停自动暂停倒计时、移出继续，不抢焦点、不打断输入法；
   - 点击卡片打开对应页面，快捷动作按钮就地执行。 */

const EVENTS = {
  down: { icon: 'alert', label: '故障' },
  up: { icon: 'check', label: '已恢复' },
  todo: { icon: 'todo', label: '待办' },
  remind: { icon: 'bell', label: '日迹' },
  countdown: { icon: 'calendar', label: '倒数日' },
  auto: { icon: 'bolt', label: '自动化' },
  expiry: { icon: 'clock', label: '到期' },
  test: { icon: 'info', label: '测试' },
};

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
  todo: (
    <>
      <polyline points="9 11 12 14 22 4" />
      <path d="M21 12v7a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h11" />
    </>
  ),
  bell: (
    <>
      <path d="M18 8A6 6 0 0 0 6 8c0 7-3 9-3 9h18s-3-2-3-9" />
      <path d="M13.73 21a2 2 0 0 1-3.46 0" />
    </>
  ),
  calendar: (
    <>
      <rect x="3" y="4" width="18" height="18" rx="2" ry="2" />
      <line x1="16" y1="2" x2="16" y2="6" />
      <line x1="8" y1="2" x2="8" y2="6" />
      <line x1="3" y1="10" x2="21" y2="10" />
    </>
  ),
  bolt: <polygon points="13 2 3 14 12 14 11 22 21 10 12 10 13 2" />,
  clock: (
    <>
      <circle cx="12" cy="12" r="10" />
      <polyline points="12 6 12 12 16 14" />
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

function callApi(name, ...args) {
  const api = window.pywebview?.api;
  if (api && typeof api[name] === 'function') {
    try {
      api[name](...args);
      return true;
    } catch {
      return false;
    }
  }
  return false;
}

function parseActions() {
  const raw = q('actions');
  if (!raw) return [];
  try {
    const arr = JSON.parse(raw);
    return Array.isArray(arr) ? arr.filter((x) => x && x.id && x.label).slice(0, 2) : [];
  } catch {
    return [];
  }
}

export default function DesktopNotify() {
  const event = q('event') || 'remind';
  const kind = EVENTS[event] ? event : 'remind';
  const style = EVENTS[kind];
  const link = q('link');
  const ttlSec = Math.max(3, Math.min(30, Number(q('ttl')) || 7));
  const actions = parseActions();
  const title = q('title') || '提醒';
  const body = q('body');

  const activate = () => { if (!callApi('activate')) window.close(); };
  const dismiss = () => { if (!callApi('dismiss')) window.close(); };
  const runAction = (id) => { if (!callApi('run_action', id)) dismiss(); };

  useEffect(() => {
    const onKey = (e) => {
      if (e.defaultPrevented || e.isComposing || e.repeat) return;
      if (e.key === 'Escape') dismiss();
      if (e.key === 'Enter' && !e.target.closest?.('button')) activate();
    };
    document.addEventListener('keydown', onKey);
    return () => document.removeEventListener('keydown', onKey);
  }, []);

  return (
    <div
      className={`notify-card evt-${kind}`}
      style={{ '--nc-ttl': `${ttlSec}s` }}
      onClick={activate}
      onMouseEnter={() => callApi('pause_timer')}
      onMouseLeave={() => callApi('resume_timer')}
      role="alert"
    >
      <div className="nc-row">
        <span className="nc-icon" aria-hidden>
          <svg viewBox="0 0 24 24" width="16" height="16" fill="none"
            stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
            {ICON_PATHS[style.icon]}
          </svg>
        </span>

        <div className="nc-main">
          <div className="nc-title-row">
            <span className="nc-title">{title}</span>
            <span className="nc-tag">{style.label}</span>
          </div>
          {body && <div className="nc-body">{body}</div>}

          {(link || actions.length > 0) && (
            <div className="nc-foot">
              <div className="nc-actions">
                {actions.map((act) => (
                  <button
                    key={act.id}
                    type="button"
                    className="nc-act-btn"
                    onClick={(e) => { e.stopPropagation(); runAction(act.id); }}
                  >
                    {act.label}
                  </button>
                ))}
              </div>
              {link && (
                <button
                  type="button"
                  className="nc-go"
                  onClick={(e) => { e.stopPropagation(); activate(); }}
                >
                  打开
                  <svg viewBox="0 0 24 24" width="11" height="11" fill="none"
                    stroke="currentColor" strokeWidth="2.3" strokeLinecap="round"
                    strokeLinejoin="round" aria-hidden>
                    <polyline points="9 18 15 12 9 6" />
                  </svg>
                </button>
              )}
            </div>
          )}
        </div>

        <button
          type="button"
          className="nc-close"
          aria-label="关闭"
          title="关闭"
          onClick={(e) => { e.stopPropagation(); dismiss(); }}
        >
          <svg viewBox="0 0 24 24" width="13" height="13" fill="none"
            stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" aria-hidden>
            <line x1="18" y1="6" x2="6" y2="18" />
            <line x1="6" y1="6" x2="18" y2="18" />
          </svg>
        </button>
      </div>

      <div className="nc-progress" aria-hidden />
    </div>
  );
}
