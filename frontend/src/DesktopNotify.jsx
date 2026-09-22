import React, { useEffect, useRef } from 'react';
import { App as AntApp } from 'antd';
import {
  AlertOutlined, BellOutlined, CheckCircleOutlined,
  CloseCircleOutlined, InfoCircleOutlined,
} from '@ant-design/icons';

/* 桌面提醒弹窗页（pywebview 无边框窗口加载）。
   内容经 URL 参数传入（title/body/event/link），Python 侧控制窗口位置与
   自动销毁；这里只负责用 antd notification 把卡片画在窗口右上角。
   点击卡片 → pywebview.api.activate()（唤回主面板并跳转）；
   关闭按钮 / Esc → pywebview.api.dismiss()。 */

const EVENT_STYLE = {
  down: { icon: <AlertOutlined />, color: '#e5484d' },
  up: { icon: <CheckCircleOutlined />, color: '#16a34a' },
  todo: { icon: <BellOutlined />, color: '#7c5cfc' },
  remind: { icon: <BellOutlined />, color: '#2563eb' },
  test: { icon: <InfoCircleOutlined />, color: '#2563eb' },
};

function q(name) {
  return new URLSearchParams(window.location.search).get(name) || '';
}

/* 卡片必须铺满整窗：Python 端按"窗口=卡片"的尺寸贴合，露白就是窗口比卡片宽。
   这里用内联样式强制铺满——antd 的 cssinjs 在运行时注入 <style>，打包 CSS 里
   的 !important 有时压不住（注入顺序/缓存都可能变），内联样式则稳赢。 */
function forceFill() {
  const box = document.querySelector('.ant-notification');
  const notice = document.querySelector('.ant-notification-notice');
  if (!box || !notice) return false;
  Object.assign(box.style, {
    position: 'fixed', left: '0', top: '0', right: 'auto', bottom: 'auto',
    width: '100%', maxWidth: 'none', margin: '0', padding: '0',
  });
  Object.assign(notice.style, {
    width: '100%', maxWidth: 'none', margin: '0',
    boxShadow: 'none', border: '1px solid var(--border)', borderRadius: '10px',
  });
  return true;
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
  const { notification } = AntApp.useApp();
  const shownRef = useRef(false);

  useEffect(() => {
    const show = () => {
      if (shownRef.current) return;
      shownRef.current = true;
      const event = q('event') || 'remind';
      const style = EVENT_STYLE[event] || EVENT_STYLE.remind;
      notification.open({
        message: q('title') || '提醒',
        description: q('body') || undefined,
        placement: 'topRight',
        duration: 0,
        icon: <span style={{ color: style.color, fontSize: 20 }}>{style.icon}</span>,
        onClick: () => { if (!callApi('activate')) window.close(); },
        onClose: () => callApi('dismiss'),
        style: { cursor: 'pointer' },
      });
      // 等 antd 把节点挂上来再铺满；量尺寸的 Python 端在等同一批节点
      let tries = 0;
      const tick = () => {
        if (forceFill() || ++tries > 30) return;
        requestAnimationFrame(tick);
      };
      requestAnimationFrame(tick);
    };

    if (window.pywebview?.api) {
      show();
    } else {
      window.addEventListener('pywebviewready', show, { once: true });
    }
    // 兜底：pywebviewready 事件万一错过也能显示（浏览器直开时无 api，仅展示）
    const fallback = setTimeout(show, 1200);

    const onKey = (e) => {
      if (e.key === 'Escape' && !callApi('dismiss')) window.close();
    };
    document.addEventListener('keydown', onKey);
    return () => {
      window.removeEventListener('pywebviewready', show);
      clearTimeout(fallback);
      document.removeEventListener('keydown', onKey);
    };
  }, [notification]);

  return null;
}
